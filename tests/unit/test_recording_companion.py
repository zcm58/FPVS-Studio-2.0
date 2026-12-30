"""Interoperability between Studio's launch check and the standalone Windows companion."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import random
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest

from fpvs_studio import recording_companion as client


def test_missing_pairing_settings_block_launch() -> None:
    for host, key in (("", ""), ("127.0.0.1", "00")):
        ok, message = client.probe(host, key, "11" * 16)
        assert not ok and "pair the two PCs" in message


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
            (True, "session.bdf") if case == "fresh" else (False, client.BIOSEMI_OFFLINE)
        )


@pytest.fixture(scope="module")
def compiled_peer(tmp_path_factory):
    if sys.platform != "win32":
        pytest.skip("Windows companion uses .NET Framework")
    tmp_path = tmp_path_factory.mktemp("companion-build")
    root = Path(__file__).resolve().parents[2]
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    companion = tmp_path / "RecordingCompanion.exe"
    subprocess.run([
        str(compiler), "/nologo", "/target:winexe", "/reference:System.Web.Extensions.dll",
        f"/out:{companion}",
        *(str(src) for src in sorted((root / "companion").glob("*.cs"))),
    ], check=True)
    exe = tmp_path / "peer.exe"
    subprocess.run([
        str(compiler), "/nologo", f"/out:{exe}", f"/reference:{companion}",
        str(root / "tests/fixtures/recording_companion/PeerHarness.cs"),
    ], check=True)
    return exe


def observed_after_write(peer):
    peer.stdin.write("\n")
    peer.stdin.flush()
    return peer.stdout.readline().strip()


@pytest.mark.parametrize("extension", [".bdf", ".vhdr", ".bvrh"])
def test_shared_folder_requires_live_peer_and_fresh_writes(tmp_path, compiled_peer, extension):
    folder = tmp_path / "lab mailbox"
    folder.mkdir()
    peer = subprocess.Popen([str(compiled_peer), "--folder", str(folder)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    host, key, visit = str(folder), "00" * 16, "11" * 16
    family = "biosemi" if extension == ".bdf" else "brainvision"
    try:
        assert peer.stdout.readline().strip() == "0"
        def link_state():
            peer.stdin.write(":link\n")
            peer.stdin.flush()
            return peer.stdout.readline().strip()

        assert link_state() == "idle"
        receipt = client._exchange(host, key, b"FPLK2 " + b"1" * 32 + b" " + b"2" * 32)
        assert receipt.startswith(b"receipt ") and link_state() == "checking"
        with pytest.raises(TimeoutError):
            client._exchange(host, key, b"FPAK2 " + b"0" * 32 + b" " + b"3" * 32)
        assert link_state() == "checking"
        assert client.check_connection(host, key) == client.LINK_SUCCESS
        assert link_state() == "confirmed"
        assert not client.probe(host, key, visit, family)[0]
        header, signal, frame = synthetic_recording(tmp_path / "eeg", extension)
        peer.stdin.write(str(header) + "\n")
        peer.stdin.flush()
        assert observed_after_write(peer) == "idle"
        for state in ("idle", "ready"):
            with signal.open("ab") as output:
                output.write(bytes(frame))
            assert observed_after_write(peer) == state
        assert client.probe(host, key, visit, family) == (True, header.name)
    finally:
        peer.kill()
        peer.communicate(timeout=5)
    offline = client.BIOSEMI_FOLDER_OFFLINE if family == "biosemi" else client.FOLDER_ERROR
    # Leave the authentic ready reply on disk. A new challenge must still fail.
    assert client.probe(host, key, visit, family) == (False, offline)
    with pytest.raises(ConnectionError, match="older reply"):
        client.check_connection(host, key)
    folder.rename(tmp_path / "drive disconnected")
    assert client.probe(host, key, visit, family) == (False, offline)
    with pytest.raises(ConnectionError, match="Folder unavailable"):
        client.check_connection(host, key)


def test_compiled_peer_requires_fresh_complete_bdf_records(tmp_path, monkeypatch, compiled_peer):
    peer = subprocess.Popen([str(compiled_peer)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True)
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
        assert client.probe("127.0.0.1", "ff" * 16, visit) == (False, client.BIOSEMI_OFFLINE)
        with pytest.raises(ConnectionError):
            client.check_connection("127.0.0.1", "ff" * 16)
        assert "Connected" in client.check_connection("127.0.0.1", "00" * 16)
        expect("create this visit")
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
            assert observed_after_write(peer) == "idle"
            expect("not growing")
            stream.write(bytes(6))
        assert observed_after_write(peer) == "ready"
        assert "Connected" in client.check_connection("127.0.0.1", "00" * 16)
        assert check() == (True, path.name)
        assert client.probe("127.0.0.1", "00" * 16, "44" * 16) == (False, client.BIOSEMI_OFFLINE)
        assert check() == (True, path.name)
        deadline = time.monotonic() + 7
        while check()[0]:
            assert time.monotonic() < deadline
            time.sleep(0.2)
        expect("not growing")
        with path.open("ab", buffering=0) as stream:
            stream.write(bytes(6))
            assert observed_after_write(peer) == "idle"
            expect("not growing")
            stream.write(bytes(6))
        assert observed_after_write(peer) == "ready"
        assert check() == (True, path.name)
        path.rename(tmp_path / "previous.bdf")
        expect("Cannot read")
        # A different file at the same path needs a new operator selection.
        moved = tmp_path / "replacement.bdf"
        moved.write_bytes(header + bytes(600))
        moved.replace(path)
        expect("create this visit")
        visit = "22" * 16
        assert check() == (False, client.BIOSEMI_OFFLINE)
        # A different operator can test connectivity without extending the first visit.
        for _ in range(5):
            time.sleep(1.02)
            assert "Connected" in client.check_connection("127.0.0.1", "00" * 16)
        expect("create this visit")
    finally:
        peer.kill()
        peer.communicate(timeout=5)


@pytest.mark.parametrize(("backend", "expected"), [
    ("serial", "biosemi"), ("biosemi_active_three", None),
    ("brainproducts_triggerbox", None), ("brainproducts_parallel", None),
    ("unicorn_udp", None), (None, None),
])
def test_recorder_selected_by_studio_backend(backend, expected):
    assert client.recorder_family(backend) == expected


@pytest.mark.parametrize("extension", [".vhdr", ".bvrh"])
def test_brainvision_checks_signal_growth_and_identity(tmp_path, monkeypatch, compiled_peer,
                                                      extension):
    header = tmp_path / ("visit" + extension)
    if extension == ".vhdr":
        signal = tmp_path / "visit-signal.eeg"
        content = (
            "Brain Vision Data Exchange Header File Version 1.0\n[Common Infos]\n"
            "NumberOfChannels=2\nDataFile=$b-signal.eeg\nDataFormat=BINARY\n"
            "DataOrientation=MULTIPLEXED\n[Binary Infos]\nBinaryFormat=IEEE_FLOAT_32\n"
        )
    else:
        signal = header.with_suffix(".bvrd")
        content = json.dumps({"EEGModality": {
            "Channels": [{"Name": "C3"}, {"Name": "C4"}],
            "BVRFFiles": {"DataFile": {"NumericDataType": "Single"}},
        }})
    peer = subprocess.Popen([str(compiled_peer)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True)
    visit = "33" * 16

    def check():
        return client.probe("127.0.0.1", "00" * 16, visit, "brainvision")

    def expect(fragment):
        deadline = time.monotonic() + 3
        while True:
            ready, message = check()
            if not ready and fragment in message:
                return
            assert time.monotonic() < deadline, (ready, message)
            time.sleep(0.05)

    def select(path):
        peer.stdin.write(str(path) + "\n")
        peer.stdin.flush()

    try:
        monkeypatch.setattr(client, "PORT", int(peer.stdout.readline()))
        expect("select its header")
        select(header.with_suffix(".bdf"))
        expect("Cannot read")
        header.write_text("bad header", encoding="utf-8")
        select(header)
        expect("Cannot read")
        header.write_text(content, encoding="utf-8-sig")
        expect("Cannot read")
        if extension == ".vhdr":
            outside = tmp_path.parent / "other-visit.eeg"
            outside.write_bytes(bytes(800))
            for invalid_name in ("../other-visit.eeg", "NUL.eeg"):
                header.write_text(content.replace("$b-signal.eeg", invalid_name), encoding="utf-8")
                expect("Cannot read")
            header.write_text(content, encoding="utf-8")
        # Publish the initial frames together. Seeing an empty file first would
        # count the initial write as one of the two required growth observations.
        initial = tmp_path / "initial.bin"
        initial.write_bytes(bytes(800))
        initial.rename(signal)
        expect("No new EEG")
        with signal.open("ab", buffering=0) as writer:
            marker = header.with_suffix(".vmrk" if extension == ".vhdr" else ".bvrm")
            marker.write_bytes(bytes(100))
            writer.write(bytes(7))
            expect("No new EEG")
            writer.write(bytes(1))
            assert observed_after_write(peer) == "idle"
            expect("No new EEG")
            writer.write(bytes(8))
        assert observed_after_write(peer) == "ready"
        assert check() == (True, header.name)
        assert not client.probe("127.0.0.1", "00" * 16, visit, "biosemi")[0]
        for _ in range(4):
            time.sleep(1)
            check()
        expect("No new EEG")
        with signal.open("ab", buffering=0) as writer:
            writer.write(bytes(8))
            assert observed_after_write(peer) == "idle"
            expect("No new EEG")
            writer.write(bytes(8))
        assert observed_after_write(peer) == "ready"
        assert check() == (True, header.name)
        header.write_text("incomplete header", encoding="utf-8")
        expect("Cannot read")
        header.write_text(content, encoding="utf-8")
        expect("No new EEG")
        signal.rename(tmp_path / "old.bin")
        expect("Cannot read")
        signal.write_bytes(bytes(8192))
        expect("select its header")
    finally:
        peer.kill()
        peer.communicate(timeout=5)

@contextmanager
def monitor_process(compiled_peer, family):
    process = subprocess.Popen([str(compiled_peer), family], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True)

    def observe(command="sample"):
        process.stdin.write(f"{command}\n")
        process.stdin.flush()
        state = process.stdout.readline().strip()
        assert state in {"idle", "ready", "waiting", "invalid"}, state
        return state

    try:
        yield observe
    finally:
        process.kill()
        process.communicate(timeout=3)


def synthetic_recording(root, extension):
    root.mkdir(exist_ok=True)
    header = root / ("visit" + extension)
    if extension == ".bdf":
        contents = bytearray(b" " * 512)
        for offset, field in [(0, b"\xffBIOSEMI"), (184, b"512"), (252, b"1"), (472, b"2")]:
            contents[offset:offset + len(field)] = field
        header.write_bytes(contents)
        return header, header, 6
    if extension == ".bvrh":
        header.write_text(json.dumps({"EEGModality": {
            "Channels": [{"Name": "A"}, {"Name": "B"}],
            "BVRFFiles": {"DataFile": {"NumericDataType": "Single"}},
        }}))
        signal = header.with_suffix(".bvrd")
    else:
        header.write_text(
            "BrainVision Data Exchange Header File Version 1.0\n[Common Infos]\n"
            "NumberOfChannels=2\nDataFile=visit.eeg\nDataFormat=BINARY\n"
            "DataOrientation=MULTIPLEXED\n[Binary Infos]\nBinaryFormat=IEEE_FLOAT_32\n"
        )
        signal = header.with_suffix(".eeg")
    signal.touch()
    return header, signal, 8


@pytest.mark.parametrize("extension", [".bdf", ".vhdr", ".bvrh"])
def test_seeded_recording_observations(compiled_peer, tmp_path, extension):
    rng = random.Random(7001)
    family = "biosemi" if extension == ".bdf" else "brainvision"
    recordings = [synthetic_recording(tmp_path / side, extension) for side in ("left", "right")]
    active = 0
    header, signal, frame = recordings[active]
    with monitor_process(compiled_peer, family) as observe:
        assert observe() == "waiting"
        assert observe(header) == "idle"
        credited = 0
        for _ in range(300):
            if rng.randrange(8) == 0:
                active = 1 - active
                header, signal, frame = recordings[active]
                assert observe(header) == "idle"
                credited = 0
                continue
            # Grow either the selected signal or the other visit with the same basename.
            path = rng.choice((signal, recordings[1 - active][1]))
            size = rng.choice((0, 1, frame - 1, frame, 10 * frame))
            offset = 512 if extension == ".bdf" else 0
            before = (signal.stat().st_size - offset) // frame
            with path.open("ab") as stream:
                stream.write(bytes(size))
            after = (signal.stat().st_size - offset) // frame
            credited += int(after > before)
            assert observe() == ("ready" if credited >= 2 else "idle")
        # Truncate the selected signal in place. It must be explicitly selected again.
        with signal.open("r+b") as writer:
            writer.truncate(512 if extension == ".bdf" else 0)
        assert observe() == "waiting"
        assert observe(header) == "idle"


@pytest.mark.parametrize("extension", [".vhdr", ".bvrh"])
@pytest.mark.parametrize("change", ["channels and width", "numeric encoding"])
def test_changed_layout_with_equal_frame_size_requires_reselection(
    compiled_peer, tmp_path, extension, change,
):
    header, signal, frame = synthetic_recording(tmp_path, extension)
    with monitor_process(compiled_peer, "brainvision") as observe:
        assert observe(header) == "idle"
        for state in ("idle", "ready"):
            with signal.open("ab") as writer:
                writer.write(bytes(frame))
            assert observe() == state
        content = header.read_text()
        if extension == ".vhdr":
            if change == "channels and width":
                content = content.replace("Channels=2", "Channels=4")
            fmt = "INT_16" if change == "channels and width" else "INT_32"
            content = content.replace("IEEE_FLOAT_32", fmt)
        else:
            obj = json.loads(content)
            eeg = obj["EEGModality"]
            if change == "channels and width":
                eeg["Channels"] += [{"Name": "C"}, {"Name": "D"}]
            eeg["BVRFFiles"]["DataFile"]["NumericDataType"] = (
                "Int16" if change == "channels and width" else "Int32"
            )
            content = json.dumps(obj)
        header.write_text(content + "\n")
        assert observe() == "waiting"
        assert observe(header) == "idle"


@pytest.mark.parametrize(("suffix", "expected"), [
    (b"", "predates version reporting"), (b" v1.2.9", "running Recording Companion 1.2.9"),
    (b" v1.3.3", ""), (b" v1.10.0", ""), (b" vwrong", "could not read"),
])
def test_version_advisory_preserves_recording_readiness(monkeypatch, suffix, expected):
    reply = b"ready " + base64.b64encode(b"visit.bdf") + suffix
    monkeypatch.setattr(client, "_exchange", lambda *_: reply)
    notices = []
    assert client.probe("127.0.0.1", "00" * 16, "11" * 16, on_version=notices.append) == (
        True, "visit.bdf",
    )
    assert len(notices) == 1
    if expected:
        assert expected in notices[0]
    else:
        assert notices == [""]
