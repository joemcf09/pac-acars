"""PAC ACARS 1.3: MSFS values on every simulator frame.

Before 1.3 PAC ACARS asked MSFS for each value one at a time (about 20 ms a request), so a full round of the landing
values took about a fifth of a second and a G spike or the moment of touchdown could fall between two readings.
This subscribes once to one block of values (SimConnect_RequestDataOnSimObject with SIMCONNECT_PERIOD_SIM_FRAME),
and MSFS sends the whole block on every frame, 30 to 60 times a second. It's Microsoft's documented SimConnect method.

What it keeps between two reads by the tracker:
  * the latest value of everything in the block
  * the peak G since the last read, so a spike between reads is never lost
  * the wheels' first contact, frame-exact: speed, pitch, bank and vertical speed at that frame, and the peak G in
    the second after it

It runs on the SimConnect library's own dispatch thread, so the work per frame is kept tiny. If anything about the
subscription fails (an older SimConnect, a value MSFS rejects, no frames arriving), MSFSSource falls back to the
1.2 way of reading, so tracking never stops because of it.
"""
from __future__ import annotations

import threading
import time

SIMCONNECT_RECV_ID_EXCEPTION = 1
SIMCONNECT_RECV_ID_SIMOBJECT_DATA = 8
SIMCONNECT_DATATYPE_FLOAT64 = 4
SIMCONNECT_PERIOD_NEVER = 0
SIMCONNECT_PERIOD_SIM_FRAME = 3
SIMCONNECT_UNUSED = 0xFFFFFFFF
USER = 0

# What goes in the block: values that change quickly or matter at touchdown. All are standard simulation variables
# every aircraft has, so MSFS never rejects one and the order (which the packet relies on) never shifts.
STREAM = (
    ("lat", "PLANE LATITUDE", "degrees"),
    ("lon", "PLANE LONGITUDE", "degrees"),
    ("alt", "PLANE ALTITUDE", "feet"),
    ("ind_alt", "INDICATED ALTITUDE", "feet"),
    ("agl", "PLANE ALT ABOVE GROUND", "feet"),
    ("ias", "AIRSPEED INDICATED", "knots"),
    ("gs", "GROUND VELOCITY", "knots"),
    ("vs", "VERTICAL SPEED", "feet per minute"),
    ("hdg", "PLANE HEADING DEGREES TRUE", "degrees"),
    ("on_ground", "SIM ON GROUND", "bool"),
    ("g", "G FORCE", "gforce"),
    ("td", "PLANE TOUCHDOWN NORMAL VELOCITY", "feet per minute"),
    ("pitch", "PLANE PITCH DEGREES", "degrees"),
    ("bank", "PLANE BANK DEGREES", "degrees"),
    ("rate", "SIMULATION RATE", "number"),
    ("abstime", "ABSOLUTE TIME", "seconds"),
)
KEYS = tuple(k for k, _, _ in STREAM)


def _structs():
    """The two SimConnect message layouts this needs (as in the SDK's SimConnect.h), defined here so the feed doesn't
    depend on how the Python SimConnect package names them."""
    from ctypes import Structure, c_uint32 as DWORD
    class Recv(Structure):
        _fields_ = [("dwSize", DWORD), ("dwVersion", DWORD), ("dwID", DWORD)]
    class SimObjectData(Recv):
        _fields_ = [("dwRequestID", DWORD), ("dwObjectID", DWORD), ("dwDefineID", DWORD), ("dwFlags", DWORD),
                    ("dwentrynumber", DWORD), ("dwoutof", DWORD), ("dwDefineCount", DWORD), ("dwData", DWORD * 8192)]
    class Exception_(Recv):
        _fields_ = [("dwException", DWORD), ("dwSendID", DWORD), ("dwIndex", DWORD)]
    return SimObjectData, Exception_


class FrameState:
    """The frame-by-frame bookkeeping, separate from SimConnect so it can be tested without a simulator."""

    def __init__(self):
        self.lock = threading.Lock()
        self.latest = None          # {key: value} of the newest frame
        self.frames = 0
        self.first_t = None
        self.last_t = None
        self.g_peak = None          # peak G since the tracker last read
        self.contact = None         # the first wheel contact since the tracker last read
        self._contact_open = None   # contact still collecting its peak G (1 s after the wheels touched)
        self._was_on_ground = None

    def on_frame(self, vals, now=None):
        now = time.time() if now is None else now
        d = dict(zip(KEYS, vals))
        with self.lock:
            self.latest = d
            self.frames += 1
            self.first_t = self.first_t or now
            self.last_t = now
            g = d.get("g")
            if g is not None:
                self.g_peak = g if self.g_peak is None else max(self.g_peak, g)
            ground = bool(d.get("on_ground"))
            if self._was_on_ground is False and ground:
                # the frame the wheels touched: everything as it was at that instant
                self._contact_open = {"t": now, "ias": d.get("ias"), "gs": d.get("gs"), "vs": d.get("vs"),
                                      "pitch": -d["pitch"] if d.get("pitch") is not None else None,
                                      "bank": -d["bank"] if d.get("bank") is not None else None,
                                      "g_peak": g, "td": None, "source": "frame"}
            oc = self._contact_open
            if oc:
                if now - oc["t"] <= 1.0:
                    if g is not None:
                        oc["g_peak"] = max(oc["g_peak"] or g, g)
                    if d.get("td"):
                        oc["td"] = -abs(float(d["td"]))
                else:
                    self._contact_open = None
                if self.contact is None or self.contact is oc:
                    self.contact = oc
            self._was_on_ground = ground

    def take(self):
        """Everything the tracker needs for one sample; resets the between-reads peak."""
        with self.lock:
            if self.latest is None:
                return None
            out = dict(self.latest)
            out["g_peak"] = self.g_peak
            c = self.contact
            out["contact"] = dict(c) if c else None
            self.g_peak = None
            if c is not None and c is not self._contact_open:   # hand a finished contact over once
                self.contact = None
            out["hz"] = self.hz()
            out["age"] = time.time() - self.last_t if self.last_t else None
            return out

    def hz(self):
        if not self.first_t or not self.last_t or self.last_t - self.first_t < 1:
            return None
        return round(self.frames / (self.last_t - self.first_t), 1)


class FrameFeed:
    """The SimConnect side: one data definition, one SIM_FRAME request, and a hook into the library's dispatch."""

    def __init__(self, sm):
        self.sm = sm
        self.state = FrameState()
        self.ok = False
        self.failed = None
        self._sent = set()

    def start(self, wait=2.0):
        import ctypes
        from ctypes import POINTER, cast, c_double
        sm, dll = self.sm, self.sm.dll
        self.def_id = sm.new_def_id()
        self.req_id = sm.new_request_id()
        for _, name, unit in STREAM:
            hr = dll.AddToDataDefinition(sm.hSimConnect, self.def_id.value, name.encode(), unit.encode(),
                                         SIMCONNECT_DATATYPE_FLOAT64, 0, SIMCONNECT_UNUSED)
            if hr not in (0, None):
                raise RuntimeError(f"SimConnect refused {name}")
            pid = ctypes.c_uint32(0)
            try:
                dll.GetLastSentPacketID(sm.hSimConnect, pid)
                self._sent.add(pid.value)
            except Exception:
                pass
        n = len(STREAM)
        SIMCONNECT_RECV_SIMOBJECT_DATA, SIMCONNECT_RECV_EXCEPTION = _structs()
        original = sm.my_dispatch_proc

        def dispatch(pData, cbData, pContext):
            try:
                rid = pData.contents.dwID
                if rid == SIMCONNECT_RECV_ID_SIMOBJECT_DATA:
                    obj = cast(pData, POINTER(SIMCONNECT_RECV_SIMOBJECT_DATA)).contents
                    if obj.dwRequestID == self.req_id.value:
                        vals = cast(ctypes.addressof(obj.dwData), POINTER(c_double * n)).contents
                        self.state.on_frame(list(vals))
                        return
                elif rid == SIMCONNECT_RECV_ID_EXCEPTION:
                    exc = cast(pData, POINTER(SIMCONNECT_RECV_EXCEPTION)).contents
                    if exc.dwSendID in self._sent:
                        self.failed = f"MSFS rejected the frame data (exception {exc.dwException})"
                        return
            except Exception as e:      # never let a frame break the library's dispatch thread
                self.failed = f"frame data: {e}"
            return original(pData, cbData, pContext)

        self._dispatch = dispatch                       # keep references: ctypes callbacks must not be collected
        self._cb = dll.DispatchProc(dispatch)
        sm.my_dispatch_proc_rd = self._cb               # the library's thread picks this up on its next call
        dll.RequestDataOnSimObject(sm.hSimConnect, self.req_id.value, self.def_id.value, USER,
                                   SIMCONNECT_PERIOD_SIM_FRAME, 0, 0, 0, 0)
        deadline = time.time() + wait
        while time.time() < deadline and not self.failed and self.state.frames < 3:
            time.sleep(0.02)
        self.ok = self.state.frames >= 3 and not self.failed
        if not self.ok:
            self.stop()
            raise RuntimeError(self.failed or "no frame data from MSFS")
        return self

    def alive(self):
        return self.ok and not self.failed and self.state.last_t and time.time() - self.state.last_t < 2.0

    def stop(self):
        try:
            self.sm.dll.RequestDataOnSimObject(self.sm.hSimConnect, self.req_id.value, self.def_id.value, USER,
                                               SIMCONNECT_PERIOD_NEVER, 0, 0, 0, 0)
        except Exception:
            pass
        self.ok = False
