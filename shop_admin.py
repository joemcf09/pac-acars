"""Full-administrator catalogue editing, using immutable shop revisions."""
from contextlib import closing
import json
import re
import time

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import shop_catalogue as store
import shop_art

CHOICES = {
    "mark": ("star", "moon", "cross", "jet", "hub", "crown", "palm", "mountain", "box", "waves", "sun"),
    "art": ("plane", "mug", "tag", "uld", "pennant", "plaque"),
    "style": ("red_stripe", "carbon", "silver", "gold"),
    "icon": ("🎟️", "🎫", "🛬", "🗝️", "📔", "💼", "📱", "🎧", "⌚", "🏍️", "🏎️"),
}
DEFAULTS = {
    "patch": dict(colour="#182536", accent="#ffd275", mark="star"),
    "collectible": dict(art="plane"),
    "frame": dict(style="red_stripe"),
    "gear": dict(bonus=1, days=90, icon="📔"),
    "perk": dict(effect="jumpseat_pass", max=1, icon="🎫"),
    "timed": dict(effect="fleet", days=7, icon="🗝️"),
}


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS shop_admin_audit(
        id INTEGER PRIMARY KEY, actor TEXT NOT NULL, subject TEXT NOT NULL, occurred REAL NOT NULL,
        item TEXT NOT NULL, action TEXT NOT NULL, before_revision INTEGER, revision INTEGER NOT NULL,
        source_item TEXT, source_revision INTEGER)""")
    con.execute("CREATE INDEX IF NOT EXISTS shop_audit_item ON shop_admin_audit(item,id)")
    for action in ("UPDATE", "DELETE"):
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS shop_audit_no_{action} BEFORE {action} ON shop_admin_audit
            BEGIN SELECT RAISE(ABORT,'Immutable shop audit'); END""")


def product(row):
    item, kind, revision, state, position, terms = row
    values = json.loads(terms)
    if kind == "perk":
        values.setdefault("effect", item)
    if kind == "timed":
        values.setdefault("effect", "fleet")
    if kind == "frame":
        values.setdefault("style", item)
    return dict(id=item, kind=kind, revision=revision, state=state, position=position, terms=values)


def definitions(con):
    return [product(row) for row in con.execute("""SELECT p.id,p.kind,r.revision,r.state,r.position,r.terms
        FROM shop_product p JOIN shop_revision r ON r.item=p.id
        WHERE r.revision=(SELECT max(revision) FROM shop_revision WHERE item=p.id) ORDER BY r.position,p.id""")]


def validate(definition, terms, position):
    kind, item = definition["kind"], definition["id"]
    previous = definition["terms"]
    fields = {"name", "blurb", "start", "end", "artwork"}
    if kind == "frame":
        fields.update(("badge_overlay", "portrait_overlay"))
    fields |= ({"base", "per_nm"} if item == "reposition" else {"price"})
    fields.update(DEFAULTS.get(kind, {}))
    if not isinstance(terms, dict) or terms.keys() - fields:
        raise ValueError("Unexpected product fields.")
    if type(position) is not int or not 0 <= position <= 100000:
        raise ValueError("Display order must be a whole number from 0 to 100000.")
    result = {key: value for key, value in terms.items() if value is not None}
    for field, limit in (("name", 80), ("blurb", 500)):
        value = result.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"Enter a {field} of 1 to {limit} characters.")
        result[field] = value.strip()
    bounds = {"price": (0, 40000) if item == "naming" else (1, 1000000),
              "base": (0, 100), "per_nm": (0, .2), "bonus": (1, 5),
              "days": (1, 30 if kind == "timed" else 365),
              "max": (1, store.PASS_LIMITS.get(result.get("effect") if isinstance(result.get("effect"), str) else "", 0))}
    for field in fields & bounds.keys():
        low, high = bounds[field]
        value = result.get(field)
        if type(value) not in ((int, float) if field == "per_nm" else (int,)) or not low <= value <= high:
            raise ValueError(f"{field} must be between {low} and {high}.")
    for field in fields & CHOICES.keys():
        if result.get(field) not in CHOICES[field]:
            raise ValueError(f"Select a supported {field}.")
    for field in fields & {"colour", "accent"}:
        value = result.get(field)
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"Enter a six-digit hex {field} colour.")
    if kind in ("perk", "timed"):
        effect = result.get("effect")
        choices = tuple(store.PASS_LIMITS) if kind == "perk" else ("fleet",)
        if effect not in choices or (definition["revision"] and effect != previous["effect"]):
            raise ValueError("Select the original supported effect. Create a new product to change effects.")
    for field in ("start", "end"):
        if field in result and (type(result[field]) is not int or not 0 <= result[field] <= 253402300799):
            raise ValueError("Enter a valid UTC sale date.")
    if result.get("start", -1) >= result.get("end", 253402300800):
        raise ValueError("Sale end must follow sale start.")
    if "until" in previous:
        result["until"] = previous["until"]
    if kind == "service":
        result["icon"] = previous["icon"]
    return result


def deletion_reason(con, item):
    if con.execute("""SELECT 1 FROM shop_purchase WHERE item=? UNION ALL
                      SELECT 1 FROM shop_owned WHERE item=? UNION ALL
                      SELECT 1 FROM shop_unresolved WHERE item=? LIMIT 1""", (item, item, item)).fetchone():
        return "Referenced by ownership or purchase history."
    if con.execute("""SELECT 1 FROM pilots p, json_each(
            CASE WHEN json_valid(p.prefs) THEN p.prefs ELSE '{}' END) pref
        WHERE (pref.key='frame' AND pref.value=?)
           OR (pref.key IN ('shelf','featured_patches') AND pref.type='array'
               AND EXISTS(SELECT 1 FROM json_each(pref.value) WHERE value=?))
        LIMIT 1""", (item, item)).fetchone():
        return "Referenced by a pilot display preference."
    if con.execute("SELECT 1 FROM shop_revision WHERE item=? AND state!='draft'", (item,)).fetchone():
        return "Previously published products can be retired."
    return ""


def change(con, body, actor, artwork_root):
    if not isinstance(body, dict):
        raise ValueError("Expected a product command.")
    action, item = body.get("action"), body.get("id")
    if not isinstance(item, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", item):
        raise ValueError("Use 1–64 lowercase ID characters, starting with a letter.")
    rows = {row["id"]: row for row in definitions(con)}
    before = rows.get(item)
    source = None
    if action in ("create", "duplicate"):
        if before or deletion_reason(con, item):
            raise store.Conflict("This ID is reserved.")
        kind = body.get("kind")
        if action == "duplicate":
            source_id = body.get("source")
            source = rows.get(source_id) if isinstance(source_id, str) else None
            if (not source or source["state"] == "deleted"
                    or source["revision"] != body.get("expected")):
                raise store.Conflict("The source changed. Reload before duplicating.")
            kind = source["kind"]
        if kind not in tuple(DEFAULTS):
            raise ValueError("Select a merchandise category. Aircraft service IDs are fixed.")
        definition = dict(id=item, kind=kind, terms={}, revision=0)
        terms = body.get("terms") if source is None else {
            k: v for k, v in source["terms"].items() if k not in ("until", "start", "end")}
        position = body.get("position") if source is None else source["position"]
        state = "draft"
    else:
        if not before or before["state"] == "deleted" or before["revision"] != body.get("expected"):
            raise store.Conflict("The product changed. Reload before saving.")
        definition = before
        terms, position = before["terms"], before["position"]
        states = dict(save="draft", publish="active", disable="disabled", retire="retired", delete="deleted")
        if action not in tuple(states):
            raise ValueError("Unknown catalogue action.")
        state = states[action]
        if action == "delete":
            reason = deletion_reason(con, item)
            if reason:
                raise ValueError(reason)
        if action in ("disable", "retire"):
            row = con.execute("""SELECT p.id,p.kind,r.revision,r.state,r.position,r.terms
                FROM shop_product p JOIN shop_revision r ON r.item=p.id
                WHERE p.id=? AND r.state!='draft' ORDER BY r.revision DESC LIMIT 1""", (item,)).fetchone()
            if not row:
                raise ValueError("Publish the product before changing its sale status.")
            published = product(row)
            terms, position = published["terms"], published["position"]
        if action in ("save", "publish"):
            terms, position = body.get("terms"), body.get("position")
    if action in ("save", "publish", "create", "duplicate"):
        terms = validate(definition, terms, position)
        for slot in shop_art.SLOTS:
            if slot in terms and (source or terms[slot] != definition["terms"].get(slot)):
                shop_art.validate_reference(con, artwork_root, terms[slot], slot)
    revision = (before["revision"] if before else 0) + 1
    if before is None:
        con.execute("INSERT INTO shop_product VALUES(?,?,?,0)", (item, definition["kind"], 100001))
    con.execute("INSERT INTO shop_revision VALUES(?,?,?,?,?)",
                (item, revision, state, position, json.dumps(terms, allow_nan=False)))
    con.execute("""INSERT INTO shop_admin_audit(actor,subject,occurred,item,action,before_revision,revision,
        source_item,source_revision) VALUES(?,?,?,?,?,?,?,?,?)""",
        (actor, store.subject(con, actor), time.time(), item, action, before and before["revision"], revision,
         source and source["id"], source and source["revision"]))
    return revision


def register(app, db, settings, artwork_root):
    bp = Blueprint("shop_admin", __name__, url_prefix="/api/staff/shop")
    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-shop-admin-v1")

    def scope():
        return [auth.current_id(), session.get("hoppie_csrf_scope")]

    @bp.before_request
    def authorize():
        pilot = auth.current()
        if not pilot or session.get("pid") != pilot["id"]:
            return jsonify(error="Site Administratoristrator sign-in required."), 403
        if not pilot["staff"]:
            with closing(db()) as con:
                if not auth.may_staff_path(con, pilot, request.path, request.method):
                    return jsonify(error="Site Administratoristrator sign-in required."), 403
        if request.method == "POST":
            try:
                token = request.headers.get("X-Shop-CSRF", "")
                if ((request.is_json or request.endpoint == "shop_admin.upload")
                        and request.headers.get("Sec-Fetch-Site") != "cross-site"
                        and len(token) <= 400 and signer().loads(token, max_age=3600) == scope()):
                    return None
            except BadData:
                pass
            return jsonify(error="Reload Shop Management and try again."), 403

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.get("/products")
    def listing():
        with closing(db()) as con:
            con.execute("BEGIN")
            rows = definitions(con)
            now = time.time()
            counts = dict(con.execute("""SELECT item,count(*) FROM shop_owned JOIN pilots ON pilots.id=pilot_id
                WHERE qty>0 AND (COALESCE(expires,0)=0 OR expires>?) GROUP BY item""", (now,)))
            published = {key: value for group in store.resolve(con).values() for key, value in group.items()}
            rules = settings()
            enabled = rules.get("shop_enabled", True)
            for row in rows:
                current = published.get(row["id"])
                row.update(live=({k: v for k, v in current.items() if k not in ("seeded", "seed_order", "revision", "state")}
                                 if current else None), owners=counts.get(row["id"], 0), published_state=current and current["state"],
                           available=bool(current and enabled and store.available(current, now)
                                          and (row["id"] != "reposition" or rules.get("auto_ferry_enabled", True))))
        return jsonify(products=rows, csrf=signer().dumps(scope()), choices=CHOICES,
                       defaults=DEFAULTS, effects=store.PASS_LIMITS, enabled=enabled)

    @bp.post("/products")
    def edit():
        try:
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                revision = change(con, request.get_json(), auth.current_id(), artwork_root)
            return jsonify(revision=revision)
        except store.Conflict as exc:
            return jsonify(error=str(exc)), 409
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @bp.post("/artwork")
    def upload():
        if request.content_length is None:
            return jsonify(error="The upload must include a content length."), 411
        if request.content_length > shop_art.MAX_BYTES + 64 * 1024:
            return jsonify(error="Images must be 10 MB or smaller."), 413
        image = request.files.get("image")
        if not image:
            return jsonify(error="Choose an image to upload."), 400
        try:
            size, variants = shop_art.normalize(image.stream, request.form.get("slot", "artwork"))
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                asset = shop_art.save(con, artwork_root, size, variants)
            return jsonify(id=asset, width=size[0], height=size[1])
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @bp.get("/artwork/<asset>/<variant>")
    def preview_art(asset, variant):
        with closing(db()) as con:
            return shop_art.deliver(con, artwork_root, asset, variant, private=True)

    @bp.post("/artwork/cleanup")
    def cleanup_art():
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            count = shop_art.collect(con, artwork_root, time.time())
        return jsonify(removed=count)

    @bp.get("/history")
    def history():
        with closing(db()) as con:
            rows = con.execute("""SELECT a.id,a.actor,a.occurred,a.item,a.action,a.before_revision,a.revision,
                a.source_item,a.source_revision,old.terms AS before_terms,r.terms AS terms,
                old.state AS before_state,r.state,r.position,old.position AS before_position
                FROM shop_admin_audit a JOIN shop_revision r ON r.item=a.item AND r.revision=a.revision
                LEFT JOIN shop_revision old ON old.item=a.item AND old.revision=a.before_revision
                WHERE a.item=? ORDER BY a.id DESC LIMIT 50""", (request.args.get("id", ""),))
            return jsonify(history=[dict(row) for row in rows])

    app.register_blueprint(bp)
