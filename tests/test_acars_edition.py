"""One ACARS app, two editions: PAC ACARS (default, unchanged) and PRA ACARS for Pagani Remote Aviation.
Run from the PAC folder: python tests/test_acars_edition.py"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "acars_client"
failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


def probe(edition, code):
    """Imports the app in a fresh Python with the given edition and runs a little code against it."""
    env = {**os.environ, "PAC_ACARS_EDITION": edition, "PAC_SITE": ""}
    env.pop("PAC_ACARS_PORT", None)
    script = f"import sys, json; sys.argv=['client.py']; sys.path.insert(0, {str(CLIENT)!r}); import client\n" + code
    r = subprocess.run([sys.executable, "-c", script], cwd=CLIENT, env=env, capture_output=True, text=True, timeout=120)
    if r.returncode:
        print(r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


SHOW = """
c = client.ui.test_client()
page = c.get('/').get_data(as_text=True)
print(json.dumps({'port': client.PORT, 'site': client.OFFICIAL_SITE, 'prefix': client.OPEN_PREFIX, 'dir': client.E['user_dir'],
  'ping': c.get('/api/ping').get_json()['app'], 'edition': c.get('/api/edition').get_json(),
  'pac_in_page': page.count('PAC ACARS'), 'pra_in_page': page.count('PRA ACARS'), 'wordmark': 'pra-wordmark-white.png' in page,
  'edition_js': 'window.EDITION=' in page, 'accent': '#0F1A33' in page,
  'msg': client.brand('Book a flight on the PAC website. PAC ACARS carries PAC freight.')}))
"""

pac = probe("", SHOW)
check("by default it's PAC ACARS, as before", pac["ping"] == "PAC ACARS" and pac["port"] == 5070 and pac["prefix"] == "pacacars:")
check("PAC's window is served untouched", pac["pra_in_page"] == 0 and not pac["edition_js"] and not pac["accent"])
check("PAC's wording is untouched", pac["msg"] == "Book a flight on the PAC website. PAC ACARS carries PAC freight.")

pra = probe("pra", SHOW)
check("the PRA edition calls itself PRA ACARS", pra["ping"] == "PRA ACARS" and pra["edition"]["airline"] == "Pagani Remote Aviation")
check("it points at PRA's website", pra["site"] == "https://pra.pac-va.com")
check("its own port, link type and settings folder, so both apps can be installed",
      pra["port"] != pac["port"] and pra["prefix"] == "praacars:" and pra["dir"] == "PRA ACARS")
check("its window says PRA and has PRA's logo and colours",
      pra["pac_in_page"] == 0 and pra["pra_in_page"] > 5 and pra["wordmark"] and pra["accent"] and pra["edition_js"])
check("its messages say PRA, but PAC's freight stays PAC's", pra["msg"] == "Book a flight on the PRA website. PRA ACARS carries PAC freight.")
check("PAC-only parts are switched off", pra["edition"]["features"] == {"dispatch": False, "ofp": False, "sayintentions": False, "printer": False})
check("its links go to PRA's pages", pra["edition"]["links"]["missions"] == "/missions" and pra["edition"]["links"]["logbook"] == "/pireps")

# JSON answers from the app's own interface are reworded too
j = probe("pra", "c = client.ui.test_client(); print(json.dumps(c.post('/api/file', json={}).get_json()))")
check("errors from the app's interface are worded for PRA", "PAC" not in json.dumps(j), j)

for f in ("pra-acars.ico", "pra-acars.png", "pra-wordmark-white.png"):
    check(f"the PRA edition's {f} is there", (CLIENT / "assets" / f).exists())
bat = (CLIENT / "build" / "build_acars.bat").read_text()
iss = (CLIENT / "build" / "installer.iss").read_text()
check("build_acars.bat pra builds the PRA edition", 'if /i "%~1"=="pra"' in bat and "PRA ACARS" in bat and "pra.pac-va.com" in bat)
check("the PRA installer has its own AppId (it never replaces PAC ACARS)",
      "{{6B1F3E2A-58C4-4D7B-9E21-3A7C5D0F8B14}" in bat and "AppId={#AppIdValue}" in iss and "0945C192" in iss)
check("from source the app is PAC unless asked", "frozen" in (CLIENT / "edition.py").read_text())
check("edition_build.py is never committed", "edition_build.py" in (ROOT / ".gitignore").read_text())

# Quit always quits (a PRA test showed Yes doing nothing when two questions were stacked)
src = (CLIENT / "client.py").read_text()
sd = src[src.index("def shutdown():"):src.index("def run_tray():")]
check("Quit has a hard stop, so it always ends the app", "threading.Timer(4" in sd and "os._exit(0)" in sd)
ak = src[src.index("def ask(text):"):src.index("def ask(text):") + 1400]
check("questions are one at a time and on top", "_asking.acquire(blocking=False)" in ak and "0x40000" in ak and "0x10000" in ak)

print("\nACARS EDITION TESTS PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
