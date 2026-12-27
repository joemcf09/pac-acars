"""Resolve pinned PAC-INT-03 conflicts for the isolated cargo replay."""
from pathlib import Path
import re
import subprocess
import sys

revision = sys.argv[1]

def resolve(name, *resolutions):
    path = Path(name)
    raw = path.read_text()
    steps = iter(resolutions)
    def apply(conflict):
        left, right = conflict.groups()
        choice = next(steps)
        return choice(left, right) if callable(choice) else {"left": left, "right": right, "both": left+right}[choice]
    updated = re.sub(r"^<<<<<<<[^\n]*\n(.*?)^=======\n(.*?)^>>>>>>>[^\n]*\n", apply, raw, flags=re.M | re.S)
    if raw == updated or next(steps, None) is not None:
        raise RuntimeError(f"Unexpected conflicts in {name}")
    path.write_text(updated)
    subprocess.run(["git", "add", "--", name], check=True)

if revision == "237":
    def stock(left, right):
        settlement = left.replace('            cargo_network._rewrite_awbs(data, {s["awb"]: awb})\n', '')
        manifest = right[:right.index("        a =")]
        return manifest+settlement

    resolve("cargo_orders.py", stock, lambda left, right: right+left)
    resolve("dispatch.py", lambda left,right:right+left)
elif revision == "241":
    def valuation(left, right):
        return right.replace(
            '    unresolved = sum(disposition(item).get("reason") in (None, "external_unresolved", "unresolved") for item in shipments)\n    deferred = sum(disposition(item).get("reason") in deferred_reasons for item in shipments)\n',
            '    entitlement = cargo_revenue.unresolved_summary(shipments, estimate)\n    unresolved, deferred = entitlement["unresolved_awbs"], entitlement["deferred_awbs"]\n')

    resolve("otto.py", "right",
            lambda _,right:right.replace('shipments=quote["shipments"],','shipments=quote["shipments"], unresolved_lbs=quote["unresolved_lbs"],'),
            valuation, lambda _,right:right.replace('shipments=shipments, unresolved_awbs=unresolved, deferred_awbs=deferred)',
                                                     'shipments=shipments, **entitlement)'), "both")
    resolve("otto_priorities.py",
            lambda _,right:right.replace('incomplete = finance["incomplete"]','incomplete = finance["incomplete"] or any(not isinstance(result[key], (int, float)) or not math.isfinite(result[key])\n        for key in ("revenue", "cost", "profit"))'),
            lambda _,right:right.replace('deferred_awbs=result["deferred_awbs"],','deferred_awbs=result["deferred_awbs"], unresolved_lbs=result["unresolved_lbs"],'),
            lambda _,right:right.replace('return value is None, legacy, -(value or 0), item["planned_out"], item["registration"]',
                'congested = outcome == "positive" and (item["destination_pressure"] or item["stranded"])\n        return congested, value is None, legacy, -(value or 0), item["planned_out"], item["registration"]')
               .replace('"unresolved_awbs", "deferred_awbs"', '"unresolved_awbs", "unresolved_lbs", "deferred_awbs"'))
    resolve("shop.py", lambda left,right: left[:left.index("        estimate =")]+right[right.index("        estimate ="):])
    resolve("tests/test_staff_role_management.py", "both")
    resolve("tools/cargo_calibrate.py", lambda left,_:left.replace("rng, *, rotations=ROTATIONS, ", "rng, rotations=ROTATIONS, *, "))
    resolve("tools/deploy.py", lambda left,_:left.replace('"fleet.json",','"fleet.json", "fleet_economics.json",'))
    def fleet_view(left, right):
        types = left[:left.index("    return jsonify")]
        return right.replace('    fleet = C["programme_fleet"]()\n',types).replace(
            '{"airframes": frames, "ownership_contracts":','{"airframes": frames, "types": types, "ownership_contracts":')
    resolve("va.py", fleet_view, lambda left,right: right.split('            if old["status"]',1)[0]+left)
    def reference(left, right):
        return left.replace("fleet.json missions.json", "fleet.json fleet_economics.json missions.json")
    resolve("deploy/migrate_to_releases.sh", reference, reference)
    resolve("tests/deploy/common.sh", reference)
    # The hosted replay uses the data and settlement APIs. Chromium covers the
    # combined workspace separately, with resolved Fleet controls.
    resolve("static/app/07-cards.js", "right", "left")
    resolve("static/app/09-staff.js", "left")
    resolve("static/app/09m-otto-positioning.js", "right", "right")
    resolve("static/app/09m-otto-summary.js", "right")
    resolve("static/app/09m-otto.js", "right", "right", "right", "right")
    resolve("static/app/09n-otto-priorities.js", "right", "right")
else:
    raise RuntimeError(f"No prescribed resolution for PR {revision}")
