"""Staff policy for intermediate stops on automated ferry flights only."""
import hashlib
import json
import re

PREFERRED = """
PANC PHNL CYVR CYQX CYHZ CYYR KCVG KMEM KSDF KONT
BIKF EINN LPAZ ELLX EDDP EHAM EBLG EGSS
OMDW OMDB OTHH OBBI UAAA
RJAA RJBB RKSI VHHH RCTP WSSS VTBS WMKK PGUM NFFN YSSY NZAA
GVAC GOOY HKJK HAAB FAOR
SBRF SBGR SKBO SPJC SCEL
""".split()
LAST_RESORT = "PADK PASY PABI PAEI NZWD NZSP".split()
CLASSES = ("preferred", "standard", "last_resort", "prohibited")
LIMITS = {"corridor_nm": 1000, "max_extra_distance_pct": 50, "max_extra_cost_pct": 50}
FLAGS = ("enabled", "allow_last_resort")


def defaults(airports):
    return {"enabled": True, "allow_last_resort": True, "corridor_nm": 300,
            "max_extra_distance_pct": 10, "max_extra_cost_pct": 15,
            "airports": {code: kind for codes, kind in ((PREFERRED, "preferred"), (LAST_RESORT, "last_resort"))
                         for code in codes if code in airports}}


def validate(data, airports):
    """Accept rows on the wire so duplicate ICAOs survive JSON decoding for validation."""
    if not isinstance(data, dict) or set(data) != {*FLAGS, *LIMITS, "airports"}:
        raise ValueError("Supply the complete technical stop policy.")
    for key in FLAGS:
        if type(data[key]) is not bool:
            raise ValueError("Choose whether to enable the policy and allow last-resort stops.")
    for key, maximum in LIMITS.items():
        value = data[key]
        if type(value) not in (int, float) or not 0 <= value <= maximum:
            raise ValueError(f"Enter {key.replace('_', ' ')} between 0 and {maximum}.")
    rows = data["airports"]
    if not isinstance(rows, list) or len(rows) > len(airports):
        raise ValueError("Supply one entry per configured airport.")
    classes = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"icao", "classification"}:
            raise ValueError("Supply an ICAO and classification for every airport.")
        code = row["icao"]
        if not isinstance(code, str) or not re.fullmatch("[A-Za-z0-9]{4}", code.strip()):
            raise ValueError("Enter a four-character airport ICAO.")
        code = code.strip().upper()
        if code not in airports:
            raise ValueError(f"Unknown airport {code}.")
        if code in classes:
            raise ValueError(f"Duplicate airport {code}.")
        if row["classification"] not in CLASSES:
            raise ValueError(f"Invalid classification for {code}.")
        classes[code] = row["classification"]
    return {**data, "airports": classes}


def ceilings(policy, distance_nm, cost):
    # Add the allowance separately so an exact boundary (e.g. $115 on
    # $100 at 15%) is not rounded below the permitted integer charge.
    return (distance_nm + distance_nm * policy["max_extra_distance_pct"] / 100,
            cost + cost * policy["max_extra_cost_pct"] / 100)


def snapshot(policy, stops, airports):
    """Capture the terms and bind the full candidate policy without copying it into every receipt."""
    active = policy["enabled"]
    classes = policy["airports"] if active else {}
    result = {key: policy[key] for key in (*FLAGS, *LIMITS)}
    result["stops"] = []
    if stops and active:
        result["catalogue_revision"] = hashlib.sha256(json.dumps(classes, sort_keys=True).encode()).hexdigest()
        for code in stops:
            kind = classes.get(code, "standard")
            if kind == "prohibited" or (kind == "last_resort" and not policy["allow_last_resort"]):
                raise ValueError(f"{code} is not permitted as a technical stop.")
            result["stops"].append({"icao": code, "classification": kind, "name": airports[code]["name"]})
    return result
