"""Interoperability between Studio's launch check and the standalone Windows companion."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from fpvs_studio import recording_companion as client


def test_missing_pairing_settings_block_launch() -> None:
    for host, key in (("", ""), ("127.0.0.1", "00")):
        ok, message = client.probe(host, key, "11" * 16)
        assert not ok and "Settings" in message


@pytest.mark.parametrize("case", ["fresh", "old challenge", "bad signature", "unknown state"])
def test_client_validates_reply_before_enabling_launch(case, monkeypatch):
    secret = bytes(range(16))
    visit = "11" * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer, ThreadPoolExecutor(1) as pool:
        peer.bind(("127.0.0.1", 0))
        peer.settimeout(2)
        monkeypatch.setattr(client, "PORT", peer.getsockname()[1])
        result = pool.submit(client.probe, "127.0.0.1", secret.hex(), visit)
        request, sender = peer.recvfrom(512)
        version, current_visit, nonce, mac = request.split()
        assert version == b"FPVS1" and current_visit.decode() == visit and len(nonce) == 32
        challenge = request.rsplit(b" ", 1)[0]
        assert mac == hmac.new(secret, challenge, hashlib.sha256).hexdigest().encode()
        if case == "old challenge":
            challenge = b"FPVS1 " + current_visit + b" " + b"0" * 32
        state = b"recording" if case == "unknown state" else b"ready"
        body = b" ".join((challenge, state, base64.b64encode(b"session.bdf")))
        signature = hmac.new(secret, body, hashlib.sha256).hexdigest().encode()
        peer.sendto(body + b" " + (b"0" * 64 if case == "bad signature" else signature), sender)
        assert result.result(timeout=2) == (
            (True, "session.bdf") if case == "fresh" else (False, client.OFFLINE)
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows companion uses .NET Framework")
def test_compiled_peer_requires_fresh_complete_bdf_records(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    companion = tmp_path / "RecordingCompanion.exe"
    subprocess.run([
        str(compiler), "/nologo", "/target:winexe", f"/out:{companion}",
        str(root / "companion/Recording.cs"), str(root / "companion/Window.cs"),
    ], check=True)
    exe = tmp_path / "peer.exe"
    subprocess.run([
        str(compiler), "/nologo", f"/out:{exe}", f"/reference:{companion}",
        str(root / "tests/fixtures/recording_companion/PeerHarness.cs"),
    ], check=True)
    peer = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    visit = "11" * 16

    def check():
        return client.probe("127.0.0.1", "00" * 16, visit)

    def expect(fragment):
        deadline = time.monotonic() + 3
        while True:
            ok, message = check()
            if not ok and fragment in message:
                return
            assert time.monotonic() < deadline, (ok, message)
            time.sleep(0.05)

    try:
        assert peer.stdout and peer.stdin
        port = int(peer.stdout.readline())
        monkeypatch.setattr(client, "PORT", port)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"", ("127.0.0.1", port))
        assert client.probe("127.0.0.1", "ff" * 16, visit) == (False, client.OFFLINE)
        expect("select this visit")
        path = tmp_path / "visit.bdf"
        path.write_bytes(b"invalid")
        peer.stdin.write(str(path) + "\n")
        peer.stdin.flush()
        expect("Cannot read")
        header = bytearray(b" " * 512)
        header[:8] = b"\xffBIOSEMI"
        header[184:192] = b"512     "
        header[252:256] = b"1   "
        header[472:480] = b"2       "
        path.write_bytes(header + bytes(60))
        expect("not growing")
        with path.open("ab", buffering=0) as stream:
            stream.write(bytes(5))
            expect("not growing")
            stream.write(bytes(1))
            time.sleep(0.1)
            expect("not growing")
            stream.write(bytes(6))
        time.sleep(0.1)
        assert check() == (True, path.name)
        deadline = time.monotonic() + 7
        while check()[0]:
            assert time.monotonic() < deadline
            time.sleep(0.2)
        expect("not growing")
        path.rename(tmp_path / "previous.bdf")
        expect("Cannot read")
        # A different file at the same path needs a new operator selection.
        moved = tmp_path / "replacement.bdf"
        moved.write_bytes(header + bytes(600))
        moved.replace(path)
        expect("select this visit")
        visit = "22" * 16
        assert check() == (False, client.OFFLINE)
        time.sleep(5.1)
        expect("select this visit")
    finally:
        peer.kill()
        peer.communicate(timeout=5)
