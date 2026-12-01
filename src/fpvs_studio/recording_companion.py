"""Version 1 recording-companion protocol. No EEG data or serial-port access."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import socket
from ipaddress import IPv4Address

PORT = 45873
OFFLINE = ("Cannot reach Recording Companion. Open it on the recording PC and check "
           "the address, pairing key and Ethernet connection.")


def recorder_family(backend: object) -> str | None:
    if backend in ("serial", "biosemi_active_three"):
        return "biosemi"
    if backend in ("brainproducts_triggerbox", "brainproducts_parallel"):
        return "brainvision"
    return None


def pairing_credentials(host: str, key: str) -> tuple[str, bytes]:
    try:
        address = str(IPv4Address(host))
        secret = bytes.fromhex(key)
        if len(secret) != 16:
            raise ValueError
    except ValueError as error:
        raise ValueError(
            "Enter the IPv4 address and 32-character key shown on the recording PC."
        ) from error
    return address, secret


def _exchange(host: str, key: str, challenge: bytes) -> bytes:
    """Return only a reply authenticated for this exact challenge."""
    address, secret = pairing_credentials(host, key)

    def sign(data: bytes) -> bytes:
        return hmac.new(secret, data, hashlib.sha256).hexdigest().encode("ascii")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1.2)
        sock.connect((address, PORT))
        sock.send(challenge + b" " + sign(challenge))
        packet = sock.recv(2048)
    prefix = challenge + b" "
    body, _, mac = packet.rpartition(b" ")
    if not hmac.compare_digest(mac, sign(body)) or not body.startswith(prefix):
        raise OSError("Unverified companion reply")
    return body[len(prefix):]


def check_connection(host: str, key: str) -> str:
    """Check pairing independently of recorder hardware and visit ownership."""
    challenge = f"FPLK1 {secrets.token_hex(16)} {secrets.token_hex(16)}".encode("ascii")
    try:
        if _exchange(host, key, challenge) == b"connected -":
            return "Connected to the recording PC. You can check recording when you start a visit."
    except OSError:
        pass
    raise ConnectionError("No verified reply. Check the address, key and lab network, and open "
                          "Recording Companion 1.2 or later on the recording PC.")


def probe(host: str, key: str, visit: str, family: str = "biosemi") -> tuple[bool, str]:
    if family not in ("biosemi", "brainvision"):
        return False, "Recording Companion does not support this recording system."
    brainvision = family == "brainvision"
    protocol = "FPBV1" if brainvision else "FPVS1"
    challenge = f"{protocol} {visit} {secrets.token_hex(16)}".encode("ascii")

    try:
        reply = _exchange(host, key, challenge)
    except ValueError:
        return False, "Enter the recording PC's IPv4 address and pairing key in Settings."
    except OSError:
        reply = b""
    try:
        state, name = reply.split(b" ", 1)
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
            return False, ("Start saving in ActiView, then select this visit's BDF "
                           "on the recording PC.")
        if state == b"invalid":
            return False, ("Cannot read the selected BDF. Select the active ActiView file "
                           "on the recording PC.")
        if state == b"idle":
            return False, "The BDF is not growing yet. Check Start File and Pause Save in ActiView."
    except (OSError, ValueError):
        pass
    if brainvision:
        return False, (OFFLINE + " BrainVision requires Recording Companion 1.1 or later.")
    return False, OFFLINE
