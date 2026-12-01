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


def probe(host: str, key: str, visit: str) -> tuple[bool, str]:
    try:
        address = str(IPv4Address(host))
        secret = bytes.fromhex(key)
        if len(secret) != 16:
            raise ValueError
    except ValueError:
        return False, "Enter the recording PC's IPv4 address and pairing key in Settings."

    challenge = f"FPVS1 {visit} {secrets.token_hex(16)}".encode("ascii")

    def sign(data: bytes) -> bytes:
        return hmac.new(secret, data, hashlib.sha256).hexdigest().encode("ascii")

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.2)
            sock.connect((address, PORT))
            sock.send(challenge + b" " + sign(challenge))
            packet = sock.recv(2048)
        body, mac = packet.rsplit(b" ", 1)
        if not hmac.compare_digest(mac, sign(body)) or not body.startswith(challenge + b" "):
            return False, OFFLINE
        state, name = body[len(challenge) + 1:].split(b" ", 1)
        if state == b"ready":
            filename = base64.b64decode(name, validate=True).decode("utf-8")
            if filename.lower().endswith(".bdf"):
                return True, filename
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
    return False, OFFLINE
