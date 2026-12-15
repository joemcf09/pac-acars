"""Staff-only fuel policy and market status. No provider calls in a request thread."""

import threading
from contextlib import closing

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import fuel_market
import fuel_pricing as fuel


def register(app, db, settings, save, airports):
    bp = Blueprint("fuel", __name__, url_prefix="/api/staff/fuel")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-staff-fuel-v1")

    def scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    @bp.before_request
    def authorize():
        if not auth.is_staff() or session.get("pid") != auth.current_id():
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

    @bp.route("", methods=["GET", "POST"])
    def panel():
        rules = settings()
        with closing(db()) as con:
            market = fuel_market.read(con)
        if request.method == "POST":
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or set(body) != {"policy", "manual"}:
                return jsonify(error="Supply the fuel policy and manual price."), 400
            try:
                policy = fuel.validate(body["policy"], airports, market)
                manual = fuel.number(body["manual"], "a manual price", 0.5, 10)
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            rules.update(fuel_economy=policy, fuel_price_gal=manual)
            save(rules)
        prices = fuel.Pricing(rules, airports, market)
        if "icao" in request.args:
            code = request.args["icao"].strip().upper()
            if code not in airports:
                return jsonify(error="Enter a known PAC airport."), 400
            return jsonify(prices.at(code))
        policy = rules.get("fuel_economy") or fuel.defaults()
        regional = dict(policy, mode=fuel.REGIONAL)
        return jsonify(
            policy=policy,
            manual=prices.manual,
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
        if (settings().get("fuel_economy") or {}).get("mode", fuel.MANUAL) == fuel.MANUAL:
            return jsonify(error="Save an indexed mode before refreshing."), 400
        attempt = fuel_market.claim(db, settings, manual=True)
        if not attempt:
            return jsonify(error="Allow at least one minute between refresh attempts."), 429
        threading.Thread(target=fuel_market.refresh, args=(db, settings, attempt), daemon=True).start()
        return jsonify(status="refreshing"), 202

    app.register_blueprint(bp)
