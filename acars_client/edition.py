"""Which airline this copy of the ACARS app flies for.

One app, two editions: PAC ACARS (Pagani Air Cargo, the default) and PRA ACARS (Pagani Remote Aviation). Same engine,
same MSFS and X-Plane tracking; each edition has its own name, logo, colours, website, settings folder and links, and
the PRA edition hides what only PAC's website offers (the dispatch release, SimBrief OFP import, SayIntentions).

The edition comes from edition_build.py, which build_acars.bat writes ("build_acars.bat pra") and only the packaged
exe reads, or from the PAC_ACARS_EDITION environment variable (set PAC_ACARS_EDITION=pra to try the PRA edition from
source). Anything else means PAC, so running from source after a PRA build is still PAC ACARS.
"""
import os
import sys

EDITIONS = {
    "pac": {
        "key": "pac", "app": "PAC ACARS", "airline": "Pagani Air Cargo", "short": "PAC", "site": "https://pac-va.com",
        "user_dir": "PAC ACARS", "port": 5070, "scheme": "pacacars", "app_id": "PaganiAirCargo.PACACARS",
        "agent": "PAC-ACARS", "icon": "pac-acars.ico", "png": "pac-acars.png", "wordmark": "pac-wordmark-white.png",
        "accent": None, "discord_image": "pac", "slogan": "Fly with Pagani Air Cargo",
        "links": {"missions": "/#missions", "logbook": "/#logbook", "report": "/#acars", "dispatch": "/dispatch"},
        "features": {"dispatch": True, "ofp": True, "sayintentions": True, "printer": True},
    },
    "pra": {
        "key": "pra", "app": "PRA ACARS", "airline": "Pagani Remote Aviation", "short": "PRA", "site": "https://pra.pac-va.com",
        "user_dir": "PRA ACARS", "port": 5072, "scheme": "praacars", "app_id": "PaganiRemoteAviation.PRAACARS",
        "agent": "PRA-ACARS", "icon": "pra-acars.ico", "png": "pra-acars.png", "wordmark": "pra-wordmark-white.png",
        "accent": {"--red": "#D51F1F", "--bg": "#0F1A33", "--panel": "#16244A", "--line": "#2A3A63", "--cyan": "#8FB8FF"},
        "discord_image": "pra", "slogan": "Fly with Pagani Remote Aviation",
        "links": {"missions": "/missions", "logbook": "/pireps", "report": "/pireps", "dispatch": "/dispatch"},
        "features": {"dispatch": False, "ofp": False, "sayintentions": False, "printer": False},
    },
}

# Words in the app's own messages and window that name the airline. The PRA edition swaps them; "PAC freight"
# (village freight PRA carries for PAC) and PAC's real web address inside pra.pac-va.com are left alone.
REPLACE = {
    "pra": [("PAC ACARS", "PRA ACARS"), ("PAC website", "PRA website"), ("Pagani Air Cargo", "Pagani Remote Aviation"),
            ("PAC Operations", "PRA Operations"), ("PAC OCC", "PRA OCC"), ("PAC SOP", "PRA SOP"), ("PAC flight", "PRA flight"),
            ("PAC pilot", "PRA pilot"), ("https://pac-va.com", "https://pra.pac-va.com"), ("pac-wordmark-white.png", "pra-wordmark-white.png"),
            ("PaganiAirCargo.PACACARS", "PaganiRemoteAviation.PRAACARS"), ("pacacars:", "praacars:"), ('alt="PAC"', 'alt="PRA"'),
            ("/static/favicon.png", "/static/pra-acars.png")],
}


def _key():
    k = (os.environ.get("PAC_ACARS_EDITION") or "").strip().lower()
    if not k and getattr(sys, "frozen", False):     # only a packaged build reads it: from source it's always PAC
        try:
            import edition_build                      # written by build_acars.bat
            k = str(getattr(edition_build, "KEY", "")).strip().lower()
        except Exception:
            k = ""
    return k if k in EDITIONS else "pac"


E = EDITIONS[_key()]


def brand(text):
    """The app's own wording for this edition (PAC's wording, unchanged, in the PAC edition)."""
    if not isinstance(text, str):
        return text
    for a, b in REPLACE.get(E["key"], ()):
        text = text.replace(a, b)
    return text


def public():
    """What the window needs to know about the edition."""
    return {k: E[k] for k in ("key", "app", "airline", "short", "site", "links", "features", "accent")}
