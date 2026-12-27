#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $EUID == 0 || $(uname -sm) != 'Linux x86_64' ]]; then
    echo "Run this installer as your normal user on Linux x86-64." >&2
    exit 1
fi
xdg_path() {
    if [[ $1 = /* ]]; then printf '%s\n' "$1"; else printf '%s/%s\n' "$HOME" "$2"; fi
}

config_home=$(xdg_path "${XDG_CONFIG_HOME-}" .config)
data_home=$(xdg_path "${XDG_DATA_HOME-}" .local/share)
export XDG_CONFIG_HOME="$config_home" XDG_DATA_HOME="$data_home"
data_dir="$data_home/pacacars"
app_dir="$data_dir/app"
desktop="$data_home/applications/pac-acars.desktop"
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)

mkdir -p -m 700 -- "$data_dir"
chmod 700 -- "$data_dir"
exec 9>>"$data_dir/engine.lock"
if ! flock -n 9; then
    echo "Quit PAC ACARS from Settings before installing, upgrading or uninstalling." >&2
    exit 1
fi

if [[ ${1-} == --uninstall ]]; then
    rm -f -- "$desktop"
    rm -rf -- "$app_dir"
    command -v update-desktop-database >/dev/null && update-desktop-database "$data_home/applications" || true
    echo "PAC ACARS removed. Settings, recovery data, logs and cache are kept."
    exit 0
fi
if [[ $# != 0 ]]; then
    echo "Usage: ./install.sh [--uninstall]" >&2
    exit 2
fi

python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 11))' ||
    { echo "Install Python 3.11 or newer with venv support." >&2; exit 1; }

mkdir -p -m 700 -- "$app_dir"
mkdir -p -- "$config_home" "$(dirname -- "$desktop")"
release=$(mktemp -d "$app_dir/release.XXXXXXXX")
desktop_tmp=$(mktemp "$desktop.XXXXXXXX")
trap 'rm -rf -- "$release"; rm -f -- "$desktop_tmp" "$app_dir/current.next"' EXIT

cp -R -- "$src"/{acars_client,data,*.py,install.sh,launch.sh,README.md,requirements.txt,release.json} "$release/"
python3 -m venv "$release/.venv"
"$release/.venv/bin/python" -m pip --disable-pip-version-check install -r "$release/requirements.txt"
"$release/.venv/bin/python" -c 'import flask'
install -m 700 -- "$src/launch.sh" "$app_dir/pac-acars"
python3 - "$app_dir" > "$desktop_tmp" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
exe = str(root / "pac-acars").replace("%", "%%")
for char in ('\\', '"', '`', '$'):
    exe = exe.replace(char, '\\' + char)
exe = exe.replace('\\', '\\\\')
icon = str(root / "current/acars_client/assets/pac-acars.png").replace('\\', '\\\\')
print(f"""[Desktop Entry]
Type=Application
Name=PAC ACARS
Comment=Pagani Air Cargo flight tracking
Exec="{exe}" %u
Icon={icon}
Terminal=false
Categories=Game;Simulation;
MimeType=x-scheme-handler/pacacars;
""")
PY

old=$(readlink -- "$app_dir/current" || true)
ln -sfn -- "${release##*/}" "$app_dir/current.next"
mv -Tf -- "$app_dir/current.next" "$app_dir/current"
trap - EXIT
mv -f -- "$desktop_tmp" "$desktop"
if [[ $old =~ ^release\.[[:alnum:]]{8}$ && $old != "${release##*/}" ]]; then
    rm -rf -- "$app_dir/$old"
fi
command -v update-desktop-database >/dev/null && update-desktop-database "$data_home/applications" || true
if command -v xdg-mime >/dev/null; then
    xdg-mime default pac-acars.desktop x-scheme-handler/pacacars || true
fi
echo "PAC ACARS installed. Open it from your application menu or $app_dir/pac-acars."
