# Planning API HTTPS incident and deployment

The reported Staff message can occur after TLS terminates successfully at Caddy. In upstream `659f518`, public mode wraps Flask with Werkzeug ProxyFix but starts Waitress without a trusted proxy. Waitress 3 clears the forwarded headers it has no authority to use. In the isolated Caddy and Waitress 3.0.2 reproduction, the browser connection was HTTPS, Flask received an HTTP request with no forwarded scheme, and the authenticated Staff endpoint returned `403 HTTPS is required.` After the hotfix, the same ingress and request returned 200. The live service process and effective Caddy configuration still need owner confirmation. [Waitress proxy configuration](https://docs.pylonsproject.org/projects/waitress/en/stable/reverse-proxy.html)

The public launcher now lets Waitress accept the scheme and client address from its own loopback proxy only. Caddy preserves the original Host, and Waitress continues clearing other forwarding headers. The documented topology is public HTTPS ingress → Caddy → Waitress on `127.0.0.1:5050`. Keep that backend private and treat processes on the PAC server that can connect as the trusted host boundary. Caddy must overwrite incoming scheme and client-address forwarding values at its trust boundary. For Cloudflare in front of Caddy, verify HTTPS to the origin and Full (strict) before changing any settings. Do not switch to Flexible or replace forwarded headers with a hardcoded HTTPS value. [Caddy reverse proxy behavior](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#defaults) · [Cloudflare Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)

## Read-only checks on the PAC server

Run on the host with the existing Linux service. The environment check prints only the status of the relevant switches. It does not print EnvironmentFile contents, command-line arguments, proxy logs, or credentials.

```sh
systemctl is-active pac.service caddy.service
systemctl show pac.service -p MainPID -p FragmentPath -p DropInPaths -p WorkingDirectory
systemctl is-active cloudflared.service nginx.service
pid=$(systemctl show pac.service -p MainPID --value)
sudo python3 - "$pid" <<'PY'
from pathlib import Path
import sys

pid = int(sys.argv[1])
if pid <= 0:
    raise SystemExit("PAC is not running.")
values = {}
for entry in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
    key, _, value = entry.partition(b"=")
    if key in (b"PAC_PUBLIC", b"PAC_HOST", b"PAC_PORT", b"PAC_PLANNING_ALLOW_LOCAL_HTTP"):
        values[key] = value
print("Public mode:", values.get(b"PAC_PUBLIC", b"").strip().lower() in (b"1", b"true", b"yes"))
print("Numeric loopback bind:", values.get(b"PAC_HOST", b"127.0.0.1") in (b"127.0.0.1", b"::1"))
print("Expected backend port:", values.get(b"PAC_PORT", b"5050") == b"5050")
print("Local HTTP exception set:", values.get(b"PAC_PLANNING_ALLOW_LOCAL_HTTP") == b"1")
PY
live_dir=$(systemctl show pac.service -p WorkingDirectory --value)
"$live_dir/.venv/bin/python" -c 'from importlib.metadata import version; print("Waitress", version("waitress"))'
sudo ss -H -ltn 'sport = :5050'
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
```

Expect public mode and a loopback listener. Review the active public site block locally. Confirm its upstream points at that listener, passes the correct Host, and does not strip or replace the transport scheme with a fixed value. Confirm which service actually terminates origin TLS and whether a CDN reaches Caddy over HTTPS. Share only the results, not the unit files, full Caddyfile or logs. If the service runs from another directory or port, use its actual service configuration for the checks.

The following public check uses a deliberately invalid value. A 401 with `invalid_token` confirms the request reached bearer authentication over recognized HTTPS. A 403 with `Use HTTPS for the Planning API.` identifies the transport failure. A request with no Authorization header can return 401 in both cases.

```sh
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' \
  -H 'Authorization: Bearer invalid-https-probe' \
  https://pac-va.com/api/planning/v1/manifest
```

## Owner rollout

1. On the staging copy, confirm the expected listener and installed proxy configuration. Run `deploy-staging.bat` from the accepted checkout and repeat the public probe using the staging hostname. Use the staging sign-in and a dedicated staging key for Staff and APS acceptance.
2. After approval and merge, pull with GitHub Desktop. On Windows, run `deploy.bat --dry-run` to validate packaging, then `deploy.bat` for the approved production update. The normal updater backs up the shared data, installs a separate release, restarts PAC and health-checks `/up`. The hotfix uses the existing PAC unit and Caddy site when they already match the documented topology. The updater does not install or overwrite Caddy configuration or systemd overrides.
3. If the diagnostics show a mismatch, correct the setting at its existing source. For the shipped systemd topology, the intended values are `PAC_PUBLIC=1`, `PAC_HOST=127.0.0.1` and `PAC_PORT=5050`. Preserve existing environment files and unrelated settings. If a unit override or environment source changed, run `sudo systemctl daemon-reload` and `sudo systemctl restart pac.service`, then check the effective process again. If the proxy does not match the documented topology, reconcile the actual proxy setup before enabling credential traffic.
4. Verify the active public Caddy site already has the Planning API path exclusions from [the shipped Caddyfile](../../deploy/Caddyfile). If it does not, back up the installed file, copy the Planning API matcher and `log_skip @planning` into the existing public site, and keep all other virtual hosts. Apply only after validation.

```sh
sudo cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-pac-int05a
sudoedit /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy.service
```

Only run the Caddy steps when a change is needed. Use an unused backup name if the file already exists. Leave proxy credential-header redaction enabled and apply equivalent access-log exclusions at any additional proxy that logs request URLs.

## Production acceptance and rollback

- Run `systemctl is-active pac.service caddy.service` and `curl -fsS https://pac-va.com/up`. Repeat the invalid-credential probe above and confirm the browser's normal public HTTP entry redirects to HTTPS.
- Sign in as an eligible CEO or Site Administrator. Open **Staff → Administration → Planning API** and verify the status, credentials and audit history. Use the existing scoped credential in APS to test the connection and retrieve a fresh manifest. Keep active keys in the configured credential store. Use a disposable scoped key in staging to test creation, rotation and revocation.
- Verify an existing pilot account can sign in and open its booking or flight workspace. Check ongoing Human and Otto flights, ACARS telemetry and the Interline status using the normal owner views. The hotfix does not require a database migration, key rotation, or data restore.
- If PAC liveness fails, the normal updater attempts rollback. A clean `/up` result does not certify the HTTPS boundary. If the transport or operational smoke checks fail after an approved update, use the recorded previous release and confirm the proxy file too.

```sh
sudo bash /home/pac/pac-acars/current/deploy/rollback.sh --list
sudo bash /home/pac/pac-acars/current/deploy/rollback.sh
systemctl is-active pac.service caddy.service
curl -fsS https://pac-va.com/up
```

If Caddy was changed for this update, restore its matching backup and validate before reloading:

```sh
sudo cp -a /etc/caddy/Caddyfile.before-pac-int05a /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy.service
```

Restore only a service configuration change made for this rollout. Preserve existing protected configuration, credentials and the shared planning database. Repeat the public probe and Staff smoke check after recovery. The previous release may still have the Planning API HTTPS detection fault.
