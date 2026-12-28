"""Version 1 Staff schedule CSV. Import changes drafts as one batch."""

import csv
from io import StringIO
import json

import schedule_calendar as cal


LEGACY_FIELDS = ("schema", "service_key", "name", "namespace", "customer", "basis", "start", "end",
          "weekday_numbers", "sector", "origin", "destination", "legacy_route", "departure",
          "day_offset", "block_minutes", "min_ground", "types", "divisions", "exceptions", "suspensions")
CONTRACT_FIELDS = (*LEGACY_FIELDS, "contract_id")
ADVANCED_FIELDS = (*CONTRACT_FIELDS, "validity", "customer_ref")
BASIC_FIELDS = (*ADVANCED_FIELDS, "scheduling_model", "flight_number", "category", "group", "notes")
ASSIGNMENT_FIELDS = (*BASIC_FIELDS, "aircraft_assignment")
FIELDS = (*ASSIGNMENT_FIELDS, "name_mode")
_TEXT = ("service_key", "name", "customer", "contract_id", "customer_ref", "category", "group", "notes")
_TERMS = ("name", "namespace", "customer", "contract_id", "basis", "start", "end", "validity", "customer_ref",
          "scheduling_model", "category", "group", "notes", "aircraft_assignment", "name_mode")
_SERVICE = (*_TERMS, "weekday_numbers", "exceptions", "suspensions", "flight_number")
MAX_BYTES = 256_000


def _unescape(value):
    if len(value) > 1 and value[0] == "'" and value[1] in "=+-@'":
        return value[1:]
    return value


def _cell(value):
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "'"):
        return "'" + value
    return value


def _json(value, label):
    try:
        return json.loads(value or "[]")
    except (ValueError, RecursionError):
        raise ValueError(f"{label} must be a JSON array.") from None


def _numbers(value):
    out = {}
    if not value:
        return out
    for pair in value.split("|"):
        d, separator, n = pair.partition("=")
        if not separator or d not in cal.WEEKDAYS:
            raise ValueError("Use weekday numbers such as Mon=123|Wed=125.")
        key = str(cal.WEEKDAYS.index(d))
        if key in out:
            raise ValueError(f"{d} appears twice in weekday_numbers.")
        out[key] = n
    return out


def parse(source, validate):
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Choose a UTF-8 CSV up to 256 KB.")
    reader = csv.DictReader(StringIO(source.removeprefix("\ufeff"), newline=""), strict=True)
    groups, errors = {}, []
    try:
        if tuple(reader.fieldnames or ()) not in (LEGACY_FIELDS, CONTRACT_FIELDS, ADVANCED_FIELDS,
                                                 BASIC_FIELDS, ASSIGNMENT_FIELDS, FIELDS):
            raise ValueError("Use the version 1 CSV template and retain its column order.")
        for index, row in enumerate(reader, 2):
            if index > cal.MAX_CSV + 1:
                raise ValueError(f"Import at most {cal.MAX_CSV} CSV rows.")
            if None in row or None in row.values() or row["schema"] != "1":
                errors.append(dict(row=index, field="schema", message="Use version 1 and include every column."))
                continue
            row.update({field: _unescape(row.get(field, "")) for field in _TEXT})
            row.setdefault("validity", "")
            row.setdefault("scheduling_model", "advanced")
            row.setdefault("flight_number", "")
            row.setdefault("aircraft_assignment", "")
            row.setdefault("name_mode", "")
            key = row["service_key"]
            try:
                cal.text(key, 50, "Service key", required=True)
                sector = cal.bounded(row["sector"], 1, cal.MAX_LEGS, "Sector")
                groups.setdefault(key, []).append((index, sector, row))
            except ValueError as exc:
                errors.append(dict(row=index, field="service_key/sector", message=str(exc)))
    except csv.Error as exc:
        raise ValueError(f"CSV syntax near line {reader.line_num}: {exc}") from None
    if not groups and not errors:
        raise ValueError("The CSV contains no schedule rows.")
    result = []
    for key, items in groups.items():
        ordered = sorted(items, key=lambda item: item[1])
        index, _, first = ordered[0]
        if [item[1] for item in ordered] != list(range(1, len(ordered) + 1)):
            errors.append(dict(row=index, field="sector", message=f"{key}: Sectors must be unique and numbered consecutively from 1."))
            continue
        if any(any(row[k] != first[k] for k in _SERVICE) for _, _, row in ordered[1:]):
            errors.append(dict(row=index, field="service_key", message=f"{key}: Repeated service fields must agree across all sectors."))
            continue
        terms = {k: first[k] for k in _TERMS}
        terms["legs"] = []
        for line, _, row in ordered:
            terms["legs"].append(dict(origin=row["origin"], destination=row["destination"], route=row["legacy_route"],
                                      departure=row["departure"], offset=row["day_offset"] or 0, block=row["block_minutes"],
                                      turn=row["min_ground"] or 0, types=list(filter(None, row["types"].split("|"))),
                                      divisions=list(filter(None, row["divisions"].split("|")))))
        for field, read in (("weekday_numbers", _numbers), ("exceptions", lambda s: _json(s, "Exceptions")),
                            ("suspensions", lambda s: _json(s, "Suspensions"))):
            try:
                terms["numbers" if field == "weekday_numbers" else field] = read(first[field])
            except ValueError as exc:
                errors.append(dict(row=index, field=field, message=str(exc)))
        if not {"numbers", "exceptions", "suspensions"} <= terms.keys():
            continue
        try:
            if terms["scheduling_model"] == "basic":
                if terms["numbers"]:
                    raise ValueError("Basic rows use flight_number and leave weekday_numbers blank.")
                terms["numbers"] = {"basic": first["flight_number"]} if first["flight_number"] else {}
            elif terms["scheduling_model"] != "advanced" or first["flight_number"]:
                raise ValueError("Use an explicit scheduling_model and weekday_numbers for Advanced rows.")
            result.append(dict(key=key, row=index, terms=validate(
                terms, incomplete="validity" in reader.fieldnames and bool(first["validity"]))))
        except ValueError as exc:
            message = str(exc)
            field = next((f for word, f in (("airport", "origin/destination"), ("type", "types/divisions"),
                         ("route", "legacy_route"), ("Departure", "departure"), ("offset", "day_offset"),
                         ("Block", "block_minutes"), ("Ground", "min_ground"), ("date", "start/end"),
                         ("Contract ID", "contract_id"))
                          if word.lower() in message.lower()), "schedule")
            import re
            sector_error = re.search(r"sector ([0-9]+)", message, re.I)
            if sector_error and int(sector_error[1]) <= len(ordered):
                index = ordered[int(sector_error[1]) - 1][0]
            errors.append(dict(row=index, field=field, message=message))
    return result, sorted(errors, key=lambda item: (item["row"], item["field"]))


def write(schedules):
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    for key, terms in schedules:
        numbers = ("|".join(f"{cal.WEEKDAYS[int(k)]}={value}" for k, value in sorted(terms["numbers"].items()))
                   if cal.model(terms) == "advanced" else "")
        shared = dict(schema=1, service_key=_cell(key), weekday_numbers=numbers,
                      **{k: _cell(terms.get(k, "")) for k in _TERMS if k not in ("validity", "scheduling_model")},
                      scheduling_model=cal.model(terms), flight_number=terms["numbers"].get("basic", ""),
                      validity=cal.validity(terms),
                      exceptions=json.dumps(terms["exceptions"], ensure_ascii=False),
                      suspensions=json.dumps(terms["suspensions"], ensure_ascii=False))
        for index, leg in enumerate(terms["legs"], 1):
            writer.writerow(dict(shared, sector=index, origin=leg["origin"], destination=leg["destination"],
                                 legacy_route=leg["route"], departure=leg["departure"], day_offset=leg["offset"],
                                 block_minutes=leg["block"], min_ground=leg["turn"], types="|".join(leg["types"]),
                                 divisions="|".join(leg["divisions"])))
    return output.getvalue()


def write_timetable(rows):
    fields = ("id", "service", "service_day", "leg", "rev", "namespace", "number", "origin", "destination",
              "departure_utc", "arrival_utc", "dep_local", "arr_local", "state", "customer", "contract_id", "customer_ref")
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    from datetime import datetime
    for row in rows:
        item = dict(row, departure_utc=datetime.fromtimestamp(row["dep"], cal.UTC).isoformat(),
                    arrival_utc=datetime.fromtimestamp(row["arr"], cal.UTC).isoformat())
        writer.writerow({key: _cell(item.get(key)) for key in fields})
    return output.getvalue()
