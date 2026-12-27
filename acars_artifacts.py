"""PAC ACARS artifact names, build manifests and integrity metadata."""
from datetime import datetime, timezone
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import PurePosixPath
import re
import tarfile

VERSION = r"\d+\.\d+\.\d+(?:\.\d+)?"
WINDOWS_NAME = re.compile(fr"PAC-ACARS-(?:Setup-)?({VERSION})(-portable)?\.(exe|zip)")
LINUX_NAME = re.compile(fr"PAC-ACARS-({VERSION})-linux-x86_64\.tar\.gz")
REVISION = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MANIFEST_LIMIT = 4096
LINUX_LIMIT = 128 * 1024 * 1024


def identity(name):
    if match := LINUX_NAME.fullmatch(name):
        return match[1], "linux", "linux"
    if match := WINDOWS_NAME.fullmatch(name):
        return match[1], "windows", "portable" if match[2] else "installer"
    return None


def sidecar(path):
    return path.with_name(path.name + ".json")


def manifest(version, revision, platform, arch):
    return {
        "version": version, "revision": revision, "platform": platform, "arch": arch,
        "release_date": datetime.now(timezone.utc).date().isoformat(),
    }


def checked_manifest(raw, version, platform, arch):
    if not isinstance(raw, dict) or any(raw.get(k) != v for k, v in
                                        (("version", version), ("platform", platform), ("arch", arch))):
        raise ValueError("The build manifest does not match the package name or platform.")
    revision = raw.get("revision")
    date = raw.get("release_date")
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError("The build manifest needs a Git source revision.")
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("The build manifest needs a release date in YYYY-MM-DD format.")
    datetime.fromisoformat(date)
    return {"revision": revision, "release_date": date}


def read_manifest(stream):
    raw = stream.read(MANIFEST_LIMIT + 1)
    if len(raw) > MANIFEST_LIMIT:
        raise ValueError("The build manifest is too large.")
    return json.loads(raw)


def digest(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
        return sha.hexdigest()


def linux_manifest(path, name, *, verify=False):
    """Read metadata without unpacking the release on the PAC server."""
    version = LINUX_NAME.fullmatch(name)[1]
    prefix = name.removesuffix(".tar.gz")
    with gzip.open(path, "rb") as compressed, tarfile.open(fileobj=compressed, mode="r|") as archive:
        first = archive.next()
        if not first or first.name != f"{prefix}/release.json" or not first.isfile() or first.size > MANIFEST_LIMIT:
            raise ValueError("The Linux build must start with its release manifest.")
        metadata = checked_manifest(read_manifest(archive.extractfile(first)), version, "linux", "x86_64")
        if verify:
            required = {"install.sh", "launch.sh", "requirements.txt", "acars_client/client.py"}
            seen = set()
            total = 0
            for member in archive:
                file = PurePosixPath(member.name)
                total += member.size
                if (total > LINUX_LIMIT or len(seen) > 1500 or file.parts[:1] != (prefix,)
                        or ".." in file.parts or file in seen or not (member.isfile() or member.isdir())):
                    raise ValueError("The Linux release has an invalid archive layout.")
                seen.add(file)
                if member.isfile():
                    required.discard(str(file.relative_to(prefix)))
            if required:
                raise ValueError("The Linux archive is incomplete.")
            # Finish reading the gzip stream so truncation and CRC errors surface.
            while chunk := compressed.read(64 * 1024):
                total += len(chunk)
                if total > LINUX_LIMIT:
                    raise ValueError("The Linux release is too large.")
        return metadata


def file_fingerprint(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=32)
def _metadata(path, fingerprint, manifest_fingerprint):
    version, platform, kind = identity(path.name)
    _, size, _, _ = fingerprint
    checksum = digest(path)
    build = {}
    if platform == "linux":
        build = linux_manifest(path, path.name)
    elif manifest_fingerprint:
        try:
            with sidecar(path).open("rb") as stream:
                raw = read_manifest(stream)
            if raw.get("sha256") == checksum:
                build = checked_manifest(raw, version, platform, "x86_64")
        except (OSError, ValueError, AttributeError):
            pass
    return {"version": version, "platform": platform, "kind": kind, "arch": "x86_64", "size_bytes": size,
            "size_mb": round(size / 1_048_576, 1), "sha256": checksum, **build}


def metadata(path):
    fingerprint = file_fingerprint(path)
    try:
        manifest_fingerprint = file_fingerprint(sidecar(path))
    except FileNotFoundError:
        manifest_fingerprint = None
    info = _metadata(path, fingerprint, manifest_fingerprint)
    uploaded = fingerprint[2] / 1e9
    return {"file": path.name, "uploaded": uploaded,
            "release_date": datetime.fromtimestamp(uploaded, timezone.utc).date().isoformat(), **info}
