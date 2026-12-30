#!/usr/bin/env bash
# Run as the deployment operator during the approved window.
set -euo pipefail
case "${1:-}" in
  production) ROOT=/home/pac/pac-acars; SERVICE=pac; PORT=5050 ;;
  staging) ROOT=/home/pac/pac-staging; SERVICE=pac-staging; PORT=5055 ;;
  *) echo "Usage: sudo bash deploy/compact.sh {production|staging} [recover]" >&2; exit 2 ;;
esac
case "${2:-}" in
  "") ACTION=compact ;;
  recover) ACTION=recover ;;
  *) exit 2 ;;
esac
[ "$(id -u)" -eq 0 ] || { echo "Run as the deployment operator with sudo." >&2; exit 2; }
export PAC_DEPLOY_ROOT="$ROOT"
export PAC_HEALTH_URL="http://127.0.0.1:$PORT/up"
export PAC_SVC_ISACTIVE="systemctl is-active --quiet $SERVICE"
. "$ROOT/current/deploy/lib.sh"
deploy_lock
run_task() {
  runuser -u pac -- "$CURRENT_LINK/.venv/bin/python" "$CURRENT_LINK/database_compaction.py" \
    "$SHARED_DATA/logbook.db" "$@"
}
if [ "$ACTION" = compact ]; then
  systemctl is-active --quiet "$SERVICE"
  run_task check
fi
systemctl stop "$SERVICE"
[ "$(systemctl show -p ActiveState --value "$SERVICE")" = inactive ]
result=0
run_task "$ACTION" --writers-stopped || result=$?
if run_task boot-check; then
  systemctl start "$SERVICE"
  health_gate || die "PAC did not pass the restart health check. See the service log."
else
  die "PAC remains stopped. Run the offline recovery command before restarting it."
fi
exit "$result"
