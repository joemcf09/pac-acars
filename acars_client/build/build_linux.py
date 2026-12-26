#!/usr/bin/env python3
"""Build the native Linux x86-64 ACARS archive from a committed revision."""
import argparse
import io
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile
import tempfile

BUILD = Path(__file__).resolve().parent
ROOT = BUILD.parents[1]
sys.path.insert(0, str(ROOT))
from acars_artifacts import VERSION, digest, linux_manifest, manifest

FILES = (
    "acars_core.py", "tracker.py", "sim_sources.py", "weather.py", "online.py",
    "analysis.py", "stations.py", "data/airports.json",
    "acars_client/client.py", "acars_client/linux_desktop.py", "acars_client/winctl.py",
    "acars_client/edition.py", "acars_client/ui.html", "acars_client/CHANGELOG.txt",
    "acars_client/assets", "acars_client/xplane",
)
INSTALL_FILES = ("install.sh", "launch.sh", "requirements.txt", "README.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("Build on Linux x86-64.")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    paths = [*FILES, *(f"acars_client/build/linux/{name}" for name in INSTALL_FILES),
             "acars_client/build/build_linux.py", "acars_artifacts.py"]
    if subprocess.check_output(["git", "status", "--porcelain", "--", *paths], cwd=ROOT):
        parser.error("Commit the application and build inputs before packaging.")
    version = re.search(fr'^VERSION = "({VERSION})"', (ROOT / "acars_client/client.py").read_text(), re.M)[1]
    prefix = f"PAC-ACARS-{version}-linux-x86_64"
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output) as folder:
        archive = Path(folder) / f"{prefix}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            payload = json.dumps(manifest(version, revision, "linux", "x86_64")).encode()
            entry = tarfile.TarInfo(f"{prefix}/release.json")
            entry.size = len(payload)
            tar.addfile(entry, io.BytesIO(payload))
            # Use the committed file list to exclude local configuration and build leftovers.
            tracked = subprocess.check_output(["git", "ls-files", "-z", "--", *FILES], cwd=ROOT)
            for name in tracked.decode().split("\0"):
                if name:
                    tar.add(ROOT / name, f"{prefix}/{name}", recursive=False)
            for name in INSTALL_FILES:
                tar.add(BUILD / "linux" / name, f"{prefix}/{name}", recursive=False)
        linux_manifest(archive, archive.name, verify=True)
        checksum = Path(folder) / f"{archive.name}.sha256"
        checksum.write_text(f"{digest(archive)}  {archive.name}\n", encoding="ascii")
        archive.replace(args.output / archive.name)
        checksum.replace(args.output / checksum.name)
    print(args.output / archive.name)


if __name__ == "__main__":
    main()
