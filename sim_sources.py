"""Telemetry sources for the PAC ACARS tracker.

Every source returns a Telemetry snapshot from read(). Units are fixed:
feet, knots, feet per minute, pounds, degrees. `t` is simulation-clock
epoch seconds so a time-compressed demo flight still produces correct
durations.
"""
from __future__ import annotations

import math
import socket
import struct
import time
from dataclasses import dataclass, asdict

KG_TO_LB = 2.20462262185
M_TO_FT = 3.28084


def altimeter_alt(indicated, true_ft):
    """The altitude the pilot sees: the altimeter reading (on STD that is the flight level, so FL360 reads
    36,000 even on a warm day when the aircraft is really higher). Falls back to the true altitude if the
    aircraft doesn't drive the simulator's own altimeter."""
    if indicated is None or abs(indicated - true_ft) > 5000:
        return true_ft
    return indicated


def msfs_gear_down(handle, extended_pct, positions=()):
    """Down when any source says so. 1.4.5: also each leg's own position (GEAR CENTER/LEFT/RIGHT POSITION, 0 to 1),
    because the PMDG 737 can leave both the standard handle and the total-extension value reading up with the gear
    down, which gave false GEAR UP calls at the 1,000 and 500 ft gates. Up only when something reports it and nothing
    reports down."""
    legs = [float(p) for p in positions if p is not None]
    if legs and min(legs) >= 0.95:
        return True
    if extended_pct is not None and float(extended_pct) >= 95:
        return True
    if handle is not None and float(handle) >= 0.5:
        return True
    return not (legs or extended_pct is not None or handle is not None)   # no gear data at all: never warn


def msfs_flaps(handle, te_pct):
    """1.3: the flap handle, unless it reads up while the flaps are visibly out (add-ons that run their own flap lever,
    such as the PMDG and iFly 737s): then where the trailing-edge flaps really are."""
    h = float(handle) if handle is not None else 0.0
    if h <= 0.01 and te_pct is not None and float(te_pct) > 5:
        return round(float(te_pct) / 100, 3)
    return h


@dataclass
class Telemetry:
    t: float
    lat: float
    lon: float
    alt_ft: float
    agl_ft: float
    ias: float
    gs: float
    vs_fpm: float
    hdg: float
    on_ground: bool
    engines_running: bool
    parking_brake: bool
    fuel_lbs: float
    weight_lbs: float
    gear_down: bool
    flaps: float
    g: float
    touchdown_fpm: float | None = None
    slew: bool = False
    pitch: float | None = None      # degrees, positive nose up
    sim_rate: float | None = None   # 1.0 = real time
    paused: bool = False
    true_alt_ft: float | None = None  # height above sea level; alt_ft is the altimeter reading
    # PAC ACARS 1.1: read when the aircraft provides them (None = not available from this aircraft or sim)
    bank: float | None = None         # degrees, positive right wing down
    beacon: bool | None = None
    landing_lights: bool | None = None
    strobe: bool | None = None
    nav_lights: bool | None = None
    taxi_light: bool | None = None
    num_engines: int | None = None    # engines the loaded aircraft has (to spot the wrong aircraft)
    cg_pct: float | None = None       # 1.1.7: center of gravity, % of the mean aerodynamic chord (MSFS only)
    # PAC ACARS 1.2: per-engine running states (None = not available from this aircraft or sim)
    eng1_running: bool | None = None
    eng2_running: bool | None = None
    eng3_running: bool | None = None
    eng4_running: bool | None = None
    # PAC ACARS 1.3
    feed_hz: float | None = None      # MSFS frame data: frames a second (None = read value by value, as before 1.3)
    contact: dict | None = None       # the wheels' first contact, frame-exact (MSFS frame data): ias, gs, pitch, bank, g_peak, td
    replay: bool = False              # the sim is showing a replay: nothing is recorded
    aircraft_profile: str | None = None   # an add-on PAC ACARS reads in its own way (aircraft_profiles.py)
    weights_available: bool = True    # gross weight and fuel were reported by the simulator

    def to_dict(self):
        return asdict(self)


def _flag(v):
    """A switch value from the sim as True/False, or None when the aircraft doesn't report it."""
    return None if v is None else float(v) > 0.5


def ground_rate_fpm(hist):
    """Sink rate toward the ground (fpm, positive down) from [(time, height above ground in m)], over the last ~0.5 s
    before the wheels touched. None if there aren't enough samples to say."""
    if len(hist) < 3:
        return None
    t_end = hist[-1][0]
    win = [x for x in hist if t_end - x[0] <= 0.6]
    if len(win) < 3 or win[-1][0] - win[0][0] < 0.15:
        return None
    n = len(win)
    mt = sum(x[0] for x in win) / n
    mh = sum(x[1] for x in win) / n
    den = sum((x[0] - mt) ** 2 for x in win)
    if den <= 0:
        return None
    slope = sum((x[0] - mt) * (x[1] - mh) for x in win) / den      # m/s, negative when descending
    return max(0.0, -slope * 196.850394)


def gc_distance_nm(lat1, lon1, lat2, lon2):
    r = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def gc_interpolate(lat1, lon1, lat2, lon2, f):
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = 2 * math.asin(math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2))
    if d == 0:
        return lat1, lon1
    a = math.sin((1 - f) * d) / math.sin(d)
    b = math.sin(f * d) / math.sin(d)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class SourceError(Exception):
    pass


# --------------------------------------------------------------------------
# Microsoft Flight Simulator 2020 / 2024 (and P3D via SimConnect)
# --------------------------------------------------------------------------
class MSFSSource:
    """Reads MSFS through SimConnect. Every variable is requested with an explicit
    unit so the values never depend on the Python library's defaults."""
    name = "MSFS"
    VARS = {
        "lat": ("PLANE LATITUDE", "degrees"),
        "lon": ("PLANE LONGITUDE", "degrees"),
        "alt": ("PLANE ALTITUDE", "feet"),
        "ind_alt": ("INDICATED ALTITUDE", "feet"),
        "agl": ("PLANE ALT ABOVE GROUND", "feet"),
        "ias": ("AIRSPEED INDICATED", "knots"),
        "gs": ("GROUND VELOCITY", "knots"),
        "vs": ("VERTICAL SPEED", "feet per minute"),
        "hdg": ("PLANE HEADING DEGREES TRUE", "degrees"),
        "on_ground": ("SIM ON GROUND", "bool"),
        "eng1": ("GENERAL ENG COMBUSTION:1", "bool"),
        "eng2": ("GENERAL ENG COMBUSTION:2", "bool"),
        "eng3": ("GENERAL ENG COMBUSTION:3", "bool"),
        "eng4": ("GENERAL ENG COMBUSTION:4", "bool"),
        "pbrake": ("BRAKE PARKING POSITION", "bool"),
        "fuel": ("FUEL TOTAL QUANTITY WEIGHT", "pounds"),
        "weight": ("TOTAL WEIGHT", "pounds"),
        "gear": ("GEAR HANDLE POSITION", "percent over 100"),
        "gear_extended": ("GEAR TOTAL PCT EXTENDED", "percent"),
        "gear_c": ("GEAR CENTER POSITION", "percent over 100"),   # 1.4.5: each leg, for add-ons (PMDG 737)
        "gear_l": ("GEAR LEFT POSITION", "percent over 100"),
        "gear_r": ("GEAR RIGHT POSITION", "percent over 100"),
        "flaps": ("FLAPS HANDLE PERCENT", "percent over 100"),
        "g": ("G FORCE", "gforce"),
        "td": ("PLANE TOUCHDOWN NORMAL VELOCITY", "feet per minute"),
        "slew": ("IS SLEW ACTIVE", "bool"),
        "pitch": ("PLANE PITCH DEGREES", "degrees"),
        "rate": ("SIMULATION RATE", "number"),
        "abstime": ("ABSOLUTE TIME", "seconds"),
        # 1.1: coaching and checks only; a missing one never stops tracking
        "bank": ("PLANE BANK DEGREES", "degrees"),
        "beacon": ("LIGHT BEACON", "bool"),
        "landing_lt": ("LIGHT LANDING", "bool"),
        "strobe": ("LIGHT STROBE", "bool"),
        "nav_lt": ("LIGHT NAV", "bool"),
        "taxi_lt": ("LIGHT TAXI", "bool"),
        "n_eng": ("NUMBER OF ENGINES", "number"),
        "cg": ("CG PERCENT", "percent"),          # 1.1.7: checked against the loadsheet at OUT
        "flaps_te": ("TRAILING EDGE FLAPS LEFT PERCENT", "percent"),   # 1.3: where the flaps really are
    }
    OPTIONAL = ("bank", "beacon", "landing_lt", "strobe", "nav_lt", "taxi_lt", "n_eng", "cg", "gear_extended", "flaps_te",
                "gear_c", "gear_l", "gear_r")
    # Near the ground (landing) only these are re-read each sample; the rest reuse their last value. Each
    # SimConnect request costs ~20 ms, so reading all ~37 took ~0.8 s and the touchdown fell between samples.
    FAST = ("lat", "lon", "agl", "ias", "gs", "vs", "on_ground", "g", "td", "hdg", "pitch")
    CORE = ("lat", "lon", "alt", "ias", "gs", "vs", "on_ground")

    def __init__(self):
        self.sm = None
        self.req = {}
        self.cache = {}
        self._clock = None  # (wall, sim absolute time) to detect pause
        self._last_touchdown_value = None
        self._has_read_touchdown_value = False
        self._fresh_touchdown_value = None
        self._fresh_touchdown_time = None
        self.fast = False          # set by the tracker while landing
        self._missing = {}
        self.feed = None           # 1.3: frame-by-frame data (msfs_frames.FrameFeed) when MSFS gives it
        self.feed_error = None
        self.profile = None        # 1.3: aircraft_profiles.Profile for add-ons with their own switches
        self._title_t = 0

    def connect(self):
        try:
            from SimConnect import SimConnect  # pip install SimConnect
            try:
                from SimConnect import Request
            except ImportError:
                from SimConnect.RequestList import Request
        except ImportError as e:
            raise SourceError("The SimConnect Python package is not installed. Run: pip install SimConnect") from e
        try:
            self.sm = SimConnect()
        except Exception as e:  # sim not running
            raise SourceError("Could not reach Microsoft Flight Simulator. Start the sim and load into the cockpit first.") from e
        self.req = {}
        for k, (n, u) in self.VARS.items():
            try:
                self.req[k] = Request((n.encode(), u.encode()), self.sm,
                                      _time=40 if k in self.FAST else (150 if k not in self.OPTIONAL else 1000))
            except Exception:
                if k not in self.OPTIONAL:
                    raise
        self._start_feed()
        self._load_profile()

    def _start_feed(self):
        """1.3: subscribe to the frame-by-frame block; on any problem keep reading value by value, as in 1.2."""
        self.feed, self.feed_error = None, None
        try:
            import msfs_frames
            self.feed = msfs_frames.FrameFeed(self.sm).start()
        except Exception as e:
            self.feed, self.feed_error = None, str(e)

    def _load_profile(self):
        """1.3: the loaded aircraft's title, to read add-ons (Fenix, PMDG, iFly) the way they report their switches."""
        import aircraft_profiles
        self._title_t = time.time()
        title = None
        try:
            from SimConnect import Request
        except ImportError:
            try:
                from SimConnect.RequestList import Request
            except ImportError:
                Request = None
        try:
            if Request and self.sm:
                if "title" not in self.req:
                    self.req["title"] = Request((b"TITLE", b"string256"), self.sm, _time=5000)
                title = self.req["title"].value
                if isinstance(title, bytes):
                    title = title.decode("utf-8", "replace")
        except Exception:
            title = None
        prof = aircraft_profiles.match(title)
        if prof and (not self.profile or prof.key != self.profile.key):
            self.profile = prof.reader()
            for k, (name, unit) in self.profile.lvars.items():
                try:
                    self.req[f"lv_{k}"] = Request((name.encode(), unit.encode()), self.sm, _time=1000)
                except Exception:
                    pass
        elif not prof:
            self.profile = None

    def _v(self, k, refresh=True):
        """Latest value, or the last good one if this read failed (up to 2 s old). With refresh=False
        (fast landing reads) a value that isn't landing-critical reuses its last reading for up to 30 s."""
        if k not in self.req:
            return None
        if not refresh:
            old = self.cache.get(k)
            if old and time.time() - old[1] < 30:
                return old[0]
            if time.time() - self._missing.get(k, -1e9) < 30:
                return None                 # this aircraft doesn't report it: don't spend a request finding out again
        try:
            val = self.req[k].value
        except Exception:
            val = None
        now = time.time()
        if val is not None:
            self.cache[k] = (val, now)
            self._missing.pop(k, None)
            return val
        self._missing[k] = now
        old = self.cache.get(k)
        return old[0] if old and now - old[1] < 2.0 else None

    def read(self):
        fast = bool(self.fast)
        frame = None
        if self.feed is not None:
            if self.feed.alive():
                frame = self.feed.state.take()
            elif self.feed.failed or (self.feed.state.last_t and time.time() - self.feed.state.last_t > 5):
                self.feed_error = self.feed.failed or "frame data stopped"
                self.feed.stop()
                self.feed = None          # back to value-by-value reads for the rest of the session
        if frame:
            # frame data covers the fast-changing values: read the rest value by value, slowly (they change seldom)
            v = {k: (frame.get(k) if k in frame else self._v(k, refresh=not fast)) for k in self.VARS}
        else:
            v = {k: self._v(k, refresh=(not fast) or k in self.FAST) for k in self.VARS}
        if time.time() - self._title_t > 30 and not fast:
            try:
                self._load_profile()      # the pilot may have loaded another aircraft
            except Exception:
                pass
        if self.profile:
            self.profile.apply(v, {k: self._v(f"lv_{k}", refresh=not fast) for k in self.profile.lvars})
        if any(v[k] is None for k in self.CORE):
            return None  # no fresh data for a core value; the tracker skips it
        num = lambda k, d=0.0: d if v[k] is None else float(v[k])
        td = v["td"]
        on_ground = bool(v["on_ground"])
        touchdown_value = -abs(float(td)) if td else None
        if (self._has_read_touchdown_value and on_ground and touchdown_value is not None
                and (self._last_touchdown_value is None
                     or abs(touchdown_value - self._last_touchdown_value) >= 1.0)):
            self._fresh_touchdown_value = touchdown_value
            self._fresh_touchdown_time = time.time()
        if not on_ground:
            self._fresh_touchdown_value = None
            self._fresh_touchdown_time = None
        self._last_touchdown_value = touchdown_value
        self._has_read_touchdown_value = True
        touchdown_fpm = (self._fresh_touchdown_value
                         if on_ground and self._fresh_touchdown_time is not None
                         and time.time() - self._fresh_touchdown_time <= 2.0 else None)
        # pause: the simulator clock stops while the wall clock keeps going
        now = time.time()
        paused = False
        if v["abstime"] is not None:
            last = getattr(self, "_abs", None)
            if last and now - last[1] >= 1.5:
                paused = abs(float(v["abstime"]) - last[0]) < 0.2
            if not last or now - last[1] >= 1.5:
                self._abs = (float(v["abstime"]), now)
                self._paused = paused
            paused = getattr(self, "_paused", False)
        return Telemetry(
            t=time.time(),
            lat=num("lat"), lon=num("lon"), agl_ft=num("agl", num("alt")),
            alt_ft=altimeter_alt(None if v["ind_alt"] is None else float(v["ind_alt"]), num("alt")), true_alt_ft=num("alt"),
            ias=max(0.0, num("ias")), gs=max(0.0, num("gs")), vs_fpm=num("vs"), hdg=num("hdg") % 360,
            on_ground=on_ground,
            engines_running=any(bool(v[f"eng{i}"]) for i in range(1, 5)),
            eng1_running=_flag(v["eng1"]), eng2_running=_flag(v["eng2"]),
            eng3_running=_flag(v["eng3"]), eng4_running=_flag(v["eng4"]),
            parking_brake=bool(v["pbrake"]), fuel_lbs=num("fuel"), weight_lbs=num("weight"),
            weights_available=all(v[key] is not None and key not in self._missing for key in ("fuel", "weight")),
            gear_down=msfs_gear_down(v["gear"], v["gear_extended"], (v.get("gear_c"), v.get("gear_l"), v.get("gear_r"))),
            flaps=msfs_flaps(v["flaps"], v.get("flaps_te")),
            g=float(frame["g_peak"]) if frame and frame.get("g_peak") is not None else num("g", 1.0),   # 1.3: peak since the last read
            touchdown_fpm=touchdown_fpm,
            feed_hz=frame.get("hz") if frame else None,
            contact=frame.get("contact") if frame else None,
            aircraft_profile=self.profile.key if self.profile else None,
            slew=bool(v["slew"]),
            pitch=-num("pitch") if v["pitch"] is not None else None,
            sim_rate=num("rate", 1.0) or 1.0, paused=paused,
            bank=-num("bank") if v["bank"] is not None else None,   # SimConnect reports right bank as negative
            beacon=_flag(v["beacon"]), landing_lights=_flag(v["landing_lt"]), strobe=_flag(v["strobe"]),
            nav_lights=_flag(v["nav_lt"]), taxi_light=_flag(v["taxi_lt"]),
            num_engines=int(v["n_eng"]) if v["n_eng"] else None,
            cg_pct=round(float(v["cg"]), 1) if v.get("cg") is not None and 0 < float(v["cg"]) < 100 else None,
        )

    def close(self):
        if self.feed:
            self.feed.stop()
        try:
            if self.sm:
                self.sm.exit()
        except Exception:
            pass


# --------------------------------------------------------------------------
# X-Plane 11 / 12 over the built-in UDP interface (no plugin required)
# --------------------------------------------------------------------------
class XPlaneSource:
    name = "X-Plane"
    DATAREFS = [
        ("lat", "sim/flightmodel/position/latitude"),
        ("lon", "sim/flightmodel/position/longitude"),
        ("elev_m", "sim/flightmodel/position/elevation"),
        ("agl_m", "sim/flightmodel/position/y_agl"),
        ("ias", "sim/flightmodel/position/indicated_airspeed"),
        ("gs_ms", "sim/flightmodel/position/groundspeed"),
        ("vs_fpm", "sim/flightmodel/position/vh_ind_fpm"),
        ("hdg", "sim/flightmodel/position/psi"),
        ("on_ground", "sim/flightmodel/failures/onground_any"),
        ("eng1", "sim/flightmodel/engine/ENGN_running[0]"),
        ("eng2", "sim/flightmodel/engine/ENGN_running[1]"),
        ("eng3", "sim/flightmodel/engine/ENGN_running[2]"),
        ("eng4", "sim/flightmodel/engine/ENGN_running[3]"),
        ("pbrake", "sim/cockpit2/controls/parking_brake_ratio"),
        ("pbrake2", "sim/flightmodel/controls/parkbrake"),     # some add-on aircraft only drive this one
        ("fuel_kg", "sim/flightmodel/weight/m_fuel_total"),
        ("weight_kg", "sim/flightmodel/weight/m_total"),
        ("gear", "sim/cockpit2/controls/gear_handle_down"),
        ("flaps", "sim/cockpit2/controls/flap_ratio"),
        ("g", "sim/flightmodel/forces/g_nrml"),
        ("pitch", "sim/flightmodel/position/theta"),
        ("simspeed", "sim/time/sim_speed"),
        ("timeaccel", "sim/time/ground_speed"),   # X-Plane's time acceleration (1x, 2x, 4x...)
        ("paused", "sim/time/paused"),
        ("ind_alt_ft", "sim/cockpit2/gauges/indicators/altitude_ft_pilot"),   # indexes are fixed: only add below
        ("bank", "sim/flightmodel/position/phi"),
        ("beacon", "sim/cockpit/electrical/beacon_lights_on"),
        ("landing_lt", "sim/cockpit/electrical/landing_lights_on"),
        ("strobe", "sim/cockpit/electrical/strobe_lights_on"),
        ("nav_lt", "sim/cockpit/electrical/nav_lights_on"),
        ("taxi_lt", "sim/cockpit/electrical/taxi_light_on"),
        ("n_eng", "sim/aircraft/engine/acf_num_engines"),
        ("vy_ms", "sim/flightmodel/position/local_vy"),   # true vertical speed (m/s), no instrument lag
        ("replay", "sim/time/is_in_replay"),              # 1.3: a replay is never recorded
    ]
    G_WINDOW_S = 0.25   # 1.3: G is averaged over a quarter of a second (X-Plane's g_nrml spikes for single frames)

    def __init__(self, host="127.0.0.1", port=49000, freq=20):
        self.addr = (host, port)
        self.freq = freq
        self.sock = None
        self.values = {}
        self.last_rx = 0.0
        self.last_sub = 0.0
        self._air_vy = None          # last true vertical speed seen while airborne (fpm)
        self._td = None              # (fpm, time) captured at the moment the wheels touched
        self._g_hist = []            # 1.3: (time, g) over the last G_WINDOW_S, for the averaged G
        self._g_peak = None          # 1.3: highest averaged G since the tracker last read

    def _subscribe(self, freq):
        self.last_sub = time.time()
        for idx, (_, ref) in enumerate(self.DATAREFS):
            msg = b"RREF\x00" + struct.pack("<ii400s", freq, idx, ref.encode().ljust(400, b"\x00"))
            try:
                self.sock.sendto(msg, self.addr)
            except OSError:
                pass

    def connect(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        for attempt in range(3):
            self._subscribe(self.freq)
            if self._pump(wait=3.0):
                return
        self.close()
        raise SourceError(f"No data from X-Plane at {self.addr[0]}:{self.addr[1]}. Load a flight in X-Plane first. "
                          "In X-Plane 12, check Settings › Network and make sure incoming connections are allowed "
                          "and the UDP port is 49000.")

    def _pump(self, wait=0.0):
        """Drains every waiting packet without blocking. Waits up to `wait` seconds for the first one.
        Returns True if any data arrived."""
        deadline = time.time() + wait
        got = False
        for _ in range(500):  # hard cap so a flood of packets can never stall the tracker
            try:
                self.sock.settimeout(0.0 if got else max(0.0, deadline - time.time()))
                data, _ = self.sock.recvfrom(8192)
            except (socket.timeout, BlockingIOError):
                break
            except OSError:
                # Windows reports "connection reset" when nothing is listening on the port yet
                if not got and time.time() < deadline:
                    time.sleep(0.1)
                    continue
                break
            if data[:4] != b"RREF":
                continue
            got = True
            self.last_rx = time.time()
            for off in range(5, len(data) - 7, 8):
                idx, val = struct.unpack("<if", data[off:off + 8])
                if 0 <= idx < len(self.DATAREFS):
                    self.values[self.DATAREFS[idx][0]] = val
            # X-Plane has no touchdown-rate value like MSFS, so catch it here, packet by packet: the true vertical
            # speed in the last packet before the wheels touched (what in-sim landing tools measure).
            # 1.1.7 hotfix 1: the rate is measured against the ground, from how fast the height above the ground shrank in the
            # last half second. X-Plane's vertical speeds are against sea level, so on a runway that slopes (common in
            # X-Plane scenery) they read hundreds of fpm too hard. The sea-level rate is kept only as a fallback.
            vy, agl, now_rx = self.values.get("vy_ms"), self.values.get("agl_m"), time.time()
            g_raw = self.values.get("g")
            if g_raw is not None:
                self._g_hist = [x for x in self._g_hist if now_rx - x[0] <= self.G_WINDOW_S] + [(now_rx, g_raw)]
                g_avg = sum(x[1] for x in self._g_hist) / len(self._g_hist)
                self._g_peak = g_avg if self._g_peak is None else max(self._g_peak, g_avg)
            if self.values.get("replay", 0.0) > 0.5:
                # 1.3: a replay's touchdowns are not real ones
                self._air_vy, self._agl_hist, self._td = None, [], None
                continue
            if self.values.get("on_ground", 1.0) <= 0.5:
                if vy is not None:
                    self._air_vy = vy * 196.850394
                if agl is not None:
                    self._agl_hist = [x for x in getattr(self, "_agl_hist", []) if now_rx - x[0] <= 1.0] + [(now_rx, agl)]
            elif self._air_vy is not None or getattr(self, "_agl_hist", None):
                rate = ground_rate_fpm(self._agl_hist) if getattr(self, "_agl_hist", None) else None
                if rate is None and self._air_vy is not None:
                    rate = abs(self._air_vy)
                if rate is not None:
                    self._td = (-abs(rate), now_rx)
                self._air_vy, self._agl_hist = None, []
        return got

    def read(self):
        self._pump()
        now = time.time()
        if now - self.last_rx > 3 and now - self.last_sub > 5:
            self._subscribe(self.freq)  # X-Plane restarted or the flight was reloaded
        if now - self.last_rx > 5 or "lat" not in self.values:
            return None  # stale: the tracker skips this sample and reports a lost connection if it lasts
        v = self.values.get
        g_peak, self._g_peak = self._g_peak, None
        return Telemetry(
            t=time.time(),
            replay=v("replay", 0.0) > 0.5,
            lat=v("lat", 0.0), lon=v("lon", 0.0),
            alt_ft=altimeter_alt(v("ind_alt_ft", None), v("elev_m", 0.0) * M_TO_FT), agl_ft=v("agl_m", 0.0) * M_TO_FT,
            true_alt_ft=v("elev_m", 0.0) * M_TO_FT,
            ias=max(0.0, v("ias", 0.0)), gs=max(0.0, v("gs_ms", 0.0) * 1.94384), vs_fpm=v("vs_fpm", 0.0),
            hdg=v("hdg", 0.0) % 360, on_ground=v("on_ground", 1.0) > 0.5,
            engines_running=any(v(f"eng{i}", 0.0) > 0.5 for i in range(1, 5)),
            eng1_running=(v("eng1") > 0.5) if v("eng1") is not None else None,
            eng2_running=(v("eng2") > 0.5) if v("eng2") is not None else None,
            eng3_running=(v("eng3") > 0.5) if v("eng3") is not None else None,
            eng4_running=(v("eng4") > 0.5) if v("eng4") is not None else None,
            # set only if both brake values say so: an aircraft with its own brake system can leave one stuck
            parking_brake=min(v("pbrake", 0.0), v("pbrake2", v("pbrake", 0.0))) > 0.5,
            fuel_lbs=v("fuel_kg", 0.0) * KG_TO_LB, weight_lbs=v("weight_kg", 0.0) * KG_TO_LB,
            weights_available="fuel_kg" in self.values and "weight_kg" in self.values,
            gear_down=v("gear", 1.0) > 0.5, flaps=v("flaps", 0.0), g=g_peak if g_peak is not None else v("g", 1.0),
            pitch=v("pitch", None), sim_rate=max(v("simspeed", 1.0) or 1.0, v("timeaccel", 1.0) or 1.0), paused=v("paused", 0.0) > 0.5,
            bank=v("bank", None), beacon=_flag(v("beacon", None)), landing_lights=_flag(v("landing_lt", None)),
            strobe=_flag(v("strobe", None)), nav_lights=_flag(v("nav_lt", None)), taxi_light=_flag(v("taxi_lt", None)),
            num_engines=int(v("n_eng")) if v("n_eng", None) else None,
            touchdown_fpm=self._td[0] if self._td and v("on_ground", 1.0) > 0.5 and now - self._td[1] <= 2.0 else None,
        )

    def close(self):
        if self.sock:
            try:
                self._subscribe(0)  # unsubscribe
                self.sock.close()
            except Exception:
                pass


# --------------------------------------------------------------------------
# Demo flight: a time-compressed synthetic flight for testing the pipeline
# --------------------------------------------------------------------------
class DemoSource:
    name = "Demo"

    def __init__(self, origin, destination, cruise_ft=35000, block_fuel_lbs=40000, zfw_lbs=120000, speedup=60):
        self.o, self.d = origin, destination
        self.cruise = max(12000, cruise_ft or 35000)
        self.fuel = float(block_fuel_lbs or 40000)
        self.zfw = float(zfw_lbs or 120000)
        self.speedup = speedup
        self.total_nm = gc_distance_nm(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
        self.state = "parked"
        self.state_t = 0.0
        self.sim_t = time.time()
        self.last_wall = None
        self.flown = 0.0
        self.alt = 0.0
        self.ias = 0.0
        self.vs = 0.0
        self.engines = False
        self.brake = True
        self.on_ground = True
        self.touchdown = None
        self.burn_pph = 7000 + self.zfw / 40

    def connect(self):
        pass

    def close(self):
        pass

    def read(self) -> Telemetry:
        now = time.time()
        wall_dt = 0.0 if self.last_wall is None else now - self.last_wall
        self.last_wall = now
        dt = wall_dt * self.speedup
        # keep ground phases near real time so they remain watchable
        if self.on_ground:
            dt = wall_dt * min(self.speedup, 8)
        self.sim_t += dt
        self.state_t += dt
        s, st = self.state, self.state_t
        gs = 0.0
        remaining = self.total_nm - self.flown

        if s == "parked" and st > 40:
            self._go("push")
        elif s == "push":
            gs = 3.0
            if st > 60:
                self.engines = True
                self._go("taxi")
            self.brake = False
        elif s == "taxi":
            gs = 14.0
            if st > 150:
                self._go("roll")
        elif s == "roll":
            self.ias = min(165.0, self.ias + 4.0 * dt)
            gs = self.ias
            if self.ias >= 160:
                self.on_ground = False
                self._go("climb")
        elif s == "climb":
            self.vs = 2400.0 if self.alt < 10000 else 1800.0
            self.ias = 240.0 if self.alt < 10000 else 290.0
            gs = self.ias * (1 + self.alt / 60000)
            self.alt = min(self.cruise, self.alt + self.vs * dt / 60)
            if self.alt >= self.cruise:
                self.vs = 0
                self._go("cruise")
        elif s == "cruise":
            self.vs = 0
            self.ias = 280.0
            gs = 480.0
            if remaining < self.alt / 1000 * 3.2 + 12:
                self._go("descent")
        elif s == "descent":
            self.vs = -2200.0 if self.alt > 11000 else -1400.0
            self.ias = 280.0 if self.alt > 10000 else 230.0
            gs = self.ias * (1 + self.alt / 60000)
            self.alt = max(2500.0, self.alt + self.vs * dt / 60)
            if self.alt <= 2500:
                self.vs = 0.0  # level at 2,500 ft until the glidepath
            if remaining * 318 <= self.alt + 50 or remaining < 8:
                self._go("approach")
        elif s == "approach":
            # a 3-degree glidepath (about 318 ft per nm) down to the runway, never descending faster than 1,500 fpm
            self.ias = 145.0
            gs = 140.0
            before = self.alt
            path = max(0.0, (remaining - 0.25) * 318)
            self.alt = max(path, self.alt - 1500 * dt / 60) if self.alt > path else path
            self.vs = (self.alt - before) / dt * 60 if dt > 0 else -750.0
            if self.alt < 60:
                self.vs = -165.0
            if remaining < 0.3:
                self.alt = 0.0
                self.on_ground = True
                self.touchdown = -165.0
                self._go("rollout")
        elif s == "rollout":
            self.vs = 0
            self.ias = max(0.0, 140 - 5.0 * st)
            gs = max(14.0, self.ias)
            if self.ias < 20:
                self._go("taxi_in")
        elif s == "taxi_in":
            self.ias = 0
            gs = 12.0
            if st > 120:
                self._go("park")
        elif s == "park":
            gs = 0.0
            self.brake = True
            if st > 10:
                self.engines = False

        if self.engines:
            self.fuel = max(0.0, self.fuel - self.burn_pph * (0.3 if self.on_ground else 1.0) * dt / 3600)
        self.flown = min(self.total_nm, self.flown + gs * dt / 3600)
        f = self.flown / self.total_nm if self.total_nm else 1
        lat, lon = gc_interpolate(self.o["lat"], self.o["lon"], self.d["lat"], self.d["lon"], f)
        hdg = bearing(lat, lon, self.d["lat"], self.d["lon"])
        return Telemetry(
            t=self.sim_t, lat=lat, lon=lon, alt_ft=self.alt, agl_ft=self.alt,
            ias=self.ias if not (s in ("push", "taxi", "taxi_in")) else gs, gs=gs, vs_fpm=self.vs, hdg=hdg,
            on_ground=self.on_ground, engines_running=self.engines, parking_brake=self.brake,
            fuel_lbs=self.fuel, weight_lbs=self.zfw + self.fuel, gear_down=self.alt < 2500,
            flaps=0.3 if self.alt < 3000 else 0.0, g=1.25 if s == "rollout" and st < 2 else 1.0,
            touchdown_fpm=self.touchdown,
            pitch=(min(8.5, max(0.0, (self.ias - 150) * 0.9)) if s == "roll" else 9.0 if s == "climb" and self.alt < 1500 else
                   5.0 if s == "climb" else 2.5 if s == "cruise" else 4.0 if s == "approach" else 1.0 if not self.on_ground else 0.0),
            bank=0.0, beacon=s not in ("parked",) and not (s == "park" and not self.engines), nav_lights=True,
            landing_lights=(s in ("roll", "approach", "rollout")) or (not self.on_ground and self.alt < 10000),
            strobe=s in ("roll", "climb", "cruise", "descent", "approach", "rollout"), taxi_light=s in ("taxi", "taxi_in"),
            num_engines=2,
        )

    def _go(self, s):
        self.state = s
        self.state_t = 0.0
