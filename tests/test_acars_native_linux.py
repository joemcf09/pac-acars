"""Linux engine, real X-Plane UDP decoding, recovery and PAC filing on synthetic data."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "acars_client")]
if sys.platform != "linux":
    sys.exit(0)
if "--isolated" not in sys.argv:
    with tempfile.TemporaryDirectory(prefix="pac-native-linux-") as directory:
        root = Path(directory)
        data = root / "site"
        data.mkdir()
        shutil.copyfile(ROOT / "data/runways.json", data / "runways.json")
        env = {**os.environ, "PAC_DATA_DIR": str(data), "PAC_SITE": "http://127.0.0.1:1"}
        env.update({f"XDG_{key}_HOME": str(root / key.lower()) for key in ("CONFIG", "DATA", "CACHE", "STATE")})
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated", "--native-linux"], env=env).returncode)

import app as site
import auth
from flightgen import fly
from sim_sources import KG_TO_LB, M_TO_FT, XPlaneSource
from tracker import FlightRecorder

console = sys.stdout, sys.stderr
import client
sys.stdout, sys.stderr = console


def ok(response):
    assert response.status_code == 200, (response.status_code, response.json)
    return response.json


def udp_samples():
    """Feed the real RREF reader through a socket. Pace the recorder on fixture time."""
    names = {name: index for index, (name, _) in enumerate(XPlaneSource.DATAREFS)}
    clock = SimpleNamespace(time=lambda: sample.t, sleep=time.sleep)
    with patch("sim_sources.time", clock), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.bind(("127.0.0.1", 0))
        source = XPlaneSource(port=sender.getsockname()[1])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
            source.sock = receiver
            receiver.bind(("127.0.0.1", 0))
            samples = fly("KCVG", "36C", "KCLT", "36C", t0=time.time() - 7200)
            results = []
            for idx, sample in enumerate(samples):
                fields = {
                    "lat": sample.lat, "lon": sample.lon, "elev_m": sample.alt_ft / M_TO_FT,
                    "agl_m": sample.agl_ft / M_TO_FT, "ias": sample.ias, "gs_ms": sample.gs / 1.94384,
                    "vs_fpm": sample.vs_fpm, "hdg": sample.hdg, "on_ground": sample.on_ground,
                    "eng1": sample.engines_running, "eng2": sample.engines_running, "pbrake": sample.parking_brake,
                    "fuel_kg": sample.fuel_lbs / KG_TO_LB, "weight_kg": sample.weight_lbs / KG_TO_LB,
                    "gear": sample.gear_down, "flaps": sample.flaps, "g": sample.g, "pitch": sample.pitch,
                }
                packet = b"RREF\0" + b"".join(struct.pack("<if", names[key], value) for key, value in fields.items())
                if idx == 200:
                    source.last_rx -= 6
                    source.last_sub -= 6
                    assert source.read() is None
                    sender.settimeout(1)
                    assert sender.recv(512).startswith(b"RREF\0")
                sender.sendto(packet, receiver.getsockname())
                actual = source.read()
                assert actual is not None
                results.append(actual)
            assert abs(results[-1].fuel_lbs - samples[-1].fuel_lbs) < 0.1
            assert abs(results[-1].weight_lbs - samples[-1].weight_lbs) < 0.1
    return results


def verify_flight():
    password = "Synthetic-test-password"
    pid, tail = "PAC0002", "N210PC"
    admin = site.app.test_client()
    ok(admin.post("/api/auth/setup", json={"password": password}))
    with closing(site.db()) as con, con:
        con.execute("""INSERT INTO pilots (id,name,hub,location,status,checkride,rank_override)
                       VALUES (?,?,'KCVG','KCVG','Active','Waived','Senior Captain')""", (pid, pid))
        con.execute("INSERT INTO airframes (reg,type,location,status) VALUES (?,'B733F','KCVG','Available')", (tail,))
    auth._set_password(pid, password)
    web, api = site.app.test_client(), site.app.test_client()
    credentials = {"pilot_id": pid, "password": password}
    ok(web.post("/api/auth/login", json=credentials))
    token = ok(api.post("/api/auth/token", json=credentials))["token"]
    booking = ok(web.post("/api/booking", json={"mission_id": "PAC1022", "aircraft": "B733F", "airframe": tail, "zone_ack": True}))
    ok(web.post("/api/dispatch/sign", json={"requested_at": booking["requested_at"], "reviewed": True,
                "revision": site.releases.revision(booking), "notoc": True}))

    def call_website(method, path, body=None, timeout=10):
        response = api.open(path, method=method, json=body, headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200:
            raise client.ServerError(str(response.json), response.status_code)
        return response.json

    assert client.DEFAULTS["source"] == "X-Plane"
    client.save_config({**client.DEFAULTS, "token": token})
    assert client.CONFIG_PATH.stat().st_mode & 0o077 == 0
    samples = udp_samples()
    with patch.object(client, "server", call_website), patch.object(client.TrackerThread, "start"):
        assert client.start_tracking({"source": "MSFS"})[1] == 400
        assert client.start_tracking({"source": "X-Plane"})[1] == 200
        recorder = client.state["rec"]
        for sample in samples[:400]:
            recorder.update(sample)
        assert recorder.oooi["out"] and not recorder.complete
        client.save_state(recorder)
        assert client.STATE_PATH.stat().st_mode & 0o077 == 0
        client.state.update(rec=None, thread=None)
        reply, status = client.start_tracking({"source": "X-Plane", "resume": True})
        assert status == 200 and reply["resumed"], reply
        recorder = client.state["rec"]
        for sample in samples[400:]:
            recorder.update(sample)
        assert recorder.complete and all(recorder.oooi.values())
        assert recorder.touchdowns and recorder.last.fuel_lbs > 0
        expected = FlightRecorder(recorder.booking)
        for sample in samples:
            expected.update(sample)
        assert recorder.oooi == expected.oooi and recorder.track == expected.track
        assert recorder.touchdowns == expected.touchdowns
        baseline = site.build_pirep(expected.booking, expected)
        engine = client.ui.test_client()
        base = f"http://127.0.0.1:{client.PORT}"
        update = ok(engine.get("/api/state", base_url=base))
        assert "token" not in update["config"] and update["platform"] == "linux"
        assert update["update"]["available"] is False
        with patch.dict(client.state["hello"], latest_linux="99.0.0", latest_app="100.0.0",
                        latest_installer={"url": "/wrong-platform.exe"}):
            info = client.update_info()
            assert info["latest"] == "99.0.0" and info["available"] and not info["can_install"]
            assert engine.post("/api/update/download", json={}, base_url=base).status_code == 400
        result = ok(engine.post("/api/file", json={}, base_url=base))["result"]
        assert result["score"] == baseline["score"]
        assert result["review_status"] == "Accepted", (result["review_status"], result["flags"])
    assert not client.STATE_PATH.exists()
    with closing(site.db()) as con:
        frame = con.execute("SELECT location,cycles FROM airframes WHERE reg=?", (tail,)).fetchone()
        assert tuple(frame) == ("KCLT", 1)
        assert con.execute("SELECT COUNT(*) FROM wallet WHERE pilot_id=? AND kind='flight_pay'", (pid,)).fetchone()[0] == 1
    print("ok  Linux X-Plane UDP decoding, disconnect and resubscribe, saved flight, equivalent evidence and PAC PIREP/pay/movement")


def verify_window():
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{port.getsockname()[1]}"
    env = dict(os.environ, PAC_ACARS_PORT=base.rsplit(":", 1)[1], PAC_ACARS_FROZEN_S="2",
               PAC_ACARS_WINDOW_CMD=f"{sys.executable}|{ROOT / 'tests/fake_window.py'}",
               PAC_FAKE_WINDOW_LOG=str(client.LOG_DIR / "window.log"))
    cmd = [sys.executable, str(ROOT / "acars_client/client.py"), "--native-linux"]

    def poll(predicate, secs=25):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            try:
                with urllib.request.urlopen(base + "/api/ping", timeout=1) as response:
                    info = json.load(response)
                if predicate(info):
                    return info
            except OSError:
                pass
            time.sleep(0.15)
        raise AssertionError((client.LOG_DIR / "acars.log").read_text()[-4000:])

    process = subprocess.Popen(cmd, env=env)
    try:
        active = poll(lambda info: info["window_open"] and info["ui_age_s"] is not None)
        os.kill(active["window_pid"], signal.SIGSTOP)  # stop heartbeat while leaving the child process alive
        recovered = poll(lambda info: info["window_restarts"] == 1 and info["window_pid"] != active["window_pid"])
        assert process.poll() is None
        duplicate = subprocess.run(cmd + ["pacacars://open?sim=X-Plane"], env=env, timeout=10)
        assert duplicate.returncode == 0 and process.poll() is None
        assert poll(lambda info: info["window_pid"] == recovered["window_pid"])
        quit_request = urllib.request.Request(base + "/api/quit", method="POST", data=b"{}",
                                              headers={"Origin": base, "Content-Type": "application/json"})
        with urllib.request.urlopen(quit_request, timeout=2) as reply:
            assert json.load(reply)["ok"]
        assert process.wait(timeout=7) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
    print("ok  Linux engine survived a frozen window, reopened it, handled a duplicate launch and quit")


verify_flight()
verify_window()
