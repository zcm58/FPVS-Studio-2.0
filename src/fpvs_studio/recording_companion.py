"""Version 1 recording-companion protocol. No EEG data or serial-port access."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from fpvs_studio.companion_installer import COMPANION_VERSION

PORT = 45873
LINK_SUCCESS = "Connection Successful"
_folder_lock = Lock()
FOLDER_ERROR = ("No fresh reply from the recording PC. Check that both PCs can write to "
                "the same folder and that the companion is open in shared-folder mode.")
OFFLINE = ("Cannot reach Recording Companion. Open it on the recording PC and check "
           "the address, pairing key and Ethernet connection.")


BIOSEMI_OFFLINE = ("Studio couldn’t reach the recording PC. Open FPVS Recording Companion there, "
                   "then check the connection in Studio under Tools → Recording Companion.")
BIOSEMI_FOLDER_OFFLINE = ("No fresh reply from the recording PC. Open FPVS Recording Companion "
                          "there and check that both PCs have the same shared folder selected.")


def recorder_family(backend: object) -> str | None:
    if backend == "serial":
        return "biosemi"
    return None


def pairing_credentials(host: str, key: str) -> tuple[str, bytes]:
    try:
        address = host if Path(host).is_absolute() else str(IPv4Address(host))
        secret = bytes.fromhex(key)
        if len(secret) != 16:
            raise ValueError
    except ValueError as error:
        raise ValueError(
            "Choose the shared folder or enter the IPv4 address, then enter the 32-character key."
        ) from error
    return address, secret


def _folder_exchange(folder: Path, request: bytes, challenge: bytes) -> bytes:
    deadline = time.monotonic() + 2.5
    saw_reply = False
    temporary = None
    try:
        with NamedTemporaryFile(dir=folder, prefix=".fpvs-", delete=False) as output:
            temporary = Path(output.name)
            output.write(request)
        temporary.replace(folder / "fpvs-request.dat")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    while time.monotonic() < deadline:
        try:
            with (folder / "fpvs-reply.dat").open("rb") as source:
                packet = source.read(2049)
            saw_reply = True
            if packet.startswith(challenge + b" ") and time.monotonic() < deadline:
                return packet
        except FileNotFoundError:
            pass
        time.sleep(0.08)
    if saw_reply:
        raise TimeoutError("Studio found an older reply. Check that Companion is still "
                           "monitoring this folder, then check the connection again.")
    raise TimeoutError("Studio wrote the request. No reply arrived. On the recording PC, "
                       "check the saved folder and compare the pairing key.")


def _exchange(host: str, key: str, challenge: bytes) -> bytes:
    """Return only a reply authenticated for this exact challenge."""
    address, secret = pairing_credentials(host, key)

    def sign(data: bytes) -> bytes:
        return hmac.new(secret, data, hashlib.sha256).hexdigest().encode("ascii")

    request = challenge + b" " + sign(challenge)
    if Path(address).is_absolute():
        # Polling, setup checks and the final launch check share a single mailbox.
        with _folder_lock:
            packet = _folder_exchange(Path(address), request, challenge)
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.2)
            sock.connect((address, PORT))
            sock.send(request)
            packet = sock.recv(2048)
    prefix = challenge + b" "
    body, _, mac = packet.rpartition(b" ")
    if not hmac.compare_digest(mac, sign(body)) or not body.startswith(prefix):
        raise OSError("Unverified companion reply")
    return body[len(prefix):]


def _version_nonce() -> str:
    return "f00dcafe" + secrets.token_hex(12)


def _versioned_reply(reply: bytes) -> tuple[bytes, str, bool]:
    body, separator, version = reply.rpartition(b" v")
    if not separator:
        reason = "This companion predates version reporting."
    elif re.fullmatch(rb"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", version):
        installed = version.decode("ascii")
        if tuple(map(int, installed.split("."))) >= tuple(map(int, COMPANION_VERSION.split("."))):
            return body, "", False
        reason = f"The recording PC is running Recording Companion {installed}."
    else:
        return body, "Studio could not read the recording PC’s companion version.", False
    return (body if separator else reply), (
        f"{reason} Update the recording PC to {COMPANION_VERSION}. "
        "Save the installer from Tools → Recording Companion → Recording PC."
    ), True


@dataclass(frozen=True)
class ConnectionCheck:
    message: str
    update_available: bool = False


def _connected(advice: str, update_available: bool) -> ConnectionCheck:
    message = f"{LINK_SUCCESS}. {advice}" if advice else LINK_SUCCESS
    return ConnectionCheck(message, update_available)


def check_connection(host: str, key: str) -> str:
    return check_connection_details(host, key).message


def check_connection_details(host: str, key: str) -> ConnectionCheck:
    """Check pairing independently of recorder hardware and visit ownership."""
    challenge = f"FPLK1 {secrets.token_hex(16)} {_version_nonce()}".encode("ascii")
    try:
        if Path(host).is_absolute():
            try:
                receipt = _exchange(host, key, challenge.replace(b"FPLK1", b"FPLK2", 1))
            except TimeoutError:
                # Older folder companions only understand the original one-round check.
                receipt = None
            if receipt is not None:
                receipt, advice, update_available = _versioned_reply(receipt)
                prefix, _, token = receipt.partition(b" ")
                if prefix != b"receipt" or len(token) != 32 or not all(
                    digit in b"0123456789abcdef" for digit in token
                ):
                    raise ConnectionError("Unexpected link receipt. Check the companion version.")
                ack = b"FPAK2 " + token + b" " + secrets.token_hex(16).encode("ascii")
                if _exchange(host, key, ack) != b"confirmed -":
                    raise ConnectionError("The recording PC did not confirm the link.")
                return _connected(advice, update_available)
        reply, advice, update_available = _versioned_reply(_exchange(host, key, challenge))
        if reply == b"connected -":
            if advice:
                return _connected(advice, update_available)
            return ConnectionCheck("Connected to the recording PC. You can check recording "
                                   "when you start a visit.")
    except OSError as error:
        if Path(host).is_absolute():
            if isinstance(error, TimeoutError):
                raise ConnectionError(str(error)) from error
            if isinstance(error, FileNotFoundError):
                raise ConnectionError("Folder unavailable. Browse to it again.") from error
            if isinstance(error, PermissionError):
                raise ConnectionError("Studio needs read and write access here.") from error
            raise ConnectionError(f"Shared-folder check failed: {error}") from error
    if Path(host).is_absolute():
        raise ConnectionError(FOLDER_ERROR)
    raise ConnectionError("No verified reply. Check the address, key and lab network, and open "
                          "Recording Companion 1.2 or later on the recording PC.")


def probe(
    host: str, key: str, visit: str, family: str = "biosemi",
    on_version: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    if family not in ("biosemi", "brainvision"):
        return False, "Recording Companion does not support this recording system."
    brainvision = family == "brainvision"
    protocol = "FPBV1" if brainvision else "FPVS1"
    challenge = f"{protocol} {visit} {_version_nonce()}".encode("ascii")

    try:
        reply = _exchange(host, key, challenge)
    except ValueError:
        if not brainvision:
            return False, ("Open FPVS Recording Companion on the recording PC. In Studio, open "
                           "Tools → Recording Companion to pair the two PCs.")
        return False, "Enter the recording PC's IPv4 address and pairing key in Settings."
    except OSError:
        if Path(host).is_absolute():
            return False, FOLDER_ERROR if brainvision else BIOSEMI_FOLDER_OFFLINE
        reply = b""
    try:
        reply, advice, _ = _versioned_reply(reply)
        state, name = reply.split(b" ", 1)
        if on_version and state in (b"ready", b"waiting", b"idle", b"invalid"):
            on_version(advice)
        if state == b"ready":
            filename = base64.b64decode(name, validate=True).decode("utf-8")
            extensions = (".vhdr", ".bvrh") if brainvision else (".bdf",)
            if filename.lower().endswith(extensions):
                return True, filename
        if brainvision:
            if state == b"waiting":
                return False, "Start recording in BrainVision Recorder, then select its header."
            if state == b"invalid":
                return False, ("Cannot read the BrainVision recording. Select its .vhdr or .bvrh "
                               "header and check that the signal file is in the same folder.")
            if state == b"idle":
                return False, "No new EEG samples yet. Check that BrainVision Recorder is saving."
        if state == b"waiting":
            return False, ("Recording PC connected. First create this visit's .BDF file "
                           "in ActiView. Then select it in FPVS Recording Companion.")
        if state == b"invalid":
            return False, ("Cannot read the selected BDF. Select the active ActiView file "
                           "on the recording PC.")
        if state == b"idle":
            return False, ("The selected BDF is not growing yet. "
                           "Check that you unpaused recording in ActiView.")
    except (OSError, ValueError):
        pass
    if brainvision:
        return False, (OFFLINE + " BrainVision requires Recording Companion 1.1 or later.")
    return False, BIOSEMI_OFFLINE
