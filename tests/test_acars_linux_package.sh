#!/usr/bin/env bash
# Exercise a finished candidate with isolated XDG directories as a normal user.
set -euo pipefail
archive=$1
temp=$(mktemp -d)
engine=
cleanup() {
    if [[ $engine ]]; then kill "$engine" 2>/dev/null || true; wait "$engine" || true; fi
    rm -rf -- "$temp"
}
trap cleanup EXIT
cd -- "$(dirname -- "$archive")"
sha256sum -c "$(basename -- "$archive").sha256"
tar -xzf "$archive" -C "$temp"
cd -- "$temp"/PAC-ACARS-*-linux-x86_64
export HOME="$temp/home" XDG_CONFIG_HOME="$temp/config" XDG_DATA_HOME="$temp/data space"
export XDG_CACHE_HOME="$temp/cache" XDG_STATE_HOME="$temp/state"
mkdir -p -- "$HOME"
./install.sh
data="$XDG_DATA_HOME/pacacars"
launcher="$data/app/pac-acars"
desktop="$XDG_DATA_HOME/applications/pac-acars.desktop"
test -x "$launcher"
test -f "$desktop"
grep -q '^MimeType=x-scheme-handler/pacacars;$' "$desktop"
"$data/app/current/.venv/bin/python" -c 'import flask, sys; assert sys.prefix != sys.base_prefix'

export PAC_SITE=http://127.0.0.1:1
export PAC_ACARS_PORT
PAC_ACARS_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export BROWSER="$temp/browser"
export BROWSER_LOG="$temp/browser.log"
cat > "$BROWSER" <<'EOF'
#!/usr/bin/env sh
printf '%s\n' "$1" >> "$BROWSER_LOG"
EOF
chmod +x "$BROWSER"

"$launcher" --browser &
engine=$!
python3 - <<'PY'
import json
import os
from pathlib import Path
import time
import urllib.request

base = f"http://127.0.0.1:{os.environ['PAC_ACARS_PORT']}"
for _ in range(100):
    try:
        with urllib.request.urlopen(base + "/api/ping", timeout=0.5) as resp:
            assert json.load(resp)["window"] == "browser"
        assert Path(os.environ["BROWSER_LOG"]).read_text().strip() == base + "/"
        break
    except (OSError, AssertionError):
        time.sleep(0.1)
else:
    raise AssertionError("Installed engine did not open the fallback browser.")
PY

if ./install.sh; then echo "Upgrade ran during an active engine." >&2; exit 1; fi
kill "$engine"
wait "$engine"
engine=
cfg="$XDG_CONFIG_HOME/pacacars/config.json"
printf '{"token":"fixture-only"}\n' > "$cfg"
printf 'checkpoint fixture\n' > "$data/flight_state.pkl"
old=$(readlink "$data/app/current")
./install.sh
[[ $(readlink "$data/app/current") != "$old" ]]
test ! -e "$data/app/$old"
grep -q 'fixture-only' "$cfg"
grep -q 'checkpoint fixture' "$data/flight_state.pkl"
"$launcher" --uninstall
test ! -e "$launcher"
test ! -e "$desktop"
test -f "$cfg"
test -f "$data/flight_state.pkl"
echo "ok  unprivileged installation, fallback browser, duplicate engine protection, upgrade and uninstall"
