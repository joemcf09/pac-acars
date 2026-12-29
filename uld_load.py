"""Offline ULD reference and shared warehouse-to-aircraft buildup."""
from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache
import json
import math
from pathlib import Path

import cargo_manifest

REFERENCE = json.loads(Path(__file__).with_name("data").joinpath("uld_configurations.json").read_text())
VERSION = REFERENCE["catalogue_version"]
# The replay can hold calibration and consolidation independent. Dispatch has one policy.
MODES = ("baseline", "calibrated", "intra", "consolidated", "combined")
mode = ContextVar("warehouse_packing", default="combined")
destination_preference = ContextVar("warehouse_destination_preference", default=True)
KG_TO_LB = 2.20462262185
LOOSE_CODES = frozenset(("GEN", "ECC", "MAL", "COU"))
SEALED_PACKAGING = frozenset(("prebuilt", "sealed"))
LOCKED_PACKAGING = SEALED_PACKAGING | {"equipment", "dedicated"}
COMPARTMENT_LABELS = {
    "main_deck": "Main deck", "lower_hold": "Lower hold", "forward_hold": "Forward lower hold",
    "centre_hold": "Centre lower hold", "aft_hold": "Aft lower hold",
    "forward_bulk": "Forward bulk hold", "aft_bulk": "Aft bulk hold",
}
HANDLING_NOTES = (
    ("cold_chain", frozenset(("PIL", "COL", "CRT", "PER", "PEF", "PES")),
     "Confirm the shipment’s temperature instructions before departure and at handover."),
    ("heavy_cargo", frozenset(("HEA", "BIG", "AOG")),
     "Confirm the floor load, restraint and door clearance for heavy or outsized pieces."),
    ("live_animals", frozenset(("AVI", "HEG")),
     "Confirm animal handling, ventilation and access requirements."),
    ("secured_cargo", frozenset(("VAL", "HUM", "LHO")),
     "Keep the shipment under its dedicated custody and handling instructions."),
)


@lru_cache(maxsize=None)
def profile(code, configuration=None):
    """Expand one layout. Alternate equipment layouts are available for offline study."""
    import dispatch
    import wb

    aircraft = REFERENCE["aircraft"].get(code)
    if aircraft is None:
        return {}
    if configuration is not None:
        alternate = aircraft["offline_layouts"][configuration]
        aircraft = dict(aircraft, **alternate)
    simulator = wb.position_limits_lbs(code) or {}
    deck = dispatch.deck_layout(code, 0)
    positions = dispatch.main_positions(code, {"main": sum(g["count"] for g in aircraft["main"])})
    lower = aircraft["lower"]
    lower_count = sum(g["count"] for g in lower)
    lower_positions = deck["lower"] if all(g["equipment"] == "BULK" for g in lower) else [
        f"L{i + 1}" for i in range(lower_count)
    ]
    compartments = ["main_deck"] * len(positions) + [
        name for name, count in aircraft["lower_compartments"].items() for _ in range(count)
    ]
    groups = [group for name in ("main", "lower") for group in aircraft[name] for _ in range(group["count"])]
    result = {}
    for pos, group, compartment in zip(positions + lower_positions, groups, compartments, strict=True):
        gross = dispatch.sim_cap(code, pos, min(group["gross_limit_lbs"], simulator.get(pos, math.inf)))
        equipment = (group["equipment"], *group["compatible"])
        result[pos] = dict(group, gross_limit_lbs=gross, equipment=equipment, compartment=compartment)
    return result


def group_limits(layout, equipment):
    specification = REFERENCE["equipment"][equipment]
    gross_limit = specification["max_gross_kg"]
    gross = min(layout["gross_limit_lbs"], math.floor(gross_limit * KG_TO_LB)) if gross_limit else layout["gross_limit_lbs"]
    tare = round((specification["tare_kg"] or 0) * KG_TO_LB)
    cube = layout["usable_m3"]
    # A narrower pallet in a wide hold is still limited by its own footprint.
    base = specification["base_in"]
    reference_base = REFERENCE["equipment"][layout["equipment"][0]]["base_in"]
    if base and reference_base:
        cube *= min(1, math.prod(base) / math.prod(reference_base))
    if specification["usable_m3"]:
        cube = min(specification["usable_m3"], cube)
    return gross, tare, round(cube, 3)


def shares(cube, weights):
    """Allocate cube in decimal millilitres with an exact final remainder."""
    remaining = Decimal(str(cube))
    if not remaining:
        return [Decimal(0)] * len(weights)
    scale = max(6, -remaining.as_tuple().exponent)
    total_weight = sum(weights, Decimal(0))
    contributions = []
    for weight in weights[:-1]:
        part = remaining * weight / total_weight
        part = part.quantize(Decimal(1).scaleb(-scale), rounding="ROUND_DOWN")
        contributions.append(part)
        remaining -= part
        total_weight -= weight
    return [*contributions, remaining]


def shared_key(item, source, across_awbs):
    data = item["data"]
    package = source.get("packaging_state") or data.get("packaging_state")
    shc = source.get("shc") or data.get("shc") or ["GEN"]
    partner = data.get("interline") or data.get("acmi") or item.get("onward_partner")
    if (not set(shc) <= LOOSE_CODES or source.get("dg_entry") or source.get("dg") or source.get("indivisible")
            or package in LOCKED_PACKAGING or partner or item.get("claimed_by_me")
            or not item.get("booking_key", "").startswith("ORDER:") or not data.get("unified_persistent_cargo")):
        return None
    # All candidates have already passed the same commercial unload-point eligibility
    # check. Ground, air and external handoff must have separate custody at breakdown.
    return (bool(item.get("truck")), None if across_awbs else item["awb"])


def open_space_allows(item, packing):
    """Rule out an impossible AWB when there are no unoccupied positions.

    This uses the same empty space and sharing groups as the packing trial. It
    ignores contention between source units so it can only reject loads the
    full deterministic trial would also reject.
    """
    groups = packing.get("open_uld_space")
    if groups is None:
        return True
    data = item["data"]
    cube = (data.get("awb_doc") or {}).get("vol_m3")
    if not cube or not groups:
        return False
    sources = data["unit_details"]
    weights = [cargo_manifest.weight(source["weight_lbs"]) for source in sources]
    return all(
        not source.get("verified_piece_dimensions_cm")
        and any(weight <= net and (volume is None or unit_cube <= volume)
                for net, volume in groups.get(shared_key(item, source, packing["across_awbs"]), ()))
        for source, weight, unit_cube in zip(sources, weights, shares(cube, weights), strict=True)
    )


def loaded_weight(position):
    return position.get("loaded_weight_lbs", position["weight_lbs"])


def balance_positions(positions):
    return [dict(p, weight_lbs=loaded_weight(p)) for p in positions]


def awb_units(positions, awb):
    for position in positions:
        if "allocations" not in position:
            if position.get("awb") == awb:
                yield position
            continue
        for line in position["allocations"]:
            if line["awb"] == awb:
                yield dict(pos=position["pos"], unit=position["unit"], uld=position["uld"], **line)


def position_allows(d, position, target):
    """Use the frozen limits when load control proposes a different assignment."""
    if "allocations" not in position:
        return True
    if d.get("retained_buildup"):
        return target == position["pos"]
    layout = (d.get("uld_position_limits") or {}).get(target)
    equipment = position["uld"]
    options = layout.get("equipment", {}) if layout else {}
    limits = options.get(equipment)
    if not limits:
        return False
    original = d["uld_position_limits"].get(position["pos"], {})
    same_envelope = not position.get("protected_equipment") or original == layout
    return (same_envelope and loaded_weight(position) <= limits["gross_lbs"]
            and position["volume_m3"] <= limits["cube_m3"]
            and (position.get("max_piece_height_in") or 0) <= (layout.get("height_in") or 0)
            and (not position.get("dimensioned") or original == layout))


def snapshot(code):
    return {
        pos: dict(equipment={equipment: dict(zip(("gross_lbs", "tare_lbs", "cube_m3"), group_limits(layout, equipment)))
                             for equipment in layout["equipment"]},
                  height_in=layout["height_in"], contour=layout["contour"], compartment=layout["compartment"])
        for pos, layout in profile(code).items()
    }


def compartment_limits(code, positions):
    """Combine approved modeled position ceilings and any independent simulator hold limit."""
    import dispatch
    import wb

    limits = {}
    for pos, layout in positions.items():
        hold = layout["compartment"]
        context = limits.setdefault(hold, {"positions": 0, "gross_lbs": 0, "volume_m3": 0})
        primary = next(iter(layout["equipment"].values()))
        context["positions"] += 1
        context["gross_lbs"] += max(item["gross_lbs"] for item in layout["equipment"].values())
        context["volume_m3"] += primary["cube_m3"]
    for hold, entry in limits.items():
        entry["volume_m3"] = round(entry["volume_m3"], 3)
        independent = wb.compartment_limits_lbs(code).get(hold)
        if hold == "main_deck" and dispatch.main_deck_budget(code):
            independent = min(independent or math.inf, dispatch.main_deck_budget(code))
        entry["independent_weight_limit_lbs"] = independent
        if independent is not None:
            entry["gross_lbs"] = min(independent, entry["gross_lbs"])
    return limits


def loading_brief(dispatch, room_lbs=None):
    """Report physical load and existing special-handling evidence by compartment."""
    capacity = dispatch.get("uld_compartment_limits")
    if not capacity:
        return None
    layout = dispatch["uld_position_limits"]
    payload_ceiling = dispatch["weights"].get("max_payload_lbs") or math.inf
    if room_lbs is not None:
        payload_ceiling = min(room_lbs, payload_ceiling)
    compartments = {name: dict(rule, label=COMPARTMENT_LABELS[name], occupied=0, weight=0,
                               gross_lbs=min(payload_ceiling, rule["gross_lbs"]),
                               cargo_volume=0, tare=0) for name, rule in capacity.items()}
    positions = dispatch["positions"]
    by_position = {p["pos"]: p for p in positions}
    for p in positions:
        hold = compartments[layout[p["pos"]]["compartment"]]
        hold["occupied"] += 1
        hold["weight"] += loaded_weight(p)
        hold["cargo_volume"] += p["volume_m3"]
        hold["tare"] += p["tare_lbs"]
    remarks = []

    def remark(code, message, affected, level="review"):
        if affected:
            remarks.append(dict(code=code, level=level, message=message, positions=sorted(set(affected))))

    notoc = dispatch.get("dg", ())
    dg_positions = {entry["pos"] for entry in notoc}
    remark("notoc", "Review the existing NOTOC before departure.", dg_positions)
    for code, handling, message in HANDLING_NOTES:
        remark(code, message, [p["pos"] for p in positions if set(p.get("shc", ())) & handling])
    dg_sections = {layout[pos]["compartment"] for pos in dg_positions}
    remark("dg_bulk", "Confirm that the applicable NOTOC permits the assigned bulk compartment.",
           [pos for pos in dg_positions if layout[pos]["compartment"].endswith("_bulk")])
    remark("avi_dg", "Review applicable live-animal and dangerous-goods separation for this compartment.",
           [pos for pos, p in by_position.items() if "AVI" in p.get("shc", ())
            and layout[pos]["compartment"] in dg_sections])
    for hold, entry in compartments.items():
        if entry["gross_lbs"] and entry["weight"] >= .95 * entry["gross_lbs"]:
            remark("weight_margin", f"{entry['label']} is near its modeled loaded-weight limit.",
                   [pos for pos in by_position if layout[pos]["compartment"] == hold], "info")
        entry["cargo_volume"] = round(entry["cargo_volume"], 3)
    return dict(compartments=list(compartments.values()), remarks=remarks)


def build_up(dispatch, booking, items, unit_id, packing_state):
    """Keep the ordinary first fit when destination grouping would worsen the load."""
    from dispatch import PackingError

    def attempt(prefer_destinations):
        trial = Buildup(dict(dispatch, positions=[], dg=list(dispatch["dg"])), booking, unit_id, prefer_destinations)
        try:
            units = {item["awb"]: trial.add(item) for item in items}
        except PackingError as error:
            return trial, None, error
        return trial, units, None

    preferred, units, error = attempt(destination_preference.get())
    alternate = None
    if preferred.reordered_at is not None and (error is not None
            or len(preferred.d["positions"]) > preferred.reordered_at
            or (packing_state is not None and not preferred.free)):
        first_fit, original_units, original_error = attempt(False)
        if original_error is None:
            if (error is not None or len(preferred.d["positions"]) > len(first_fit.d["positions"])
                    or sum(p["tare_lbs"] for p in preferred.d["positions"]) > sum(p["tare_lbs"] for p in first_fit.d["positions"])):
                preferred, units, error = first_fit, original_units, None
            else:
                alternate = first_fit
        elif error is not None:
            error = original_error
    if error is not None:
        raise error
    dispatch.update(preferred.d)
    if packing_state is not None:
        room = preferred.room()
        if alternate and room["open_uld_space"] is not None:
            other = alternate.room()["open_uld_space"]
            if other is not None:
                # A later trial can still use the first-fit layout if it fits better.
                for key, spaces in other.items():
                    room["open_uld_space"].setdefault(key, []).extend(spaces)
        packing_state.update(room)
    return units


class Buildup:
    """Fill the existing dispatch positions using a deterministic, bounded first fit."""

    def __init__(self, dispatch, booking, unit_id, prefer_destinations):
        from dispatch import main_deck_budget, position_profiles

        self.d = dispatch
        self.unit_id = unit_id
        self.seed = booking.get("manifest_seed")
        selected_mode = mode.get()
        self.combine = selected_mode in ("intra", "consolidated", "combined")
        self.across = selected_mode in ("consolidated", "combined")
        self.calibrated = selected_mode in ("calibrated", "combined")
        self.prefer_destinations = prefer_destinations and self.across
        self.reordered_at = None
        self.destinations = {}
        self.groups = {}
        self.by_awb = {}
        self.main = set(dispatch["deck"]["main"])
        self.main_left = main_deck_budget(dispatch["aircraft"])
        self.holds = {}
        if self.calibrated:
            self.limits = snapshot(dispatch["aircraft"])
            dispatch["uld_catalogue_version"] = VERSION
            dispatch["uld_position_limits"] = self.limits
            compartments = compartment_limits(dispatch["aircraft"], self.limits)
            dispatch["uld_compartment_limits"] = compartments
            self.holds = {name: data["gross_lbs"] for name, data in compartments.items()}
        else:
            self.limits = {pos: dict(equipment={uld: dict(gross_lbs=weight, tare_lbs=0, cube_m3=None)})
                           for pos, uld, weight in position_profiles(dispatch)}
        self.free = dict(self.limits)
        self.ids = {p["unit"] for p in dispatch["positions"] if p.get("unit") and p["unit"] != "BULK"}
        for p in dispatch["positions"]:
            self.free.pop(p["pos"], None)
            if self.main_left is not None and p["pos"] in self.main:
                self.main_left -= loaded_weight(p)

    def _hold_room(self, pos):
        return self.holds.get(self.limits[pos].get("compartment"), math.inf)

    def _consume(self, pos, weight):
        hold = self.limits[pos].get("compartment")
        if hold is not None:
            self.holds[hold] -= weight
        if self.main_left is not None and pos in self.main:
            self.main_left -= weight

    def _fits(self, pos, limits, weight, cube, tare):
        return (weight + tare <= min(limits["gross_lbs"], self._hold_room(pos))
                and (limits["cube_m3"] is None or cube <= Decimal(str(limits["cube_m3"])))
                and (self.main_left is None or pos not in self.main or weight + tare <= self.main_left))

    def _open_space(self, position):
        pos = position["pos"]
        weight = min(position["gross_limit_lbs"] - cargo_manifest.weight(position["loaded_weight_lbs"]),
                     self._hold_room(pos))
        if self.main_left is not None and pos in self.main:
            weight = min(weight, self.main_left)
        cap = position["volume_limit_m3"]
        cube = None if cap is None else Decimal(str(cap)) - Decimal(str(position["volume_m3"]))
        return weight, cube

    def _existing(self, key, weight, cube, final):
        first = mixed = None
        for position in self.groups.get(key, ()):
            spare_lbs, spare_cube = self._open_space(position)
            if weight > spare_lbs or (spare_cube is not None and cube > spare_cube):
                continue
            if not self.prefer_destinations or not final:
                return position
            if first is None:
                first = position
            destinations = self.destinations[position["pos"]]
            if final in destinations:
                mixed = position
                break
            if mixed is None and len(destinations) > 1:
                mixed = position
        if mixed is not None and first is not mixed and self.reordered_at is None:
            self.reordered_at = len(self.d["positions"])
        return mixed or first

    def _open(self, pos, equipment, limits, key, source, item, verified_dims=None):
        import random

        rng = random.Random(f"{self.seed}|{item['awb']}|{pos}")
        unit = "BULK" if equipment == "BULK" else self.unit_id(equipment, rng)
        preserve = (source.get("packaging_state") or item["data"].get("packaging_state")) in SEALED_PACKAGING
        if preserve:
            unit = source.get("unit")
            if not unit or unit in self.ids:
                raise ValueError(f"AWB {item['awb']} has missing or duplicate prebuilt ULD identity.")
        while unit != "BULK" and unit in self.ids:
            unit = self.unit_id(equipment, rng)
        self.ids.add(unit)
        p = dict(pos=pos, uld=equipment, unit=unit, awb=item["awb"], contents=source.get("contents") or
                 item["data"].get("contents") or "Warehouse freight", pieces=0, weight_lbs=0, volume_m3=0,
                 loaded_weight_lbs=0, tare_lbs=limits["tare_lbs"], gross_limit_lbs=limits["gross_lbs"],
                 volume_limit_m3=limits["cube_m3"], shc=[], dg=source.get("dg"), allocations=[],
                 protected_equipment=preserve, indivisible=bool(source.get("indivisible")))
        self.d["positions"].append(p)
        del self.free[pos]
        if key is not None:
            self.groups.setdefault(key, []).append(p)
            self.destinations[pos] = set()
        self._consume(pos, p["tare_lbs"])
        if verified_dims:
            p["dimensioned"] = True
            p["max_piece_height_in"] = max(float(dim[2]) / 2.54 for dim in verified_dims)
        return p

    def _place(self, p, item, source, weight, cube, pieces):
        awb = item["awb"]
        codes = set(source.get("shc") or item["data"].get("shc") or ["GEN"])
        existing = self.by_awb.setdefault(awb, {}).get(p["pos"])
        if existing is None:
            contents = source.get("contents") or item["data"].get("contents") or "Warehouse freight"
            existing = dict(awb=awb, pieces=0, weight_lbs=0, volume_m3=0, contents=contents, shc=[])
            if source.get("indivisible"):
                existing["indivisible"] = True
            if source.get("dg"):
                existing["dg"] = source["dg"]
            self.by_awb[awb][p["pos"]] = existing
            p["allocations"].append(existing)
        for row in (p, existing):
            row["weight_lbs"] = cargo_manifest.pounds(cargo_manifest.weight(row["weight_lbs"]) + weight)
            row["volume_m3"] = cargo_manifest.pounds(Decimal(str(row["volume_m3"])) + cube)
            row["pieces"] += pieces
            row["shc"] = sorted(set(row["shc"]) | codes)
        if len(p["allocations"]) > 1:
            p["contents"] = "Consolidated warehouse freight"
        p["loaded_weight_lbs"] = cargo_manifest.total((p["weight_lbs"], p["tare_lbs"]))
        self._consume(p["pos"], weight)

    def add(self, item):
        from dispatch import PackingError

        data = item["data"]
        sources = data["unit_details"]
        cube = (data.get("awb_doc") or {}).get("vol_m3") or 0
        profile_cube = cube
        if self.calibrated and not profile_cube:
            # Legacy documents without measured cube remain dedicated and use the
            # existing commodity-density estimate for physical space.
            import shipments
            profile_cube = round(data["weight_lbs"] / KG_TO_LB / shipments._goods(data.get("contents"))[3], 6)
        weights = [cargo_manifest.weight(source["weight_lbs"]) for source in sources]
        final = item.get("destination")
        for source, weight, unit_cube in zip(sources, weights, shares(profile_cube, weights), strict=True):
            pieces = source["pieces"]
            key = shared_key(item, source, self.across) if self.combine and cube else None
            dg_entry = source.get("dg_entry")
            package = source.get("packaging_state") or data.get("packaging_state")
            equipment_required = source.get("uld") if package in SEALED_PACKAGING else None
            if package in SEALED_PACKAGING and not equipment_required:
                raise PackingError(f"AWB {item['awb']} has no equipment designation for its sealed ULD.",
                                   item["awb"], "sealed_uld")
            verified_dims = source.get("verified_piece_dimensions_cm")
            if verified_dims:
                key = None
            while pieces:
                # Only geometrically compatible, loosely built cargo can share a slot.
                if p := self._existing(key, weight, unit_cube, final):
                    self._place(p, item, source, weight, unit_cube, pieces)
                    if final:
                        self.destinations[p["pos"]].add(final)
                    break
                choice = None
                partial = None
                for pos, layout in self.free.items():
                    options = layout["equipment"]
                    equipment_choices = [equipment_required] if equipment_required else options
                    for equipment in equipment_choices:
                        if equipment not in options or not dimension_fits(verified_dims, equipment, layout):
                            continue
                        limits = options[equipment]
                        tare = limits["tare_lbs"]
                        if self._fits(pos, limits, weight, unit_cube, tare):
                            choice = (pos, equipment, limits, pieces)
                            break
                        if pieces <= 1 or source.get("indivisible") or package in LOCKED_PACKAGING or verified_dims or dg_entry:
                            continue
                        cap = min(limits["gross_lbs"], self._hold_room(pos)) - tare
                        if self.main_left is not None and pos in self.main:
                            cap = min(cap, self.main_left - tare)
                        piece_limit = min(pieces - 1, int(cap * pieces / weight))
                        if limits["cube_m3"] is not None and unit_cube:
                            piece_limit = min(piece_limit, int(Decimal(str(limits["cube_m3"])) * pieces / unit_cube))
                        # Divide only repackable whole pieces and preserve the exact remainder.
                        if piece_limit > 0 and (partial is None or piece_limit > partial[3]):
                            partial = (pos, equipment, limits, piece_limit)
                    if choice:
                        break
                choice = choice or partial
                if choice is None:
                    reason = "positions" if not self.free else "position_envelope"
                    raise PackingError(f"AWB {item['awb']} does not fit the remaining ULD position envelopes.",
                                       item["awb"], reason)
                pos, equipment, limits, count = choice
                p = self._open(pos, equipment, limits, key, source, item, verified_dims)
                if final and key is not None:
                    self.destinations[pos].add(final)
                chunk = weight if count == pieces else (weight * count / pieces).quantize(Decimal("0.000001"), rounding="ROUND_DOWN")
                cube_part = unit_cube if count == pieces else shares(unit_cube, [Decimal(count), Decimal(pieces - count)])[0]
                self._place(p, item, source, chunk, cube_part, count)
                if dg_entry:
                    self.d["dg"].append(dict(dg_entry, pos=pos, awb=item["awb"]))
                    dg_entry = None
                weight -= chunk
                unit_cube -= cube_part
                pieces -= count
        return list(awb_units(self.d["positions"], item["awb"]))

    def room(self):
        open_uld_space = None
        if not self.free:
            open_uld_space = {key: [self._open_space(p) for p in positions] for key, positions in self.groups.items()}
        return dict(positions=len(self.free), max_unit_lbs=None, physically_available_lbs=None,
                    open_uld_space=open_uld_space, across_awbs=self.across)


def dimension_fits(dims, equipment, layout):
    if not dims:
        return True
    spec = REFERENCE["equipment"].get(equipment)
    if not spec or not spec["base_in"] or not layout.get("height_in"):
        return False
    length, width = sorted(spec["base_in"], reverse=True)
    # Upright verified dimensions may be turned on the floor; do not assume
    # a package can be tipped to clear an aircraft door or a tapered contour.
    return all(len(dim) == 3 and 0 < max(dim[:2]) <= 2.54 * length
               and 0 < min(dim[:2]) <= 2.54 * width and 0 < dim[2] <= 2.54 * layout["height_in"]
               for dim in dims)


def retained_units(dispatch, awb):
    """Capture physical units with the existing atomic flight-arrival evidence."""
    positions = [p for p in dispatch.get("positions", ()) if any(a["awb"] == awb for a in p.get("allocations", ()))]
    if not positions:
        return {}
    return dict(uld_buildup={
        "positions": positions,
        "version": dispatch.get("uld_catalogue_version"),
        "deck": dispatch["deck"],
        "compartments": dispatch.get("uld_compartment_limits"),
        "limits": {p["pos"]: dispatch["uld_position_limits"][p["pos"]] for p in positions
                   if p["pos"] in dispatch.get("uld_position_limits", {})},
        "dg": [entry for entry in dispatch.get("dg", ()) if entry["awb"] == awb],
    })


def restore_buildup(dispatch, items):
    """Continue verified technical-stop cargo in its original positions."""
    from copy import deepcopy

    retained = [item.get("uld_buildup") for item in items]
    if not any(retained):
        return False  # Committed pre-buildup rotations continue under their original dispatcher.
    if not all(retained):
        raise ValueError("The retained through cargo has incomplete ULD custody evidence.")
    first = retained[0]
    positions, limits, dg = {}, {}, []
    for snapshot_data in retained:
        if (snapshot_data["version"] != first["version"] or snapshot_data["deck"] != first["deck"]
                or snapshot_data.get("compartments") != first.get("compartments")):
            raise ValueError("Retained cargo has inconsistent aircraft loading records.")
        for p in snapshot_data["positions"]:
            if p != positions.setdefault(p["pos"], p):
                raise ValueError("Retained cargo has conflicting physical ULD records.")
        limits.update(snapshot_data["limits"])
        dg.extend(snapshot_data["dg"])
    built = list(positions.values())
    awbs = {line["awb"] for p in built for line in p["allocations"]}
    if awbs != {item["awb"] for item in items} or dispatch["positions"]:
        raise ValueError("The retained physical ULDs must continue intact and without new cargo.")
    dispatch.update(positions=deepcopy(built), dg=deepcopy(dg), deck=deepcopy(first["deck"]),
                    uld_position_limits=deepcopy(limits), retained_buildup=True)
    if first["version"]:
        dispatch["uld_catalogue_version"] = first["version"]
    if first.get("compartments"):
        dispatch["uld_compartment_limits"] = deepcopy(first["compartments"])
    return True
