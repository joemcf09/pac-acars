"""Linux desktop services for the native PAC ACARS launcher."""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess


def xdg(variable, default):
    value = Path(os.environ.get(variable, ""))
    return value if value.is_absolute() else Path.home() / default


def directories(scheme):
    paths = (
        xdg("XDG_CONFIG_HOME", ".config") / scheme,
        xdg("XDG_DATA_HOME", ".local/share") / scheme,
        xdg("XDG_CACHE_HOME", ".cache") / scheme,
        xdg("XDG_STATE_HOME", ".local/state") / scheme,
    )
    for path in paths:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    return paths


def engine_lock(data):
    handle = (data / "engine.lock").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def xplane_running():
    for proc in Path("/proc").glob("[0-9]*/comm"):
        try:
            if proc.read_text(encoding="utf-8", errors="replace").strip().casefold() in {"x-plane", "x-plane-x86_64"}:
                return True
        except OSError:
            pass
    return False


def app_browser():
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "brave-browser", "microsoft-edge"):
        if path := shutil.which(name):
            return path
    return None


def app_flags():
    session = os.environ.get("XDG_SESSION_TYPE")
    if session == "wayland" or (session != "x11" and os.environ.get("WAYLAND_DISPLAY")):
        return ["--ozone-platform=wayland"]
    return ["--ozone-platform=x11"]


def audio_player():
    return next((path for name in ("pw-play", "paplay", "aplay") if (path := shutil.which(name))), None)


def play(path, player):
    return subprocess.Popen([player, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
