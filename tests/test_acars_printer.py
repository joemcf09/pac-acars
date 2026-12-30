"""PAC ACARS 1.4.2: the company printer (loadsheet editions and reports from the website plus the flight's company and
weather messages), its read marks, the plain-text feed for the X-Plane banner script, and the installer step.
Run from the PAC folder: python tests/test_acars_printer.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "acars_client"
failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


PROBE = r'''
import sys, json, time
from unittest.mock import patch
sys.argv = ['client.py']; sys.path.insert(0, CLIENT)
import client
from pathlib import Path
client.CONFIG_PATH = Path(CFG)            # never touch the developer's own settings
class Rec:                                 # just what the printer reads from a flight recorder
    practice = False
    messages = [{"t": 1764800000.0, "text": "PAC OCC  ARRIVAL KJFK STAND 7B, HANDLING READY", "kind": "ul"},
                {"t": 1764800100.0, "text": "KJFK 031351Z 31012KT 10SM FEW040", "kind": "wx"},
                {"t": 1764800200.0, "text": "TAKEOFF ROLL", "kind": "info"}]
client.state["rec"] = Rec()
client.state["hello"] = {"booking": {"flight_number": "PAC812", "uplinks": [
    {"id": "1764799000000-0", "at": 1764799000.0, "kind": "loadsheet", "from": "PACLD", "title": "LOADSHEET FINAL EDNO 1",
     "text": "LOADSHEET FINAL 1412 EDNO 1\nPAC812/03 KORD KJFK\n@@ not a header", "important": True}]}}
c = client.ui.test_client()
out = {}
p = c.get('/api/printer'); out['json'] = p.get_json(); out['cors'] = p.headers.get('Access-Control-Allow-Origin')
out['txt'] = c.get('/api/printer.txt').get_data(as_text=True)
import threading
held = threading.Event(); release = threading.Event()
def hold():
    with client.lock():
        held.set(); release.wait(3)
threading.Thread(target=hold, daemon=True).start(); held.wait(2)
t0 = time.time(); busy_txt = c.get('/api/printer.txt').get_data(as_text=True); out['busy_s'] = time.time() - t0
release.set()
out['busy_same'] = busy_txt == out['txt']
out['state1'] = client.printer_summary()
c.post('/api/printer/read?id=1764799000000-0')
out['after_one'] = c.get('/api/printer').get_json()
out['state2'] = client.printer_summary()
c.post('/api/printer/read', json={})
out['after_all'] = c.get('/api/printer').get_json()
out['cfg'] = json.loads(Path(CFG).read_text())

client.state.update(rec=None, native=True)
book = client.state['hello']['booking']
first = dict(id='telex-first', at=1764800300.0, kind='company', text='Call operations', **{'from': 'PAC OCC'})
second = {**first, 'id': 'telex-second', 'at': 1764800400.0}
read_telex = {**first, 'id': 'telex-read'}
book['uplinks'].append(read_telex)
client.printer_mark_read([read_telex['id']])
original = book['uplinks'][:]
history = iter(([], [first], [first], [first, second], [first, second]))
def deliver(_):
    book['uplinks'] = original + next(history)
with patch.object(client.time, 'sleep', side_effect=deliver), patch.object(client, 'play_chime') as play:
    try:
        client.chime_watch()
    except StopIteration:
        out['company_chimes'] = play.call_count
out['company_unread'] = c.get('/api/state').json['printer']['company_unread']
out['company_tray'] = client.tray_status()[1]
c.post('/api/printer/read', json={'ids': [first['id']]})
out['company_one_left'] = c.get('/api/state').json['printer']['company_unread']
c.post('/api/printer/read', json={'ids': [second['id']]})
out['company_cleared'] = c.get('/api/state').json['printer']['company_unread']
client.state['rec'] = Rec()
client.state['rec'].messages = [{"t": first["at"] + i + 100, "kind": "ul", "text": "Recorder event"} for i in range(45)]
book['uplinks'].append({**first, 'id': 'telex-retained'})
out['company_retained'] = any(item["id"] == 'telex-retained' for item in c.get('/api/printer').json['items'])
print(json.dumps(out))
'''

with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / "config.json"
    env = {**os.environ, "PAC_ACARS_EDITION": "pac", "PAC_SITE": ""}
    env.pop("PAC_ACARS_PORT", None)
    r = subprocess.run([sys.executable, "-c", f"CLIENT={str(CLIENT)!r}; CFG={str(cfg)!r}\n" + PROBE], cwd=CLIENT, env=env,
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        print(r.stderr[-2000:])
    o = json.loads(r.stdout.strip().splitlines()[-1])

print("Company printer feed")
items = o["json"]["items"]
check("lists the loadsheet and the company and weather messages, newest first, not the flight log",
      [i["kind"] for i in items] == ["wx", "ops", "loadsheet"] and not any("TAKEOFF" in i["text"] for i in items), items)
check("the loadsheet and the stand message are important, the weather isn't",
      [i["important"] for i in items] == [False, True, True])
check("company messages lose the PAC OCC prefix and say who sent them", items[1]["from"] == "PAC OCC" and items[1]["text"].startswith("ARRIVAL KJFK"))
check("each item has a Zulu time", items[2]["z"] == "2156Z", items[2]["z"])
check("all three are unread to start with", o["json"]["unread"] == 3 and o["json"]["important_unread"] == 2)
check("the local feed answers the banner script (CORS)", o["cors"] == "*")

print("Plain-text feed for the X-Plane banner")
check("it answers at once even while the tracker is busy (no freeze in the sim)", o["busy_s"] < 0.2, round(o["busy_s"], 3))
check("and still lists the flight's messages from the last answer", o["busy_same"])
txt = o["txt"]
check("one header line per item with id, important, read, time, sender and title",
      "@@ 1764799000000-0|1|0|2156Z|PACLD|LOADSHEET FINAL EDNO 1\nLOADSHEET FINAL 1412 EDNO 1" in txt, txt)
check("a message line that starts with @@ can't pose as a new item", "\n @@ not a header" in txt and txt.count("\n@@ ") == 2)

print("Read marks")
check("the window's poll includes the printer summary", '"printer": printer_summary()' in (CLIENT / "client.py").read_text(encoding="utf-8"))
check("the app's poll carries a key that changes when an item is read",
      o["state1"]["unread"] == 3 and o["state2"]["unread"] == 2 and o["state1"]["key"] != o["state2"]["key"])
check("reading one (the banner's click) marks only that one",
      [i["read"] for i in o["after_one"]["items"]] == [False, False, True])
check("Mark all read clears the rest", o["after_all"]["unread"] == 0)
check("read marks are kept in settings, so a restart doesn't ring them again", len(o["cfg"].get("printer_seen") or []) == 3)

print("Staff TELEX alerts")
check("native audio chimes once for each new unread TELEX, even before tracking", o["company_chimes"] == 2, o["company_chimes"])
check("both TELEX alerts count in state and light the tray", o["company_unread"] == 2 and "new message" in o["company_tray"])
check("opening one message clears only its alert", o["company_one_left"] == 1 and o["company_cleared"] == 0)
check("newer recorder items do not hide an unread TELEX", o["company_retained"])

print("X-Plane banner script")
lua = (CLIENT / "xplane" / "PAC_ACARS_Banner.lua").read_text(encoding="utf-8")
check("it reads PAC ACARS on this PC only", 'HOST, PORT = "127.0.0.1", 5070' in lua and "http://" not in lua.split("-- Install")[1])
check("it never makes X-Plane wait (1.4.2 froze the sim every 3 seconds)", "socket.http" not in lua and "c:settimeout(0)" in lua
      and "socket.select(nil, { r.conn }, 0)" in lua and 'do_every_frame("pac_banner_frame()")' in lua)
check("banners only important unread messages, with the chime", "it.important and not it.read and not shown[it.id]" in lua
      and "play_sound(chime)" in lua and (CLIENT / "xplane" / "pac_chime.wav").stat().st_size > 1000)
try:
    import lupa   # optional: runs the script against a fake X-Plane when lupa is installed
    L = lupa.LuaRuntime(unpack_returned_tuples=True)
    sent = []
    reply = ("HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\n" + txt)
    L.globals().py_sent = lambda data: sent.append(data)
    L.globals().py_reply = reply
    L.execute(r'''
-- a non-blocking socket: connect is "in progress", it becomes writable a frame later, and the answer arrives in
-- small pieces over several frames before the server closes the connection
waits = 0
package.preload["socket"] = function()
  local S = {}
  function S.tcp()
    local c = { pos = 1, frames = 0 }
    function c:settimeout(t) self.t = t end
    function c:connect(h, p) self.h, self.p = h, p; return nil, "timeout" end
    function c:send(d) py_sent(d); self.req = d; return #d end
    function c:receive(n)
      if self.t ~= 0 then waits = waits + 1 end
      if self.req and self.req:match("^POST") then return nil, "closed", "HTTP/1.0 200 OK\r\n\r\n{}" end
      self.frames = self.frames + 1
      if self.frames % 2 == 1 then return nil, "timeout", "" end
      local piece = py_reply:sub(self.pos, self.pos + 40)
      self.pos = self.pos + 41
      if self.pos > #py_reply then return nil, "closed", piece end
      return nil, "timeout", piece
    end
    function c:close() self.closed = true end
    return c
  end
  function S.select(r, w, t) if t ~= 0 then waits = waits + 1 end; return {}, w end
  return S
end
SCREEN_WIDTH, SCREEN_HIGHT, SCRIPT_DIRECTORY = 1920, 1080, "/nonexistent/"
draws, cbs = {}, {}
function logMsg() end
function do_often(s) cbs.often = s end
function do_every_frame(s) cbs.frame = s end
function do_every_draw(s) cbs.draw = s end
function do_on_mouse_click(s) cbs.click = s end
function add_macro() end
function create_command() end
function XPLMSetGraphicsState() end
graphics = { set_color = function() end, draw_rectangle = function() end }
function draw_string(x, y, t) draws[#draws+1] = t end
function float_wnd_create() return {} end
function float_wnd_set_imgui_builder() end
function float_wnd_set_onclose() end
function float_wnd_set_title() end
imgui = { TextUnformatted = function(t) wtext = t end }
''')
    L.execute(lua)
    g = L.globals()
    for _ in range(3):
        L.execute(g.cbs.often)
    frames = 0
    while frames < 400:
        L.execute(g.cbs.frame)
        frames += 1
        L.execute("draws = {}")
        L.execute(g.cbs.draw)
        if "ARRIVAL KJFK STAND 7B, HANDLING READY" in list(g.draws.values()):
            break
    check("in a fake X-Plane the banner shows the newest important message, read a little each frame",
          "ARRIVAL KJFK STAND 7B, HANDLING READY" in list(g.draws.values()) and frames > 10, frames)
    check("it asks over plain HTTP for the printer feed", sent and sent[0].startswith("GET /api/printer.txt HTTP/1.0"), sent[:1])
    check("no network call ever waits", g.waits == 0, g.waits)
    g.MOUSE_X, g.MOUSE_Y, g.MOUSE_STATUS = 960, 1080 - 90, "down"
    L.execute(g.cbs.click)
    L.execute("pac_banner_window()")
    for _ in range(6):
        L.execute(g.cbs.frame)
    check("clicking it opens the whole message and marks it read in PAC ACARS",
          "STAND 7B" in (g.wtext or "") and sent[-1].startswith("POST /api/printer/read?id=m1764800000000 HTTP/1.0") and g.RESUME_MOUSE_CLICK,
          sent[-1:])
except ImportError:
    print("  (lupa not installed: skipped running the script in a fake X-Plane)")

print("Installer and app")
iss = (CLIENT / "build" / "installer.iss").read_text(encoding="utf-8")
check("the installer offers the banner only when FlyWithLua is found", 'Name: "xpbanner"' in iss and "Check: XPFound" in iss
      and "FlyWithLua\\Scripts" in iss and "x-plane_install_12.txt" in iss)
check("a silent update only refreshes a banner the pilot installed before",
      "WizardSilent() and FileExists(D + 'PAC_ACARS_Banner.lua')" in iss)
check("a copy and the install steps are kept with the app", 'DestDir: "{app}\\X-Plane banner"' in iss
      and (CLIENT / "xplane" / "How to install.txt").exists())
ui = (CLIENT / "ui.html").read_text(encoding="utf-8")
check("PAC ACARS has the Company printer panel", 'id="printerCard"' in ui and "function loadPrinter" in ui and "/api/printer/read" in ui)
check("PAC ACARS is 1.4.6.2 with its changelog", 'VERSION = "1.4.6.2"' in (CLIENT / "client.py").read_text(encoding="utf-8")
      and (CLIENT / "CHANGELOG.txt").read_text(encoding="utf-8").split("\n")[3].startswith("1.4.6.2 (")
      and '#define AppVersion "1.4.6.2"' in iss)

print()
if failures:
    print(f"ACARS PRINTER TESTS FAILED: {len(failures)}")
    sys.exit(1)
print("ACARS printer tests passed.")
