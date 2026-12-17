"""One view of a dispatch release, shared by the printed paperwork (static/dispatch.html, which pilots save as a PDF)
and the cockpit tablet's JSON (tablet.py). Both read what complete() adds, so the two can never disagree:

- d["notoc"]: the NOTOC rows (dangerous goods, then other special load), worked out here rather than in the page.
- d["staff"]: the dispatcher and loading supervisor named on the paperwork.
- the shipments' origin and destination handlers, set to this flight's stations.

The weights and fuel both read d["paper"]["loadsheet"], the figures the loadsheet page prints."""
import datetime as dt
import re

import dispatch

LOADING_SUPERVISOR = "R. OKAFOR"
# Codes the NOTOC covers in its dangerous goods section, and codes that are ordinary freight. A unit is "other special
# load" when it carries any code outside both sets (EAT, PER, PES, AVI, HUM, PIL, VAL, HEA, BIG, AOG, ...).
DG_CODES = frozenset({"RLI", "RLM", "RCL", "RFL", "ICE", "RCM", "RMD", "RNG", "RRY", "RXG"})
ORDINARY = frozenset({"GEN", "ECC", "COU", "MAL"})


def special_codes(shc):
    return [c for c in shc or [] if c not in DG_CODES and c not in ORDINARY]


def deck_rank(d):
    """Front to back on the main deck, then the lower holds: the order the manifest prints positions in."""
    deck = d.get("deck") or {}
    order = list(deck.get("main") or []) + list(deck.get("lower") or [])
    return {pos: i for i, pos in enumerate(order)}


def loaded_positions(d):
    rank = deck_rank(d)
    return sorted(d.get("positions") or [], key=lambda p: (rank.get(p.get("pos"), len(rank)), str(p.get("pos"))))


def notoc(d):
    """The NOTOC rows. Every loaded unit with a special handling code is listed (no row limit), including freight
    carried inside a unit for transfer at the destination; units holding only general freight are not."""
    rank = deck_rank(d)
    where = lambda pos: (rank.get(pos, len(rank)), str(pos))  # noqa: E731
    dg = []
    for g in sorted(d.get("dg") or [], key=lambda g: where(g.get("pos"))):
        erg = dispatch.ERG.get(g.get("un")) or ("", "")
        dg.append({"pos": g.get("pos"), "awb": g.get("awb"), "cls": g.get("cls"), "un": g.get("un"), "name": g.get("name"),
                   "pieces": g.get("pieces"), "net": g.get("net"), "imp": g.get("imp"), "cao": bool(g.get("cao")),
                   "erg": erg[0]})
    other, onward = [], list(d.get("onward") or [])
    for p in loaded_positions(d):
        if special_codes(p.get("shc")):
            other.append({"pos": p["pos"], "awb": p.get("awb"), "shc": [c for c in p.get("shc") or [] if c != "GEN"],
                          "contents": p.get("contents") or ""})
        for it in [x for x in onward if x.get("pos") == p["pos"]]:
            onward.remove(it)
            if special_codes(it.get("shc")):
                other.append(_transfer_row(it))
    other.extend(_transfer_row(it) for it in onward if special_codes(it.get("shc")))
    return {"dg": dg, "other": other}


def _transfer_row(it):
    return {"pos": it.get("pos"), "awb": it.get("ref"), "shc": [c for c in it.get("shc") or [] if c != "GEN"],
            "contents": it.get("desc") or "", "transfer": True}


def align_handlers(d):
    """Freight taken from cargo inventory keeps the waybill made when it first arrived, so its handlers can name another
    flight's stations. On this flight they are this flight's origin and destination handlers."""
    hd = d.get("handlers") or {}
    origin, dest = (hd.get("origin") or "").upper(), (hd.get("destination") or "").upper()
    for s in d.get("shipments") or []:
        doc = s.get("awb_doc")
        if not isinstance(doc, dict):
            continue
        if origin:
            doc["origin_handler"] = origin
        if dest:
            doc["dest_handler"] = dest
    return d


def complete(d):
    """Adds what the printed paperwork and the tablet both read. Call after shipments.enrich(d)."""
    align_handlers(d)
    d["notoc"] = notoc(d)
    dispatcher = ((d.get("paper") or {}).get("dispatcher") or {}).get("name")
    d["staff"] = {"dispatcher": dispatcher, "loading_supervisor": LOADING_SUPERVISOR}
    return d


# ---------------------------------------------------------------- the tablet's JSON
def _plain(text):
    import shipments
    return shipments._plain(text) if text not in (None, "") else None


def _iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def schedule(d):
    """STD and STA as ISO 8601 UTC: the release's date and times, with the arrival on the next day when it rolls over."""
    try:
        day = dt.datetime.strptime(str(d["date"]).title(), "%d %b %Y").replace(tzinfo=dt.timezone.utc)
        std = day.replace(hour=int(d["std"][:2]), minute=int(d["std"][2:4]))
    except (KeyError, TypeError, ValueError):
        return None, None
    try:
        sta = std.replace(hour=int(d["sta"][:2]), minute=int(d["sta"][2:4]))
        while sta < std:
            sta += dt.timedelta(days=1)
    except (KeyError, TypeError, ValueError):
        sta = std + dt.timedelta(minutes=d["block_min"]) if d.get("block_min") else None
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return std.strftime(fmt), sta.strftime(fmt) if sta else None


def _net(text):
    m = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(\S*)", str(text or ""))
    if not m:
        return None, None
    n = float(m.group(1))
    return (int(n) if n.is_integer() else n), (m.group(2).upper() or None)


def _int(value):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def tablet(d, *, callsign, edition, updated_at):
    """The release as the cockpit tablet reads it. d is a completed release (see complete())."""
    ls = (d.get("paper") or {}).get("loadsheet") or {}
    std, sta = schedule(d)
    tail = d.get("tail")
    notes = d.get("notoc") or notoc(d)
    staff = d.get("staff") or {}
    units = [{
        "position": p.get("pos"), "deck": "main" if str(p.get("pos", "")).startswith("M") else "lower",
        "uld": p.get("unit") or p.get("uld"), "awb": p.get("awb"), "pieces": _int(p.get("pieces")),
        "weight": _int(p.get("weight_lbs")), "shc": list(p.get("shc") or []), "contents": _plain(p.get("contents")),
    } for p in loaded_positions(d)]
    shipments_out = [{
        "awb": s.get("awb"), "shipper": _plain((s.get("shipper") or {}).get("name")),
        "consignee": _plain((s.get("consignee") or {}).get("name")), "agent": _plain(s.get("agent")),
        "goods": _plain(s.get("contents")), "pieces": _int(s.get("pieces")), "weight": _int(s.get("weight_lbs")),
        "finalDestination": (s.get("destination") or {}).get("icao") or (d.get("destination") or {}).get("icao"),
        "units": list(s.get("units") or []),
    } for s in d.get("shipments") or []]
    transfers = [{
        "reference": it.get("ref"), "unit": it.get("pos"), "destination": it.get("dest"), "pieces": _int(it.get("pcs")),
        "weight": _int(it.get("lb")), "shc": list(it.get("shc") or []), "contents": _plain(it.get("desc")),
    } for it in d.get("onward") or []]
    dangerous = []
    for g in notes["dg"]:
        qty, unit = _net(g.get("net"))
        dangerous.append({"position": g.get("pos"), "awb": g.get("awb"), "unId": g.get("un"), "class": g.get("cls"),
                          "properShippingName": _plain(g.get("name")), "pieces": _int(g.get("pieces")),
                          "netQuantity": qty, "netUnit": unit, "imp": g.get("imp"),
                          "cargoAircraftOnly": bool(g.get("cao")), "erg": g.get("erg") or None})
    other = []
    for x in notes["other"]:
        row = {"position": x.get("pos"), "awb": x.get("awb"), "shc": list(x.get("shc") or []), "contents": _plain(x.get("contents"))}
        if x.get("transfer"):
            row["transfer"] = True
        other.append(row)
    return {
        "schema": 1,
        "release": d.get("release_no"),
        "edition": edition,
        "updatedAt": _iso(updated_at),
        "flight": {
            "number": d.get("flight"), "callsign": callsign,
            "registration": tail if tail and tail not in ("—", "-") and tail != "Partner aircraft" else None,
            "type": d.get("aircraft"), "origin": (d.get("origin") or {}).get("icao"),
            "destination": (d.get("destination") or {}).get("icao"), "alternate": (d.get("alternate") or {}).get("icao"),
            "std": std, "sta": sta, "ofpNumber": str(d["ofp_id"]) if d.get("ofp_id") else None,
        },
        "weights": {
            "dryOperating": _int(ls.get("dow")), "payload": _int(ls.get("payload")), "zeroFuel": _int(ls.get("zfw")),
            "takeoff": _int(ls.get("tow")), "landing": _int(ls.get("law")), "blockFuel": _int(ls.get("block")),
            "taxiFuel": _int(ls.get("taxi")), "takeoffFuel": _int(ls.get("tof")), "tripFuel": _int(ls.get("trip")),
        },
        "units": units,
        "shipments": shipments_out,
        "transfers": transfers,
        "notoc": {"dangerousGoods": dangerous, "otherSpecialLoad": other},
        "staff": {"dispatcher": staff.get("dispatcher"), "loadingSupervisor": staff.get("loading_supervisor")},
    }
