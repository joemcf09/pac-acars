"""Versioned geographic references, independent of the navigation waypoint store."""

from functools import lru_cache
import gzip
import json
from pathlib import Path

import airspace_geometry

FILES = ("natural-earth.json.gz", "vatspy.json.gz")


@lru_cache(maxsize=8)
def _read(path, stamp):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        document = json.load(source)
    return validate_dataset(document)


def validate_dataset(document, *, check_geometry=False):
    metadata = document["metadata"]
    for key in ("source", "version", "retrieved", "attribution", "url", "license", "license_url"):
        if not isinstance(metadata.get(key), str) or not metadata[key]:
            raise ValueError(f"Missing reference provenance field: {key}.")
    entries = {}
    for entry in document["entries"]:
        key = entry["id"]
        if key in entries:
            raise ValueError(f"Duplicate boundary identifier: {key}.")
        item = {**metadata, **entry}
        if check_geometry and item.get("geometry"):
            item["geometry"] = airspace_geometry.normalize([item["geometry"]])
        entries[key] = item
    if not entries:
        raise ValueError("The reference dataset is empty.")
    return entries


def library(data_dir, resource_dir, custom):
    entries = {}
    for name in FILES:
        bundled = Path(resource_dir).parent / "airspace_data" / name
        updated = Path(data_dir) / "airspace" / name
        if updated.exists():
            entries.update(_read(updated, updated.stat().st_mtime_ns))
        else:
            entries.update(_read(bundled, bundled.stat().st_mtime_ns))
    entries.update({f"custom:{key}": dict(id=f"custom:{key}", name=name, kind="custom",
                                          geometry=geometry, coverage="PAC custom polygon",
                                          source="PAC", version="legacy-1")
                    for key, (name, geometry) in custom.items()})
    return entries
