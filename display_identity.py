"""Optional, installation-owned website labels. The unmodified static shell is the PAC default."""
from dataclasses import dataclass
from hashlib import sha256
from html import escape
import json
import logging
from pathlib import Path
import re
import stat


_LIMIT = 32 * 1024
_FIELDS = {"schemaVersion", "presentationApi", "revision", "id", "displayName", "metaTitle"}
_ASSETS = ("pac-logo.png", "pac-wordmark-white.png", "pac-wordmark-red.png", "favicon.png", "pac-share.jpg")


@dataclass(frozen=True)
class Identity:
    revision: int
    name: str
    title: str


def _unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate property")
    return values


def _label(text, limit):
    if not isinstance(text, str) or not 1 <= len(text) <= limit or text != text.strip():
        raise ValueError("invalid label")
    if (not text.isprintable()
            or any(c in text for c in "<>") or "pac-test-banner" in text
            or re.search(r"://|^(?:javascript|data):|^//", text, re.I)):
        raise ValueError("expected plain display text")
    return text


def parse(raw: bytes) -> Identity:
    """Validate the complete Phase 1 subset. Never forward the input object to the browser."""
    if len(raw) > _LIMIT:
        raise ValueError("oversized manifest")
    values = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(values, dict) or values.keys() != _FIELDS:
        raise ValueError("unexpected manifest fields")
    for field in ("schemaVersion", "presentationApi", "revision"):
        if type(values[field]) is not int:
            raise ValueError("expected integer")
    if values["schemaVersion"] != 1 or values["presentationApi"] != 1 or not 1 <= values["revision"] <= 2147483647:
        raise ValueError("unsupported version")
    key = values["id"]
    if not isinstance(key, str) or not re.fullmatch("[a-z][a-z0-9-]{0,31}", key) or key in ("pac", "pac-default"):
        raise ValueError("invalid identity id")
    return Identity(values["revision"], _label(values["displayName"], 64), _label(values["metaTitle"], 110))


def resolve(data: Path, static: Path):
    """Read once at startup. None keeps both PAC entry points on their normal static path."""
    path = data / "display_identity.json"
    try:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LIMIT:
            raise ValueError("invalid manifest file")
        with path.open("rb") as stream:
            identity = parse(stream.read(_LIMIT + 1))
        for name in _ASSETS:
            asset = (static / name).lstat()
            if not stat.S_ISREG(asset.st_mode) or not asset.st_size:
                raise ValueError("unavailable bundled image")
        return identity
    except (ValueError, OSError, RecursionError):
        logging.getLogger(__name__).warning("Display identity unavailable. Using the bundled PAC page.")
        return None


def _render(source: str, identity: Identity) -> bytes:
    """Replace only reviewed, unambiguous fragments. Preserve all surrounding source bytes."""
    title = "<title>Pagani Air Cargo · Virtual Cargo Airline for MSFS &amp; X-Plane</title>"
    site = '<meta property="og:site_name" content="Pagani Air Cargo">'
    brand = ('<a class="brand" href="#home" aria-label="Pagani Air Cargo home" '
             'style="color:inherit;text-decoration:none"><img src="/static/pac-wordmark-white.png" '
             'alt="Pagani Air Cargo"><span>Flight Operations</span></a>')
    for pattern, slot in ((r"<title\b", title), (r"<meta\b[^>]*og:site_name", site),
                          (r"""<a\b[^>]*class\s*=\s*["']brand["']""", brand)):
        if len(re.findall(pattern, source, re.I)) != 1 or source.count(slot) != 1:
            raise ValueError("ambiguous shell slot")

    if len(re.findall(r"<script\b[^>]*application/ld\+json", source, re.I)) != 1:
        raise ValueError("ambiguous structured data")
    match = re.search(r'<script type="application/ld\+json">([^<]+)</script>', source)
    if not match:
        raise ValueError("unexpected structured data")
    org = json.loads(match[1], object_pairs_hook=_unique)
    if not isinstance(org, dict) or org.get("@type") != "Organization" or org.get("name") != "Pagani Air Cargo":
        raise ValueError("unexpected organization")
    org["name"] = identity.name
    encoded = json.dumps(org, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    encoded = encoded.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    page = source[:match.start(1)] + encoded + source[match.end(1):]
    name = escape(identity.name)
    page = page.replace(title, f"<title>{escape(identity.title)}</title>", 1)
    page = page.replace(site, f'<meta property="og:site_name" content="{name}">', 1)
    return page.replace(brand, brand.replace("Pagani Air Cargo", name), 1).encode("utf-8")


@dataclass(frozen=True)
class Page:
    body: bytes
    etag: str


def load_page(data: Path, static: Path):
    """One immutable snapshot per worker. Never read a viewer's preferences or session."""
    identity = resolve(data, static)
    if identity is None:
        return None
    try:
        source = (static / "index.html").read_bytes()
        body = _render(source.decode("utf-8"), identity)
        key = sha256(source + str(identity.revision).encode() + body).hexdigest()
        return Page(body, key)
    except (ValueError, OSError, RecursionError):
        logging.getLogger(__name__).warning("Incompatible display identity shell. Using the bundled PAC page.")
        return None
