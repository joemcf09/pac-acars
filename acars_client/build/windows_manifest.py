"""Write the Staff upload manifest beside each Windows build."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from acars_artifacts import digest, identity, manifest, sidecar


def main():
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        changes = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT)
    except (OSError, subprocess.CalledProcessError):
        print("Windows builds made outside Git have no source manifest.")
        return
    if changes:
        print("Commit source changes before generating the Windows release manifest.")
        return
    for name in sys.argv[1:]:
        artifact = Path(name)
        if artifact.is_file():
            version, system, _ = identity(artifact.name)
            info = manifest(version, revision, system, "x86_64")
            info["sha256"] = digest(artifact)
            sidecar(artifact).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
