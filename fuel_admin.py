"""Staff-only fuel policy and market status. No provider calls in a request thread."""

import statistics
import threading
from contextlib import closing

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import fuel_market
from aircraft_fuel import ACCOUNTING_SETTING
import fuel_pricing as fuel


def distribution(prices):
    """One full-catalogue pass for an explicit staff preview only."""
    by_region = {}
    values = []
    fallbacks = 0
    for icao in prices.airports:
        snapshot = prices.at(icao)
        values.append(snapshot["price"])
        fallbacks += int(bool(snapshot["fallback"]))
        by_region.setdefault(snapshot["region"], []).append((snapshot["price"], icao))
    if not values:
        raise ValueError("No airports available for preview.")
    return {
        "count": len(values),
        "minimum": min(values),
        "maximum": max(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "stddev": statistics.pstdev(values),
        "fallbacks": fallbacks,
        "period_start": prices.period,
        "regions": [
            {"name": name, "count": len(rows), "low": min(rows), "high": max(rows)}
            for name, rows in sorted(by_region.items())
        ],
    }


def register(app, db, settings, save, airports):
    bp = Blueprint("fuel", __name__, url_prefix="/api/staff/fuel")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-fuel-v1")

    def scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    @bp.before_request
    def authorize():
        pilot = auth.current()
        if not pilot or session.get("pid") != pilot["id"]:
            return jsonify(error="Sign in as staff."), 403
        if not pilot["staff"]:
            with closing(db()) as con:
                if not auth.may_staff_path(con, pilot, request.path, request.method):
                    return jsonify(error="Sign in as staff."), 403
        if request.method == "POST":
            token = request.headers.get("X-Fuel-CSRF", "")
            try:
                if (
                    request.is_json
                    and request.headers.get("Sec-Fetch-Site") != "cross-site"
                    and len(token) <= 400
                    and token.isascii()
                    and signer().loads(token, max_age=3600) == scope()
                ):
                    return
            except BadData:
                pass
            return jsonify(error="Reload Fuel economy and try again."), 403

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.post("/preview", defaults={"preview": True})
    @bp.route("", methods=["GET", "POST"], defaults={"preview": False})
    def panel(preview):
        with closing(db()) as con, con:
            if request.method == "POST" and not preview:
                # Serialize the entire settings read/modify/write with staff policy saves
                # and Shop confirmations. A preview never needs the writer lock.
                con.execute("BEGIN IMMEDIATE")
            return respond(preview, settings(), fuel_market.read(con))

    def respond(preview, rules, market):
        saved = fuel.policy_from(rules) if rules.get("fuel_economy") else fuel.defaults()
        options = saved.get("variability", fuel.variability_defaults())
        if request.method == "POST":
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or set(body) - {"confirmed_seed", ACCOUNTING_SETTING} != {"policy", "manual"}:
                return jsonify(error="Supply the fuel policy and manual price."), 400
            try:
                proposed = body["policy"]
                if isinstance(proposed, dict) and "variability" not in proposed:
                    proposed = dict(proposed, variability=options)
                manual = fuel.number(body["manual"], "a manual price", 0.5, 10)
                policy = fuel.validate(proposed, airports, market, manual=manual)
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            if ACCOUNTING_SETTING in body and type(body[ACCOUNTING_SETTING]) is not bool:
                return jsonify(error="Choose whether to enable inventory settlement."), 400
            rules.update(fuel_economy=policy, fuel_price_gal=manual)
            if preview:
                return jsonify(distribution(fuel.Pricing(rules, airports, market)))
            if policy["variability"]["seed"] != options["seed"] and body.get("confirmed_seed") != options["seed"]:
                return jsonify(error="Confirm the seed change against the current pricing policy."), 409
            legacy = dict(policy)
            variability = legacy.pop("variability")
            if ACCOUNTING_SETTING in body:
                rules[ACCOUNTING_SETTING] = body[ACCOUNTING_SETTING]
            save(dict(rules, fuel_economy=legacy, fuel_variability=variability))
        else:
            policy = dict(saved, variability=options)
        prices = fuel.Pricing(rules, airports, market)
        if "icao" in request.args:
            code = request.args["icao"].strip().upper()
            if code not in airports:
                return jsonify(error="Enter a known PAC airport."), 400
            return jsonify(prices.at(code))
        regional = dict(
            policy, mode=fuel.MANUAL_REGIONAL if policy["mode"] == fuel.MANUAL_REGIONAL else fuel.REGIONAL
        )
        return jsonify(
            policy=policy,
            modes={
                mode: {"market": fuel.uses_market_benchmark(mode), "regional": fuel.uses_regional_pricing(mode)}
                for mode in fuel.MODES
            },
            manual=prices.manual,
            fuel_inventory_accounting_enabled=rules.get(ACCOUNTING_SETTING) is True,
            market=market,
            configured=fuel_market.configured(),
            csrf=signer().dumps(scope()),
            airports={code: prices.at(code) for code in policy["airports"]},
            regions=[fuel.resolve("", area, regional, market, prices.manual) for area in fuel.REGIONS],
        )

    @bp.post("/refresh")
    def refresh():
        if request.get_json(silent=True) != {}:
            return jsonify(error="Unexpected refresh parameters."), 400
        if not fuel_market.enabled(settings):
            return jsonify(error="Save an indexed mode before refreshing."), 400
        attempt = fuel_market.claim(db, settings, manual=True)
        if not attempt:
            return jsonify(error="Allow at least one minute between refresh attempts."), 429
        threading.Thread(target=fuel_market.refresh, args=(db, settings, attempt), daemon=True).start()
        return jsonify(status="refreshing"), 202

    app.register_blueprint(bp)
