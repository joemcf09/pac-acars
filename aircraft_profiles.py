"""PAC ACARS 1.3: add-on aircraft that don't report their switches through the standard MSFS values.

Study-level add-ons (Fenix, PMDG, iFly) run their own systems, and some of their switches never reach the standard
simulation variables. A light or the parking brake can then read OFF all flight, and PAC ACARS would warn about it
(the PMDG gear-up alerts fixed in 1.2.1 were this kind of problem). A profile says how to read such an aircraft:

  * `lvars`: the add-on's own cockpit variables (L:vars), read through SimConnect like any other value. One is only
    trusted once it has shown it's alive (any of them read non-zero at least once), because MSFS answers 0 for an
    L:var the loaded aircraft doesn't have, and a 0 that means "not there" must never become "switched off".
  * `quiet_lights`: for aircraft whose standard light values may not follow the switches, a light only counts once
    it has changed at least once this flight. Until then it reads as "not reported", so the SOP coach stays quiet
    instead of warning about a light that is really on.

Matching is by the aircraft's title in MSFS (TITLE), case-insensitive. Nothing here ever stops tracking: an unknown
aircraft simply has no profile, and every standard value is read as before.
"""
from __future__ import annotations

LIGHTS = ("beacon", "landing_lt", "strobe", "nav_lt", "taxi_lt")


class Profile:
    def __init__(self, key, name, match, lvars=None, decode=None, quiet_lights=False):
        self.key, self.name, self.patterns = key, name, [m.lower() for m in match]
        self.lvars = lvars or {}           # our key -> (L:var name, unit)
        self.decode = decode or {}         # our key -> function(L:var value) -> standard value
        self.quiet_lights = quiet_lights

    def matches(self, title):
        t = (title or "").lower()
        return any(p in t for p in self.patterns)

    def reader(self):
        return ProfileReader(self)


class ProfileReader:
    """One flight's worth of state for a profile: whether its L:vars are alive, and which lights have moved."""

    def __init__(self, profile):
        self.p = profile
        self.key, self.name, self.lvars = profile.key, profile.name, profile.lvars
        self.alive = False
        self._first = {}
        self._moved = set()

    def apply(self, v, lv):
        """Adjust the standard values `v` in place with the add-on's own values `lv` ({key: value or None})."""
        if any(x not in (None, 0, 0.0) for x in lv.values()):
            self.alive = True
        if self.alive:
            for k, raw in lv.items():
                if raw is None:
                    continue
                fn = self.p.decode.get(k)
                v[k] = fn(float(raw)) if fn else float(raw)
        if self.p.quiet_lights:
            for k in LIGHTS:
                if self.alive and k in lv:
                    continue           # read from the add-on's own switch
                val = v.get(k)
                if val is None:
                    continue
                first = self._first.setdefault(k, val)
                if k not in self._moved and bool(val) != bool(first):
                    self._moved.add(k)
                if k not in self._moved:
                    v[k] = None        # not proven to follow the switch yet: "not reported", so no SOP warning
        return v


def _on_at_least(n):
    return lambda x: 1.0 if x >= n else 0.0


PROFILES = [
    # Fenix A320 family. Its overhead switches are L:vars (0 off / 1 / 2 positions, as in the cockpit).
    Profile("fenix", "Fenix A320", ["fenix", "fnx"], lvars={
        "beacon": ("L:S_OH_EXT_LT_BEACON", "number"),
        "strobe": ("L:S_OH_EXT_LT_STROBE", "number"),          # 0 off, 1 auto, 2 on
        "nav_lt": ("L:S_OH_EXT_LT_NAV_LOGO", "number"),        # 0 off, 1 system 1, 2 system 2
        "landing_lt": ("L:S_OH_EXT_LT_LANDING_L", "number"),   # 0 retract, 1 off, 2 on
        "taxi_lt": ("L:S_OH_EXT_LT_NOSE", "number"),           # 0 off, 1 taxi, 2 take-off
        "pbrake": ("L:S_MIP_PARKING_BRAKE", "number"),
    }, decode={"beacon": _on_at_least(1), "strobe": _on_at_least(1), "nav_lt": _on_at_least(1),
               "landing_lt": _on_at_least(2), "taxi_lt": _on_at_least(1), "pbrake": _on_at_least(1)},
        quiet_lights=True),
    # PMDG 737/777 and iFly 737 MAX: lights through their own systems; gear and flaps are read from where the gear
    # and flaps physically are (sim_sources), which these aircraft always drive.
    Profile("pmdg", "PMDG", ["pmdg"], quiet_lights=True),
    Profile("ifly", "iFly 737 MAX", ["ifly"], quiet_lights=True),
]


def match(title):
    for p in PROFILES:
        if p.matches(title):
            return p
    return None
