#!/usr/bin/env bash
set -eu
app_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if [[ ${1-} == --uninstall ]]; then
    exec "$app_dir/current/install.sh" --uninstall
fi
exec "$app_dir/current/.venv/bin/python" "$app_dir/current/acars_client/client.py" --native-linux "$@"
