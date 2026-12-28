"""Read-only delivery of cached photos used by historical partner crew cards."""
import json
from pathlib import Path

from flask import abort, jsonify, send_file


def register(app, data_dir):
    root = Path(data_dir) / "partner_photos"

    def available():
        try:
            index = json.loads((root / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        result = {}
        for key, entry in index.items():
            if "|" not in key or entry.get("off") or not entry.get("local"):
                continue
            path = (root / entry["local"]).resolve()
            if path.is_relative_to(root.resolve()) and path.is_file():
                result[key] = (entry, path)
        return result

    @app.get("/api/partner-photos")
    def partner_photos_list():
        result = {}
        for key, (entry, _) in available().items():
            operator, aircraft = key.split("|", 1)
            result[key] = {field: entry.get(field) for field in ("artist", "licence", "licence_url", "page", "file")}
            result[key]["url"] = f"/api/partner-photo/{operator}/{aircraft}?v={int(entry.get('fetched') or 0)}"
        return jsonify(result)

    @app.get("/api/partner-photo/<key>/<ac>")
    def partner_photo_file(key, ac):
        match = available().get(f"{key}|{ac}")
        if not match:
            abort(404)
        return send_file(match[1], max_age=7 * 86400, conditional=True)
