"""Persist an offline edit lock separately from project and compiled protocols."""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from .study_lifecycle import database_path, study_transaction

_PASSCODE = re.compile(r"[0-9]{6}")
_RECOVERY = re.compile(r"[0-9A-F]{32}")
_VERIFIER = re.compile(r"[0-9a-f]{32}:[0-9a-f]{64}")


class SetupLockError(ValueError):
    """An edit, credential change, or launch conflicts with the saved lock."""


@dataclass(frozen=True)
class SetupLock:
    version_id: str
    has_passcode: bool
    source_version_id: str | None = None


@dataclass(frozen=True)
class SetupEditAuthorization:
    """In-memory permission for one opened project and credential generation."""

    root: Path = field(repr=False)
    generation: str = field(repr=False)


def _validate_passcode(passcode: str) -> None:
    if not _PASSCODE.fullmatch(passcode):
        raise SetupLockError("Enter exactly six digits.")


def _passcode_digest(passcode: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        passcode.encode("ascii"), salt=salt, n=2**17, r=8, p=1, dklen=32,
        maxmem=192 * 1024 * 1024,
    )


def _passcode_verifier(passcode: str) -> str:
    _validate_passcode(passcode)
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_passcode_digest(passcode, salt).hex()}"


def _recovery_digest(code: str, salt: bytes) -> bytes:
    return hashlib.sha256(b"FPVS Studio setup recovery\0" + salt + code.encode("ascii")).digest()


def issue_setup_recovery() -> tuple[str, str]:
    """Return a separate offline secret and its safe-to-store verifier."""
    code = secrets.token_hex(16).upper()
    salt = secrets.token_bytes(16)
    readable = "-".join(code[index:index + 4] for index in range(0, len(code), 4))
    return readable, f"{salt.hex()}:{_recovery_digest(code, salt).hex()}"


def is_valid_recovery_verifier(value: str) -> bool:
    return bool(_VERIFIER.fullmatch(value))


def _verify(code: str, verifier: str, *, recovery: bool) -> bool:
    if not _VERIFIER.fullmatch(verifier):
        raise SetupLockError("The setup lock data could not be read.")
    salt, expected = (bytes.fromhex(piece) for piece in verifier.split(":"))
    actual = _recovery_digest(code, salt) if recovery else _passcode_digest(code, salt)
    return secrets.compare_digest(actual, expected)


@contextmanager
def _reader(root: Path) -> Iterator[sqlite3.Connection | None]:
    path = database_path(root)
    if not path.is_file():
        yield None
        return
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        yield db


def _lock_row(db: sqlite3.Connection | None) -> sqlite3.Row | None:
    if db is None or db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='setup_lock'"
    ).fetchone() is None:
        return None
    row: sqlite3.Row | None = db.execute("SELECT * FROM setup_lock WHERE singleton=1").fetchone()
    return row


def _lock_state(row: sqlite3.Row) -> SetupLock:
    return SetupLock(row["version_id"], row["passcode"] is not None, row["source_version_id"])


def read_setup_lock(
    root: Path, *, db: sqlite3.Connection | None = None,
) -> SetupLock | None:
    """Read lock state without creating metadata in existing projects."""
    if db is None:
        with _reader(root) as reader:
            row = _lock_row(reader)
    else:
        row = _lock_row(db)
    return _lock_state(row) if row is not None else None


def _install(
    root: Path,
    passcode_verifier: str | None,
    recovery_verifier: str,
    *,
    expected_version_id: str | None = None,
    source_version_id: str | None = None,
) -> None:
    from .study_versions import checkpoint_for_setup_lock

    if not is_valid_recovery_verifier(recovery_verifier):
        raise SetupLockError("The setup recovery record could not be read.")
    with study_transaction(root) as db, ExitStack() as rollback:
        if _lock_row(db) is not None:
            raise SetupLockError("This experiment already has a setup lock.")
        version_id = checkpoint_for_setup_lock(
            root, db, rollback, expected_version_id=expected_version_id,
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS setup_lock (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                version_id TEXT NOT NULL,
                source_version_id TEXT,
                generation TEXT NOT NULL,
                passcode TEXT,
                recovery TEXT NOT NULL,
                failures INTEGER NOT NULL DEFAULT 0,
                retry_after REAL NOT NULL DEFAULT 0
            )"""
        )
        db.execute(
            "INSERT INTO setup_lock("
            "singleton, version_id, source_version_id, generation, passcode, recovery"
            ") VALUES (1,?,?,?,?,?)",
            (version_id, source_version_id, str(uuid4()), passcode_verifier, recovery_verifier),
        )
        db.commit()
        rollback.pop_all()


def lock_setup(root: Path, passcode: str, *, expected_version_id: str | None = None) -> str:
    verifier = _passcode_verifier(passcode)
    code, recovery_verifier = issue_setup_recovery()
    _install(root, verifier, recovery_verifier, expected_version_id=expected_version_id)
    return code


def install_transferred_setup_lock(
    root: Path, recovery_verifier: str, *, source_version_id: str | None = None,
) -> None:
    """Install the receiving copy's recovery record before publishing the new folder."""
    _install(root, None, recovery_verifier, source_version_id=source_version_id)


def require_setup_edit(
    root: Path,
    authorization: SetupEditAuthorization | None = None,
    *,
    db: sqlite3.Connection | None = None,
) -> SetupLock | None:
    """Allow a guarded write only in the currently authorized editing session."""
    if db is None:
        with _reader(root) as reader:
            row = _lock_row(reader)
    else:
        row = _lock_row(db)
    if row is None:
        return None
    if (
        authorization is None
        or authorization.root != root.resolve()
        or authorization.generation != row["generation"]
    ):
        raise SetupLockError("Unlock this experiment's setup before making changes.")
    return _lock_state(row)


def require_locked_setup_ready(
    root: Path, *, version_id: str | None = None, verify_stimuli: bool = False,
) -> SetupLock | None:
    """Check the accepted setup identity before launch or protected transfer."""
    from .study_versions import verify_setup_lock_checkpoint

    with _reader(root) as db:
        row = _lock_row(db)
        if row is None:
            return None
        locked = _lock_state(row)
        if version_id is not None and version_id != locked.version_id:
            raise SetupLockError("The locked setup changed. Review it and try again.")
        assert db is not None
        verify_setup_lock_checkpoint(root, db, locked.version_id, verify_stimuli=verify_stimuli)
        return locked


def advance_setup_lock(db: sqlite3.Connection, version_id: str) -> None:
    """Repin an already authorized save under the same study writer reservation."""
    db.execute(
        "UPDATE setup_lock SET version_id=?, generation=? WHERE version_id<>?",
        (version_id, str(uuid4()), version_id),
    )


def _check_retry(row: sqlite3.Row) -> None:
    if row["retry_after"] > time.time():
        raise SetupLockError("Too many attempts. Wait a moment before trying again.")


def _failed_attempt(db: sqlite3.Connection, row: sqlite3.Row) -> None:
    failures = min(8, row["failures"] + 1)
    delay = 0 if failures < 3 else min(30, 2 ** (failures - 2))
    db.execute(
        "UPDATE setup_lock SET failures=?, retry_after=? WHERE singleton=1",
        (failures, time.time() + delay),
    )


def authorize_setup_edit(root: Path, passcode: str) -> SetupEditAuthorization:
    _validate_passcode(passcode)
    with study_transaction(root) as db:
        row = _lock_row(db)
        if row is None:
            raise SetupLockError("This experiment has no setup lock.")
        if row["passcode"] is None:
            raise SetupLockError("Use the recovery code to set a passcode for this copy.")
        _check_retry(row)
        if _verify(passcode, row["passcode"], recovery=False):
            db.execute("UPDATE setup_lock SET failures=0,retry_after=0 WHERE singleton=1")
            return SetupEditAuthorization(root.resolve(), row["generation"])
        _failed_attempt(db, row)
    raise SetupLockError("That passcode is incorrect. Try again.")


def _replace_credentials(db: sqlite3.Connection, passcode: str) -> str:
    code, recovery_verifier = issue_setup_recovery()
    db.execute(
        "UPDATE setup_lock SET generation=?, passcode=?, recovery=?, failures=0, retry_after=0 "
        "WHERE singleton=1",
        (str(uuid4()), _passcode_verifier(passcode), recovery_verifier),
    )
    return code


def rotate_setup_passcode(
    root: Path, authorization: SetupEditAuthorization, new_passcode: str,
) -> str:
    _validate_passcode(new_passcode)
    with study_transaction(root) as db:
        if require_setup_edit(root, authorization, db=db) is None:
            raise SetupLockError("This experiment has no setup lock.")
        return _replace_credentials(db, new_passcode)


def recover_setup_passcode(root: Path, recovery_code: str, new_passcode: str) -> str:
    _validate_passcode(new_passcode)
    code = recovery_code.replace("-", "").strip().upper()
    if not _RECOVERY.fullmatch(code):
        raise SetupLockError("Enter the setup recovery code.")
    with study_transaction(root) as db:
        row = _lock_row(db)
        if row is None:
            raise SetupLockError("This experiment has no setup lock.")
        _check_retry(row)
        if _verify(code, row["recovery"], recovery=True):
            return _replace_credentials(db, new_passcode)
        _failed_attempt(db, row)
    raise SetupLockError("That recovery code is incorrect. Try again.")
