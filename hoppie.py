"""Loadsheet to the cockpit over Hoppie's ACARS.

PAC Load Control sends the final loadsheet as a telex from the station PACLD to the flight's callsign, the way a real
load controller uplinks it before pushback. The pilot logs on in the aircraft as usual with their own Hoppie code.
PAC's own logon code lives in data/hoppie_logon (or the PAC_HOPPIE_LOGON environment variable) and never leaves the
server. If Hoppie can't be reached, nothing else is affected: the PDF loadsheet works as always."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

STATION = "PACLD"
URL = "https://www.hoppie.nl/acars/system/connect.html"
TIMEOUT = 15
MAX_REPLY_BYTES = 64 * 1024
UNCONFIRMED = "Hoppie delivery unconfirmed"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


@contextmanager
def station_lock(data_dir, station=STATION, *, manual_send=False):
    """One owner per station, sharing PACLD's original lock across versions."""
    if not valid_callsign(station):
        raise ValueError("Invalid station")
    name = f"hoppie-send-{station}.lock" if manual_send else "hoppie-poll.lock" if station == STATION else f"hoppie-poll-{station}.lock"
    with open(os.path.join(str(data_dir), name), "a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True


def _file(data_dir):
    return os.path.join(str(data_dir), "hoppie_logon")


def logon(data_dir):
    import site_mode
    if site_mode.staging():
        return ""    # the test copy has no Hoppie logon: it must not poll PAC's inbox (taking real requests) or send telexes
    k = os.environ.get("PAC_HOPPIE_LOGON", "").strip()
    if not k:
        try:
            k = open(_file(data_dir), encoding="utf-8").read().strip()
        except OSError:
            k = ""
    return k


def save_logon(data_dir, code):
    code = str(code or "").strip()
    if code and not re.fullmatch(r"[A-Za-z0-9]{6,40}", code):
        raise ValueError("That doesn't look like a Hoppie logon code (letters and numbers only).")
    p = _file(data_dir)
    if not code:
        try:
            os.remove(p)
        except OSError:
            pass
        return
    fd, staged = tempfile.mkstemp(prefix=".hoppie-logon-", dir=data_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code)
        os.replace(staged, p)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


def _n(v):
    return "----" if v is None else f"{int(round(v)):,}".replace(",", "")


def telex(d, paper, callsign, edno=1, now=None):
    """The loadsheet as an ACARS telex: short upper-case lines that fit a cockpit screen or printer."""
    now = now or time.time()
    ls, lim = paper.get("loadsheet") or {}, paper.get("limits") or {}
    m = d.get("mission") or {}
    dep = (d.get("origin") or m.get("origin") or {}).get("icao") or d.get("dep") or ""
    arr = (d.get("destination") or m.get("destination") or {}).get("icao") or d.get("arr") or ""
    t = time.gmtime(now)
    lines = [f"LOADSHEET FINAL {time.strftime('%H%MZ', t)}", f"EDNO {edno}",
             f"{callsign}/{time.strftime('%d%b', t).upper()} {dep} {arr}",
             f"{d.get('icao') or d.get('aircraft') or ''} {d.get('tail') or ''}  CREW {ls.get('crew') or '-'}",
             f"ZFW {_n(ls.get('zfw')):>7}  MAX {_n(lim.get('mzfw'))}",
             f"TOF {_n(ls.get('tof')):>7}",
             f"TOW {_n(ls.get('tow')):>7}  MAX {_n(lim.get('mtow'))}",
             f"TIF {_n(ls.get('trip')):>7}",
             f"LAW {_n(ls.get('law')):>7}  MAX {_n(lim.get('mlw'))}",
             f"UNDERLOAD {_n(ls.get('underload'))}"]
    if ls.get("mac_zfw") is not None:
        lines.append(f"MACZFW {ls['mac_zfw']}  MACTOW {ls.get('mac_tow')}")
    lim_cg = ls.get("cg_limits")
    if lim_cg and ls.get("mac_tow") is not None:
        worst = max(ls.get("mac_zfw") or 0, ls.get("mac_tow") or 0)
        low = min(ls.get("mac_zfw") or 99, ls.get("mac_tow") or 99)
        state = "OUTSIDE LIMITS" if worst > lim_cg[1] or low < lim_cg[0] else "NEAR AFT LIMIT" if worst > lim_cg[1] - 2 else "WITHIN LIMITS"
        lines.append(f"CG LIMITS {lim_cg[0]:g}-{lim_cg[1]:g} MAC")
        lines.append(state)
    if ls.get("trim"):
        lines.append("TRIM " + str(ls["trim"]).replace(" (TAKEOFF REF)", "").replace(" UNITS", "U"))
    lines.append(f"PAYLOAD {_n(ls.get('payload'))} LB")
    if ls.get("supy"):
        lines.append(f"SUPY {ls['supy']}")
    dg = d.get("dg") or []
    lines.append(f"DG {len(dg)} ITEMS SEE NOTOC" if dg else "DG NIL  NOTOC NIL")
    lines += ["LMC NIL", "WEIGHTS IN LB", "-- PAC LOAD CONTROL --"]
    # the A300's MCDU shows 24 characters a line: wrap anything longer at a space
    out = []
    for ln in lines:
        while len(ln) > 24:
            cut = ln.rfind(" ", 0, 25)
            cut = cut if cut > 0 else 24
            out.append(ln[:cut].rstrip()); ln = ln[cut:].lstrip()
        out.append(ln)
    return "\n".join(out).upper()


def _request(code, station, to, kind, packet, timeout):
    body = urllib.parse.urlencode({"logon": code, "from": station, "to": to, "type": kind, "packet": packet}).encode()
    req = urllib.request.Request(URL, data=body, headers={"User-Agent": "PAC-LoadControl/1.0"})
    with _OPENER.open(req, timeout=timeout) as response:
        raw = response.read(MAX_REPLY_BYTES + 1)
    return raw[:MAX_REPLY_BYTES].decode("utf-8", "replace").strip(), len(raw) > MAX_REPLY_BYTES


def send(code, to, text, timeout=TIMEOUT, station=STATION):
    """Submit a telex. None means relay acceptance, with peer receipt unknown."""
    import site_mode
    if site_mode.staging():
        return site_mode.NOTE
    if not code:
        return "PAC's Hoppie logon code isn't set up yet."
    to = to.upper()
    if not valid_callsign(to):
        return "Invalid Hoppie recipient."
    try:
        reply, truncated = _request(code, station, to, "telex", text, timeout)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 401:
            return "Hoppie refused: logon rejected."
        return f"{UNCONFIRMED} (HTTP {error.code})."
    except Exception:
        return f"{UNCONFIRMED} (connection failure)."
    if not truncated and re.match(r"^ok(?:\s|$|\{)", reply, re.I):
        rest = reply[2:].strip()
        if not rest or (rest.startswith("{") and brace_end(rest, 0) == len(rest) - 1):
            return None
    if re.match(r"^error(?:\s|$|\{)", reply, re.I):
        return _rejection(reply)
    return f"{UNCONFIRMED} (unexpected response)."


def valid_callsign(text):
    return bool(re.fullmatch(r"[A-Z0-9]{1,8}", text))


def delivery_status(reason):
    if reason is None:
        return "sent"
    if reason.startswith(UNCONFIRMED):
        return "unconfirmed"
    return "failed"


LOADSHEET_REQUESTS = frozenset({
    "LOADSHEET", "REQ LOADSHEET", "REQUEST LOADSHEET",
    "REQ LS", "LS", "REQ LOAD",
})


def is_request(text):
    """Accept only complete commands, not acknowledgments or commentary."""
    t = re.sub(r"\s+", " ", str(text or "").upper()).strip()
    return t in LOADSHEET_REQUESTS


def _rejection(reply):
    # Relay diagnostics can echo credentials. Return only local, fixed messages.
    lowered = reply.lower()
    if "callsign already in use" in lowered:
        return "Hoppie refused: callsign already in use."
    if any(term in lowered for term in ("logon", "password", "credential", "authentication failed", "not authorized")):
        return "Hoppie refused: logon rejected."
    return "Hoppie refused the request."


class PollError(RuntimeError):
    """A failed or partial poll, with any independently framed messages."""

    def __init__(self, reason, messages=()):
        super().__init__(reason)
        self.messages = messages


def brace_end(text, start):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return None


def parse_poll(reply, *, truncated=False):
    """Recover complete top-level records without interpreting a packet as another envelope."""
    reply = reply.strip()
    if not re.match(r"^ok(?:\s|$|\{)", reply, re.I):
        if re.match(r"^error(?:\s|$|\{)", reply, re.I):
            raise PollError(_rejection(reply))
        raise PollError("Unexpected Hoppie poll response")
    messages = []
    header = re.compile(r"\{([A-Za-z0-9_-]{1,32})\s+([A-Za-z0-9_-]{1,24})\s+\{")
    pos, malformed = 2, False
    while pos < len(reply):
        start = reply.find("{", pos)
        if start == -1:
            malformed |= bool(reply[pos:].strip())
            break
        malformed |= bool(reply[pos:start].strip())
        end = brace_end(reply, start)
        if end is None:
            malformed = True
            break  # Without outer framing, subsequent text could be part of the packet.
        match = header.match(reply, start, end)
        packet_end = brace_end(reply, match.end() - 1) if match else None
        if packet_end is not None and packet_end < end and not reply[packet_end + 1:end].strip():
            messages.append((match[1].upper(), match[2].lower(), reply[match.end():packet_end]))
        else:
            malformed = True
        pos = end + 1
    if malformed or truncated:
        reason = "Hoppie poll response exceeded the size limit" if truncated else "Malformed Hoppie poll response"
        raise PollError(reason, messages)
    return messages


def poll(code, timeout=TIMEOUT, *, station=STATION):
    """New station messages as (from, type, text); errors raise PollError."""
    import site_mode
    if site_mode.staging() or not code:
        return []
    try:
        reply, truncated = _request(code, station, "SERVER", "poll", "", timeout)
    except urllib.error.HTTPError as error:
        error.close()
        reason = "Hoppie refused: logon rejected." if error.code == 401 else f"Hoppie poll failed (HTTP {error.code})"
        raise PollError(reason) from None
    except Exception:
        raise PollError("Hoppie poll connection failed") from None
    return parse_poll(reply, truncated=truncated)


OPS = "PACOPS"


def _z(t):
    return time.strftime("%H%MZ", time.gmtime(t)) if t else "----"


def _hm(sec):
    m = max(0, int(round((sec or 0) / 60)))
    return f"{m // 60}H{m % 60:02d}"


def oooi_report(kind, callsign, dep, arr, oooi, eta=None, city=None):
    """PAC Operations' acknowledgment of the aircraft's OOOI times: a departure report after takeoff, an arrival report at the gate."""
    o = oooi or {}
    if kind == "off":
        lines = ["PAC OPS DEPARTURE RPT", f"{callsign} {dep}-{arr}", f"OUT {_z(o.get('out'))}  OFF {_z(o.get('off'))}"]
        if eta:
            lines.append(f"ETA {arr} {_z(eta)}")
        lines += ["TIMES RECORDED", "HAVE A GOOD FLIGHT"]
    else:
        lines = ["PAC OPS ARRIVAL RPT", f"{callsign} {dep}-{arr}", f"ON {_z(o.get('on'))}  IN {_z(o.get('in'))}"]
        if o.get("out") and o.get("in"):
            lines.append(f"BLOCK {_hm(o['in'] - o['out'])}" + (f" FLT {_hm(o['on'] - o['off'])}" if o.get("off") and o.get("on") else ""))
        lines += [f"WELCOME TO {city.upper()[:13]}" if city else "WELCOME", "PLS FILE YOUR PIREP"]
    out = []
    for ln in lines:
        out.append(ln[:24])
    return "\n".join(out).upper()
