"""PAC ACARS 1.3: MSFS values on every frame, add-on aircraft profiles, the X-Plane replay guard and averaged G.
No simulator here, so SimConnect is a fake that sends frames the way MSFS does (a SIMOBJECT_DATA message per frame
through the dispatch callback), and X-Plane is fed RREF packets over a local socket.
Run from the PAC folder: python tests/test_acars_13.py"""
import ctypes
import socket
import struct
import sys
import threading
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import aircraft_profiles  # noqa: E402
import msfs_frames as MF  # noqa: E402
import sim_sources as SS  # noqa: E402
from tracker import FlightRecorder  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

K = {k: i for i, k in enumerate(MF.KEYS)}
def frame(**kw):
    base = dict(lat=39.05, lon=-84.66, alt=1000, ind_alt=1000, agl=100, ias=140, gs=138, vs=-700, hdg=270, on_ground=0,
                g=1.0, td=0, pitch=-3.0, bank=0.0, rate=1.0, abstime=1000.0)
    base.update(kw)
    return [float(base[k]) for k in MF.KEYS]

# ------------------------------------------------------------------ FrameState
print("Frame bookkeeping")
st = MF.FrameState()
t = 1000.0
for i in range(30):
    st.on_frame(frame(agl=50 - i, g=1.0 + (0.9 if i == 7 else 0)), now=t + i / 30)
a = st.take()
check("the newest frame's values come through", a and a["agl"] == 21.0, a and a["agl"])
check("a one-frame G spike between two reads is kept as the peak", a and abs(a["g_peak"] - 1.9) < 1e-9, a and a["g_peak"])
st.on_frame(frame(g=1.05), now=t + 1.1)
check("the peak starts again after each read", abs(st.take()["g_peak"] - 1.05) < 1e-9)
check("frames a second are measured", st.hz() and 25 <= st.hz() <= 35, st.hz())
# touchdown: the frame the wheels touch, then 1 s of peak G
st.on_frame(frame(on_ground=1, ias=131, gs=129, vs=-160, pitch=-4.5, bank=1.2, g=1.3, td=170), now=t + 2.0)
st.on_frame(frame(on_ground=1, ias=130, g=1.62, td=170), now=t + 2.2)
mid = st.take()
check("the contact is captured on the frame the wheels touch", mid["contact"] and mid["contact"]["ias"] == 131 and mid["contact"]["pitch"] == 4.5
      and mid["contact"]["bank"] == -1.2, mid["contact"])
st.on_frame(frame(on_ground=1, ias=128, g=1.45), now=t + 2.6)
st.on_frame(frame(on_ground=1, ias=125, g=2.4), now=t + 3.5)          # after the 1 s window: not the touchdown's
fin = st.take()
check("its peak G covers the second after contact only", fin["contact"] and abs(fin["contact"]["g_peak"] - 1.62) < 1e-9, fin["contact"])
check("MSFS's touchdown rate rides along with the contact", fin["contact"]["td"] == -170)
check("a finished contact is handed over once", st.take()["contact"] is None)

# ------------------------------------------------------------------ FrameFeed against a fake SimConnect
print("Subscribing to frames through SimConnect (fake)")
Recv, SimObjectData, Exc = None, *MF._structs()
class _Recv(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("dwVersion", ctypes.c_uint32), ("dwID", ctypes.c_uint32)]
Proc = ctypes.CFUNCTYPE(None, ctypes.POINTER(_Recv), ctypes.c_uint32, ctypes.c_void_p)

class Id:
    def __init__(self, v): self.value = v

class FakeDll:
    def __init__(self, reject=None, frames=True):
        self.defs, self.packet, self.reject, self.frames, self.period = [], 0, reject, frames, None
        self.DispatchProc = Proc
    def AddToDataDefinition(self, h, did, name, unit, dtype, eps, datum):
        self.packet += 1
        self.defs.append((name.decode(), unit.decode(), dtype, self.packet))
        return 0
    def GetLastSentPacketID(self, h, pid):
        pid.value = self.packet
    def RequestDataOnSimObject(self, h, rid, did, obj, period, flags, a, b, c):
        self.period = period

class FakeSM:
    def __init__(self, dll):
        self.dll, self.hSimConnect, self.others = dll, None, []
        self.my_dispatch_proc_rd = None
    def new_def_id(self): return Id(7)
    def new_request_id(self): return Id(11)
    def my_dispatch_proc(self, pData, cb, ctx): self.others.append(pData.contents.dwID)

def pump(sm, stop, vals=lambda i: frame(agl=max(0, 30 - i), g=1.0 + (0.5 if i == 12 else 0))):
    i = 0
    while not stop.is_set():
        if sm.my_dispatch_proc_rd is not None:
            if sm.dll.reject:
                m = Exc(); m.dwID = 1; m.dwSendID = sm.dll.defs[sm.dll.reject][3]; m.dwException = 3
                sm.my_dispatch_proc_rd(ctypes.cast(ctypes.pointer(m), ctypes.POINTER(_Recv)), 0, None)
            elif sm.dll.frames and sm.dll.period == MF.SIMCONNECT_PERIOD_SIM_FRAME:
                m = SimObjectData(); m.dwID = 8; m.dwRequestID = 11
                data = (ctypes.c_double * len(MF.KEYS))(*vals(i))
                ctypes.memmove(ctypes.addressof(m.dwData), data, ctypes.sizeof(data))
                sm.my_dispatch_proc_rd(ctypes.cast(ctypes.pointer(m), ctypes.POINTER(_Recv)), 0, None)
                o = _Recv(); o.dwID = 2               # any other message still reaches the library
                sm.my_dispatch_proc_rd(ctypes.pointer(o), 0, None)
                i += 1
        time.sleep(1 / 60)

dll = FakeDll(); sm = FakeSM(dll); stop = threading.Event()
th = threading.Thread(target=pump, args=(sm, stop), daemon=True); th.start()
feed = MF.FrameFeed(sm).start()
check("one block of values, every one as a 64-bit number", [d[0] for d in dll.defs] == [n for _, n, _ in MF.STREAM]
      and all(d[2] == MF.SIMCONNECT_DATATYPE_FLOAT64 for d in dll.defs))
check("requested on every sim frame", dll.period == MF.SIMCONNECT_PERIOD_SIM_FRAME)
time.sleep(1.2)
got = feed.state.take()
check("frames arrive and decode in the right order", got and got["lat"] == 39.05 and got["hdg"] == 270 and feed.alive(), got)
check("other SimConnect messages still go to the library", 2 in sm.others)
check("about 60 frames a second", feed.state.hz() and feed.state.hz() > 30, feed.state.hz())
feed.stop()
check("stopping ends the subscription", dll.period == MF.SIMCONNECT_PERIOD_NEVER)
stop.set(); th.join(1)

dll2 = FakeDll(reject=3); sm2 = FakeSM(dll2); stop2 = threading.Event()
threading.Thread(target=pump, args=(sm2, stop2), daemon=True).start()
try:
    MF.FrameFeed(sm2).start(wait=1.0); refused = False
except RuntimeError as e:
    refused = "rejected" in str(e)
check("if MSFS rejects the block, the feed gives up (and PAC ACARS reads value by value)", refused)
stop2.set()
dll3 = FakeDll(frames=False); sm3 = FakeSM(dll3)
try:
    MF.FrameFeed(sm3).start(wait=0.5); silent = False
except RuntimeError:
    silent = True
check("no frames within the wait: the same fallback", silent)

# ------------------------------------------------------------------ MSFSSource with the frame data
print("MSFS source")
class Req:
    def __init__(self, v): self.value = v
def msfs_with(feed_vals, extra=None, title="Boeing 737-800"):
    src = SS.MSFSSource()
    base = {"lat": 39.0, "lon": -84.6, "alt": 900, "ind_alt": 900, "agl": 40, "ias": 150, "gs": 150, "vs": -600, "hdg": 270,
            "on_ground": 0, "eng1": 1, "eng2": 1, "eng3": 0, "eng4": 0, "pbrake": 0, "fuel": 9000, "weight": 140000, "gear": 1,
            "gear_extended": 100, "flaps": 0.75, "g": 1.0, "td": 0, "slew": 0, "pitch": -3, "rate": 1, "abstime": 1000,
            "bank": 0, "beacon": 1, "landing_lt": 1, "strobe": 1, "nav_lt": 1, "taxi_lt": 0, "n_eng": 2, "cg": 25, "flaps_te": 30, "gear_c": 1, "gear_l": 1, "gear_r": 1}
    base.update(extra or {})
    src.req = {k: Req(base[k]) for k in SS.MSFSSource.VARS}
    src._title_t = time.time() + 1e9
    if feed_vals is not None:
        class F:
            failed, ok = None, True
            state = MF.FrameState()
            def alive(self): return True
            def stop(self): pass
        src.feed = F()
        for i, fv in enumerate(feed_vals):
            src.feed.state.on_frame(fv, now=time.time() - 0.5 + i * 0.016)
    prof = aircraft_profiles.match(title)
    src.profile = prof.reader() if prof else None
    return src
s1 = msfs_with([frame(g=1.0), frame(g=1.74), frame(g=1.1, agl=12)]).read()
check("with frame data the G is the peak between reads", abs(s1.g - 1.74) < 1e-9, s1.g)
check("fast values come from the newest frame", s1.agl_ft == 12 and s1.lat == 39.05, (s1.agl_ft, s1.lat))
check("the rest still read value by value", s1.fuel_lbs == 9000 and s1.weight_lbs == 140000)
s0 = msfs_with(None).read()
check("without frame data nothing changes from 1.2", s0.g == 1.0 and s0.agl_ft == 40 and s0.feed_hz is None and s0.contact is None)
check("flap handle up but flaps out (PMDG/iFly lever): the real flap position", SS.msfs_flaps(0, 30) == 0.3 and SS.msfs_flaps(0.5, 30) == 0.5
      and SS.msfs_flaps(0, 0) == 0 and SS.msfs_flaps(None, None) == 0)

# ------------------------------------------------------------------ aircraft profiles
print("Aircraft profiles")
check("Fenix, PMDG and iFly are recognised by their MSFS title", aircraft_profiles.match("FenixA320 Pagani N320PC").key == "fenix"
      and aircraft_profiles.match("PMDG 737-800BCF PAC").key == "pmdg" and aircraft_profiles.match("iFly 737-MAX8").key == "ifly"
      and aircraft_profiles.match("Asobo A320neo") is None and aircraft_profiles.match(None) is None)
r = aircraft_profiles.match("Fenix A320").reader()
v = {"beacon": 0.0, "strobe": 0.0, "nav_lt": 0.0, "landing_lt": 0.0, "taxi_lt": 0.0, "pbrake": 0.0}
r.apply(v, {"beacon": 0, "strobe": 0, "nav_lt": 0, "landing_lt": 0, "taxi_lt": 0, "pbrake": 0})
check("Fenix L:vars that all read 0 aren't trusted (MSFS answers 0 when they don't exist)", not r.alive and v["beacon"] is None)
v = {"beacon": 0.0, "strobe": 0.0, "nav_lt": 0.0, "landing_lt": 0.0, "taxi_lt": 0.0, "pbrake": 0.0}
r.apply(v, {"beacon": 1, "strobe": 1, "nav_lt": 2, "landing_lt": 1, "taxi_lt": 0, "pbrake": 1})
check("once alive, the Fenix switches are read: beacon on, strobe AUTO = on, landing light OFF (not ON) = off, brake set",
      r.alive and v["beacon"] == 1 and v["strobe"] == 1 and v["nav_lt"] == 1 and v["landing_lt"] == 0 and v["taxi_lt"] == 0 and v["pbrake"] == 1, v)
p = aircraft_profiles.match("PMDG 777F").reader()
seq = [p.apply({"beacon": b, "landing_lt": 0.0, "strobe": None, "nav_lt": 1.0, "taxi_lt": 0.0}, {}) for b in (0.0, 0.0, 1.0, 1.0)]
check("PMDG: a light that hasn't moved this flight reads 'not reported' (no SOP warning)", seq[0]["beacon"] is None and seq[1]["landing_lt"] is None)
check("once it changes, it's trusted", seq[2]["beacon"] == 1.0 and seq[3]["beacon"] == 1.0 and seq[3]["nav_lt"] is None)
src = msfs_with(None, title="FNX320 Pagani")
src.req.update({f"lv_{k}": Req(1) for k in src.profile.lvars})
st_ = src.read()
check("a Fenix flight reads the parking brake from the Fenix switch", st_.parking_brake is True and st_.aircraft_profile == "fenix", (st_.parking_brake, st_.aircraft_profile))

# ------------------------------------------------------------------ X-Plane: averaged G and the replay guard
print("X-Plane")
xp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); xp_sock.bind(("127.0.0.1", 0))
src = SS.XPlaneSource("127.0.0.1", xp_sock.getsockname()[1])
src.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); src.sock.bind(("127.0.0.1", 0))
me = src.sock.getsockname()
idx = {k: i for i, (k, _) in enumerate(SS.XPlaneSource.DATAREFS)}
def send(**vals):
    payload = b"RREF\x00" + b"".join(struct.pack("<if", idx[k], float(v)) for k, v in vals.items())
    xp_sock.sendto(payload, me)
base = dict(lat=39.0, lon=-84.6, elev_m=300, agl_m=10, ias=140, gs_ms=70, vs_fpm=-600, hdg=270, on_ground=0, g=1.0, replay=0)
for g in (1.0, 1.0, 1.0, 3.0, 1.0):          # one frame at 3.0 G
    send(**dict(base, g=g)); time.sleep(0.03)
s = src.read()
check("a single-frame G spike is averaged over a quarter second", 1.2 < s.g < 2.0, s.g)
check("not a replay", s.replay is False)
send(**dict(base, replay=1, on_ground=0, agl_m=5, vy_ms=-3)); time.sleep(0.02)
send(**dict(base, replay=1, on_ground=1, agl_m=0)); time.sleep(0.05)
s = src.read()
check("during a replay the sample is marked as one", s.replay is True)
check("a replay's touchdown isn't captured as a landing rate", s.touchdown_fpm is None and src._td is None)

# ------------------------------------------------------------------ the tracker: replays and the frame-exact contact
print("Tracker")
from flightgen import fly  # noqa: E402
bk = {"flight_number": "PAC1300", "mission": {"origin": {"icao": "KCVG", "lat": 39.0488, "lon": -84.6678},
      "destination": {"icao": "KMIA", "lat": 25.7959, "lon": -80.287}}, "aircraft": "B738F"}
import analysis  # noqa: E402
rw = analysis.runways(ROOT / "data")
samples = fly("KCVG", rw["KCVG"][0][0], "KMIA", rw["KMIA"][0][0], td_fpm=-180)
base_rec = FlightRecorder(bk)
for s in samples:
    base_rec.update(s)
rec = FlightRecorder(bk)
td_i = next(i for i in range(1, len(samples)) if samples[i].on_ground and not samples[i - 1].on_ground and i > len(samples) // 2)
cruise_i = len(samples) // 2
import dataclasses  # noqa: E402
for i, s in enumerate(samples):
    if i == cruise_i:   # a replay of a "landing" in the middle of cruise
        for k in range(6):
            rec.update(dataclasses.replace(s, t=s.t + 0.1 * k, replay=True, on_ground=True, agl_ft=0, gs=120, alt_ft=800))
    if i == td_i:
        s = dataclasses.replace(s, contact={"t": s.t - 0.2, "ias": 133.0, "gs": 131.0, "pitch": 4.2, "bank": -0.8, "vs": -175.0,
                                            "g_peak": 1.58, "td": -176.0, "source": "frame"}, feed_hz=58.3, aircraft_profile="pmdg")
    rec.update(s)
L = rec.landing or {}
check("the replay was skipped: one landing, at the destination", L.get("dist_dest_nm", 99) < 5 and getattr(rec, "replays", 0) == 1
      and rec.position_jumps == base_rec.position_jumps and rec.bounces == base_rec.bounces, (L.get("dist_dest_nm"), getattr(rec, "replays", 0), rec.position_jumps))
check("and a message says it wasn't recorded", any("REPLAY" in m.get("text", "") for m in rec.messages))
c = L.get("contact") or {}
check("the landing keeps the frame-exact contact: speed, pitch, bank", c.get("ias") == 133.0 and c.get("pitch") == 4.2 and c.get("bank") == -0.8, c)
check("its touchdown speed is the contact's", L.get("ias") == 133, L.get("ias"))
check("the touchdown G is at least the contact's peak", L.get("g", 0) >= 1.58, L.get("g"))
ex = rec.export()
check("the record notes the frame rate and the aircraft profile", ex.get("feed_hz") == 58.3 and ex.get("aircraft_profile") == "pmdg")
print("\nACARS 1.3 TESTS " + ("PASSED" if not failures else f"FAILED: {failures}"))
sys.exit(1 if failures else 0)
