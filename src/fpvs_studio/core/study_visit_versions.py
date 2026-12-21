"""Audited manual version assignments in the local study database."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fpvs_studio.core.study_lifecycle import database_path, study_transaction
from fpvs_studio.core.study_versions import archived_version_ids

MAX_VERSION_REASON_LENGTH = 500


@dataclass(frozen=True)
class VisitVersionDecision:
    decision_id: int
    version_id: str | None
    version_label: str
    reason: str
    changed_at: str

    def annotation(self) -> dict[str, str] | None:
        if self.version_id is None:
            return None
        return {
            "version_id": self.version_id,
            "version_label": self.version_label,
            "reason": self.reason,
            "assigned_at": self.changed_at,
        }


def version_display_name(number: int, label: str) -> str:
    return f"Version {number} — {label}" if label else f"Version {number}"


def latest_visit_version_decisions(db: sqlite3.Connection) -> dict[str, VisitVersionDecision]:
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='visit_version_decisions'"
    ).fetchone():
        return {}
    return {
        visit_id: VisitVersionDecision(decision_id, version_id, label, reason, changed_at)
        for visit_id, decision_id, version_id, label, reason, changed_at in db.execute(
            "SELECT visit_id, decision_id, version_id, version_label, reason, changed_at "
            "FROM visit_version_decisions WHERE decision_id IN "
            "(SELECT MAX(decision_id) FROM visit_version_decisions GROUP BY visit_id)"
        )
    }


def read_visit_version_decisions(root: Path) -> dict[str, VisitVersionDecision]:
    path = database_path(root)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA query_only=ON")
        return latest_visit_version_decisions(db)


def record_visit_version_decisions(
    root: Path, expected_decisions: Mapping[str, int | None], version_id: str | None, reason: str,
) -> dict[str, VisitVersionDecision]:
    """Record the same decision for each visit in one transaction."""
    if not expected_decisions:
        raise ValueError("Select at least one visit.")
    reason = reason.strip()
    if not reason or len(reason) > MAX_VERSION_REASON_LENGTH:
        raise ValueError(f"Enter a reason of 1 to {MAX_VERSION_REASON_LENGTH} characters.")
    with study_transaction(root) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS visit_version_decisions("
            "decision_id INTEGER PRIMARY KEY, visit_id TEXT NOT NULL, version_id TEXT, "
            "version_label TEXT NOT NULL, reason TEXT NOT NULL, changed_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS visit_version_decisions_by_visit "
            "ON visit_version_decisions(visit_id, decision_id)"
        )
        label = ""
        if version_id is not None:
            saved = {}
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='versions'"
            ).fetchone():
                saved = {
                    key: version_display_name(number, name)
                    for number, (key, name) in enumerate(db.execute(
                        "SELECT version_id, label FROM versions ORDER BY rowid"
                    ), 1)
                }
            if version_id not in saved:
                raise ValueError("Choose a saved version from this study.")
            if version_id in archived_version_ids(db):
                raise ValueError("Unarchive this version before assigning visits to it.")
            label = saved[version_id]
        changed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        decisions = {}
        for visit_id, expected_id in expected_decisions.items():
            previous = db.execute(
                "SELECT decision_id, version_id FROM visit_version_decisions "
                "WHERE visit_id=? ORDER BY decision_id DESC LIMIT 1", (visit_id,)
            ).fetchone()
            if (previous[0] if previous else None) != expected_id:
                raise ValueError("A selected assignment changed. Reopen Review visits.")
            if version_id is None and (previous is None or previous[1] is None):
                raise ValueError("A selected visit has no assignment to clear.")
            cursor = db.execute(
                "INSERT INTO visit_version_decisions "
                "(visit_id, version_id, version_label, reason, changed_at) VALUES (?, ?, ?, ?, ?)",
                (visit_id, version_id, label, reason, changed_at),
            )
            assert cursor.lastrowid is not None
            decisions[visit_id] = VisitVersionDecision(
                cursor.lastrowid, version_id, label, reason, changed_at,
            )
        return decisions
