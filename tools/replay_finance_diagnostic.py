"""Replay Finance tabs privately from an ADM-02 Finance Diagnostics archive."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import datetime
from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qsl
from zipfile import ZipFile

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnostic_backups import TITLE, readonly
from finance_api import parse_args, report_data
from finance_periods import requested
from staff_capabilities import FINANCE_REPORTS


def replay(archive, workspace, names, query):
    with ZipFile(archive) as package, TemporaryDirectory(prefix="pac-finance-replay-", dir=workspace) as folder:
        manifest = json.loads(package.read("diagnostic-manifest.json"))
        if manifest["notice"] != TITLE or manifest["profile"] != "finance":
            raise ValueError("Select a Finance Diagnostics export")
        settings_content = package.read("settings.json")
        if sha256(settings_content).hexdigest() != manifest["members_sha256"]["settings.json"]:
            raise ValueError("Diagnostic settings checksum mismatch")
        db = Path(folder) / "diagnostic.sqlite"
        with package.open("diagnostic.sqlite") as source, db.open("xb") as destination:
            shutil.copyfileobj(source, destination)
        with db.open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != manifest["members_sha256"]["diagnostic.sqlite"]:
                raise ValueError("Diagnostic database checksum mismatch")
        settings = json.loads(settings_content)
        now = datetime.fromisoformat(manifest["captured_at"])
        period, prior = requested(dict(parse_qsl(query)), now)
        sandbox = Flask(__name__)
        with closing(readonly(db)) as con:
            if con.execute("SELECT profile,notice FROM diagnostic_snapshot").fetchone()[:] != ("finance", TITLE):
                raise ValueError("Unexpected diagnostic database marker")
            objects = {row[0] for row in con.execute("SELECT name FROM sqlite_schema WHERE type IN ('table','view')")}
            result = {}
            for name in names:
                with sandbox.test_request_context(query_string=query):
                    filters = parse_args(name)
                    result[name] = report_data(con, objects, name, period, prior, settings, now.timestamp(),
                                               filters, grants=FINANCE_REPORTS)
        return {"as_of": now.isoformat(), "period": period.metadata(), "reports": result}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--workspace", type=Path, required=True, help="Private directory for the extracted database")
    parser.add_argument("--report", action="append", choices=sorted(FINANCE_REPORTS))
    parser.add_argument("--query", default="compare=none", help="Finance query string")
    args = parser.parse_args()
    print(json.dumps(replay(args.archive, args.workspace, args.report or sorted(FINANCE_REPORTS), args.query), indent=2))


if __name__ == "__main__":
    main()
