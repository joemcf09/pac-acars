"""Optional locally supervised cargo process using PAC's own SQLite and engine."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

import maintenance_lock

POLL_SECONDS = 15
STALE_SECONDS = 120
HEALTH_FILE = "cargo-worker-health.json"


def dedicated():
    return os.environ.get("PAC_CARGO_WORKER") == "dedicated"


def read_health(directory, identity, *, filename):
    try:
        result = json.loads((directory / filename).read_text())
        if result.get("database") == list(identity):
            return result
    except (OSError, ValueError):
        pass
    return {}


def health(runtime):
    try:
        return read_health(runtime.DATA, runtime.database_identity(runtime.DB_PATH),
                           filename=HEALTH_FILE) or {"dedicated": True}
    except OSError:
        return {"dedicated": True}


def save_health(runtime, state, *, filename=HEALTH_FILE):
    fd, temporary = tempfile.mkstemp(prefix=".pac-worker-", dir=runtime.DATA)
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(state, output)
        os.replace(temporary, runtime.DATA / filename)
    finally:
        Path(temporary).unlink(missing_ok=True)


def serve(runtime, stop, *, clocked=False):
    state = {"dedicated": True, "pid": os.getpid()}

    def publish():
        state["database"] = runtime.database_identity(runtime.DB_PATH)
        state["heartbeat"] = time.time()
        save_health(runtime, state)

    def progress(stage, cycle):
        state.update(stage=stage, result="running", at=time.time(), cycle=cycle)
        publish()

    with maintenance_lock.hold(str(runtime.DB_PATH) + ".cargo-stock"):
        while not stop.is_set():
            if clocked:
                line = sys.stdin.readline()
                if not line:
                    return
                now = float(line)
                from unittest.mock import patch
                clock = patch.object(time, "time", return_value=now)
            else:
                from contextlib import nullcontext
                clock = nullcontext()
            with clock:
                state.update(stage="checking", result="waiting", at=time.time())
                publish()
                try:
                    with redirect_stdout(sys.stderr):
                        result = runtime.stock_cargo_orders(background=True, dedicated_owner=True,
                                                             release_reservations=False, progress=progress)
                    if result is None:
                        last = runtime.stock_attempt(local=True)
                        state.update(stage="retry", result="error", last_failure_at=time.time(),
                                     failure=last.get("failure"))
                    elif "stations_visited" in result:
                        state.pop("failure", None)
                        state.update(stage="waiting", result="success", last_success_at=time.time(),
                                     ordinary_admitted=result.get("ordinary_admitted"),
                                     strategic_admitted=result.get("strategic_admitted"))
                    else:
                        state.update(stage="waiting", result="waiting")
                finally:
                    state["next_poll_at"] = time.time() + POLL_SECONDS
                    publish()
            if clocked:
                sys.stdout.write(json.dumps(result) + "\n")
                sys.stdout.flush()
            else:
                stop.wait(POLL_SECONDS)


def supervise(runtime, stop):
    """Keep the separate process with the existing PAC service lifecycle."""
    while not stop.is_set():
        process = None
        try:
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--supervised"],
                                       stdin=subprocess.PIPE)
            while process.poll() is None and not stop.wait(1):
                pass
            if not stop.is_set():
                runtime.app.logger.warning("Cargo process exited (%s), retrying.", process.returncode)
        except OSError:
            runtime.app.logger.exception("Could not start the dedicated cargo process")
        finally:
            if process is not None:
                process.stdin.close()
                if stop.is_set() and process.poll() is None:
                    process.terminate()
        stop.wait(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--supervised", action="store_true")
    parser.add_argument("--clocked", action="store_true", help="Read fixture clocks in an isolated test process")
    args = parser.parse_args()
    if not dedicated() or (args.clocked and os.environ.get("PAC_STAGING") != "1"):
        parser.error("Dedicated mode is required. Fixture clocks require staging.")
    if hasattr(os, "nice"):
        os.nice(5)
    stop = threading.Event()

    def shutdown(*_):
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    with redirect_stdout(sys.stderr):
        import app
        app.db().close()
    if args.supervised:
        def parent_exit():
            sys.stdin.buffer.read(1)
            stop.set()

        threading.Thread(target=parent_exit, daemon=True).start()
    try:
        if args.clocked:
            serve(app, stop, clocked=True)
        else:
            with redirect_stdout(sys.stderr):
                serve(app, stop)
    except maintenance_lock.Busy:
        print("Cargo process already owned for this database.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
