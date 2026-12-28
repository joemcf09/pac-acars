"""Stage, activate and inspect immutable navigation reference versions."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from flask import jsonify, request

import auth
from nav_import import build, manifest
from nav_reference import distance, open_reference

MAX_UPLOAD = 32 * 1024 * 1024
MAX_PACKAGE = 120 * 1024 * 1024
VERSION = re.compile(r"[a-f0-9]{32}")
FILES = re.compile(r"(?:earth_)?(?:fix|awy|nav)\.dat(?:\.gz)?|fir_boundaries\.geojson|(?:FIX_BASE|NAV_BASE|AWY_BASE|AWY_SEG_ALT|waypoints|navaids|airway_segments|airports|runways|communications|sector_altitudes|procedures)\.csv|"
                   r"(?:apts|ints|navs|awys|sids|stars|apps|aptcomms|msa)\.txt|"
                   r"(?:cycle_info|change-log)(?:\(\d+\))?\.txt|cycle(?:\(\d+\))?\.json")


def package(stream, root):
    """Copy recognized members only. All output paths are application-selected."""
    if stream.seek(0, os.SEEK_END) > MAX_UPLOAD:
        raise ValueError("Navigation package exceeds 32 MiB.")
    stream.seek(0)
    written = set()
    total = 0
    with ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) > 100:
            raise ValueError("Package has more than 100 entries.")
        for item in entries:
            path = PurePosixPath(item.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in item.filename or ":" in item.filename
                    or (item.external_attr >> 16) & 0o170000 == 0o120000 or item.flag_bits & 1):
                raise ValueError("Unsafe navigation archive member.")
            if item.is_dir() or not FILES.fullmatch(path.name):
                continue
            if path.name in written:
                raise ValueError(f"Duplicate navigation package member {path.name}.")
            written.add(path.name)
            with archive.open(item) as src, (root / path.name).open("xb") as output:
                while chunk := src.read(65536):
                    total += len(chunk)
                    if total > MAX_PACKAGE:
                        raise ValueError("Navigation package exceeds the unpacked size limit.")
                    output.write(chunk)
    if not written:
        raise ValueError("No supported files were found in the ZIP package.")


class Store:
    def __init__(self, root):
        self.root = Path(root)

    @contextmanager
    def control(self, create=False):
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / "catalogue.db"
        if not create and not path.is_file():
            yield None
            return
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            if create:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS state(slot INTEGER PRIMARY KEY CHECK(slot=1),
                        active TEXT,previous TEXT,staged TEXT,revision INTEGER NOT NULL);
                    INSERT OR IGNORE INTO state VALUES(1,NULL,NULL,NULL,0);
                    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,action TEXT NOT NULL,
                        actor TEXT NOT NULL,version TEXT NOT NULL,at TEXT NOT NULL);
                """)
            yield db

    def path(self, version):
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError("Invalid dataset version.")
        return self.root / (version + ".db")

    def status(self):
        with self.control() as db:
            if db is None:
                return dict(active=None,previous=None,staged=None,revision=0,audit=[])
            result = dict(db.execute("SELECT * FROM state").fetchone())
            result["audit"] = [dict(row) for row in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 30")]
            old = db.execute("""SELECT version,max(id) AS latest FROM audit WHERE action IN ('import','activate','rollback')
                AND version NOT IN (SELECT version FROM audit WHERE action='delete')
                GROUP BY version ORDER BY latest DESC LIMIT 24""").fetchall()
        pinned = {result[key] for key in ("active","previous","staged")}
        result["inactive"] = [row["version"] for row in old if row["version"] not in pinned and self.path(row["version"]).is_file()]
        today = datetime.now(timezone.utc).date().isoformat()
        for slot in ("active","previous","staged"):
            key = result[slot]
            if key:
                path = self.path(key)
                with open_reference(path) as reference:
                    info = reference.metadata()
                    source_dates = [source.get("valid_through") for source in info["sources"] if source.get("valid_through")]
                    starts = [source.get("effective_date") for source in info["sources"] if source.get("effective_date")]
                    health = ("Expired" if any(d<today for d in source_dates) else "Not yet effective" if any(d>today for d in starts)
                              else "Current" if source_dates else "Validity unreported")
                    result[slot] = dict(info,id=key,size_bytes=path.stat().st_size,health=health)
                    activated = next((row for row in result["audit"] if row["version"]==key
                                      and row["action"] in ("activate","rollback")),None)
                    if activated:
                        result[slot]["activated_by"] = activated["actor"]
                        result[slot]["activated_at"] = activated["at"]
        if result["staged"] and result["active"]:
            counts = result["staged"]["report"]
            active = result["active"]["report"]
            result["count_changes"] = {key:value-active.get(key,0) for key,value in counts.items() if type(value) is int}
        return result

    @contextmanager
    def active(self):
        with self.control() as db:
            row = db.execute("SELECT active FROM state").fetchone() if db else None
        if not row or not row["active"]:
            raise ValueError("No PAC navigation reference is active. Use manual coordinates or ask a Staff administrator.")
        key = row["active"]
        with open_reference(self.path(key)) as reference:
            yield key,reference

    @contextmanager
    def guard_active(self, version):
        """Hold a consistent active version until a reviewed routing commits."""
        with self.control() as db:
            if db is None:
                raise ValueError("Navigation data changed. Resolve this route again.")
            db.execute("BEGIN")
            if db.execute("SELECT active FROM state").fetchone()[0] != version:
                raise ValueError("Navigation data changed. Resolve this route again.")
            yield

    def stage(self, inputs, actor, revision):
        # Building occurs outside the catalogue transaction. Compare-and-swap
        # prevents an older import from replacing a more recent staging decision.
        version = uuid4().hex
        with self.control(create=True) as db:
            if db.execute("SELECT revision FROM state").fetchone()[0] != revision:
                raise ValueError("Navigation data changed. Refresh before importing.")
        with TemporaryDirectory(prefix="import-", dir=self.root) as tmp:
            output = Path(tmp) / "build.db"
            metadata = build(output, inputs)
            os.chmod(output, 0o440)
            with output.open("rb") as stream:
                os.fsync(stream.fileno())
            with self.control() as db:
                db.execute("BEGIN IMMEDIATE")
                self.check_revision(db, revision)
                os.replace(output,self.path(version))
                if os.name == "posix":
                    root_fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(root_fd)
                    finally:
                        os.close(root_fd)
                db.execute("UPDATE state SET staged=?,revision=revision+1", (version,))
                self.audit(db, "import",actor,version)
        return metadata

    @staticmethod
    def check_revision(db, revision):
        state = db.execute("SELECT * FROM state").fetchone()
        if type(revision) is not int or state["revision"] != revision:
            raise ValueError("Navigation data changed. Refresh and confirm the current dataset.")
        return state

    @staticmethod
    def audit(db, action, actor, version):
        db.execute("INSERT INTO audit(action,actor,version,at) VALUES(?,?,?,?)",
                   (action,actor,version,datetime.now(timezone.utc).isoformat()))

    def delete_inactive(self, actor, revision, version):
        path = self.path(version)
        moved = self.root / ("deleted-" + path.name)
        with self.control() as db:
            if db is None:
                raise ValueError("No navigation releases are installed.")
            db.execute("BEGIN IMMEDIATE")
            state = self.check_revision(db,revision)
            if version in (state["active"],state["previous"],state["staged"]) or not path.is_file():
                raise ValueError("Only inactive, unpinned releases can be removed.")
            os.replace(path,moved)
            try:
                db.execute("UPDATE state SET revision=revision+1")
                self.audit(db,"delete",actor,version)
                db.commit()
            except BaseException:
                os.replace(moved,path)
                raise
        os.chmod(moved,0o600)
        moved.unlink()

    def change(self, action, actor, revision, version):
        if action not in {"activate", "rollback"}:
            raise ValueError("Choose activate or rollback.")
        with self.control() as db:
            if db is None:
                raise ValueError("Import a navigation reference first.")
            db.execute("BEGIN IMMEDIATE")
            state = self.check_revision(db,revision)
            slot = "staged" if action == "activate" else "previous"
            if not version or state[slot] != version:
                raise ValueError("Choose the currently staged or previous validated dataset.")
            with open_reference(self.path(version)) as reference:
                if not reference.metadata().get("validated"):
                    raise ValueError("The navigation reference has not been validated.")
            db.execute("UPDATE state SET active=?,previous=active,staged=?,revision=revision+1",
                       (version,None if action=="activate" else state["staged"]))
            self.audit(db,action,actor,version)


def register(app, context, access, store):
    @app.route("/api/staff/otto/navigation", methods=["GET","POST"])
    def staff_otto_navigation():
        with closing(context["db"]()) as db:
            actor, _ = access(db)
            if not actor:
                return jsonify(error="An authorized Staff browser session is required."),403
            admin = auth.scheduling_administrator(db, auth.session_pilot(db))
        try:
            if request.method == "POST":
                if not admin:
                    return jsonify(error="CEO or Site Administrator authority is required."),403
                if request.mimetype == "multipart/form-data":
                    if request.content_length is None or request.content_length > MAX_UPLOAD + 128*1024:
                        return jsonify(error="Navigation uploads are limited to 32 MiB total."),413
                    data = json.loads(request.form.get("sources", "[]"))
                    if not isinstance(data, list) or not 1 <= len(data) <= 8:
                        raise ValueError("Supply one to eight dataset declarations.")
                    revision = int(request.form.get("revision","-1"))
                    store.root.mkdir(parents=True, exist_ok=True)
                    with TemporaryDirectory(prefix="upload-", dir=store.root) as tmp:
                        inputs = []
                        for index, source in enumerate(data):
                            manifest(source)
                            upload = request.files.get(str(index))
                            if not upload:
                                raise ValueError("Select a ZIP package for each declared source.")
                            directory = Path(tmp) / str(index)
                            directory.mkdir()
                            package(upload.stream,directory)
                            inputs.append((directory,source))
                        store.stage(inputs,actor,revision)
                else:
                    body = request.get_json(silent=True)
                    if not isinstance(body,dict) or body.get("confirmed") is not True:
                        raise ValueError("Confirm the navigation data change.")
                    if body.get("action") == "delete":
                        store.delete_inactive(actor,body.get("revision"),body.get("id"))
                    else:
                        store.change(body.get("action"),actor,body.get("revision"),body.get("id"))
            lookup = request.args.get("lookup")
            if lookup == "autocomplete":
                with store.active() as (version, reference):
                    return jsonify(version=version,points=reference.autocomplete(request.args.get("q","")))
            if lookup in ("airport-search","airport","procedure","airway"):
                with store.active() as (version, reference):
                    prefix = request.args.get("q","").strip().upper()
                    ident = request.args.get("airport","").strip().upper()
                    offset = int(request.args.get("offset",0))
                    if lookup=="airport-search":
                        rows = reference.airport_search(prefix,offset)
                        return jsonify(version=version,results=rows[:25],more=len(rows)>25)
                    if lookup=="airway":
                        return jsonify(version=version,results=reference.airway_autocomplete(prefix))
                    if lookup=="procedure":
                        kind = request.args.get("kind")
                        if kind not in ("SID","STAR","APP"):
                            raise ValueError("Choose an airport procedure type.")
                        rows = reference.procedures(ident,kind,prefix,offset=offset)
                        return jsonify(version=version,results=rows[:50],more=len(rows)>50)
                    result = reference.airport_reference(ident,offset)
                    if request.args.get("variant"):
                        key = int(request.args["variant"])
                        variant = reference.procedures(ident,offset=offset)
                        if key not in {row["id"] for row in variant}:
                            raise ValueError("Procedure is not in this airport's current reference page.")
                        result["legs"] = reference.procedure_legs(key)
                    pac = context["AIRPORTS"].get(ident)
                    if pac:
                        result["pac"] = {field:pac[field] for field in ("icao","name","lat","lon")}
                        result["pac_runways"] = context["runway_ends"](ident,0)[:50]
                        for airport in result["airports"]:
                            airport["pac_offset_nm"] = round(distance((airport["lat"],airport["lon"]),(pac["lat"],pac["lon"])),2)
                    return jsonify(version=version,airport=result)
            if lookup == "viewport":
                bounds = [float(request.args[key]) for key in ("south","west","north","east")]
                zoom = int(request.args.get("zoom","0"))
                kind = request.args.get("kind")
                if kind not in {"fix","navaid","high","low","fir"}:
                    raise ValueError("Unknown navigation map layer.")
                south,west,north,east = bounds
                width = (east-west) % 360
                with store.active() as (version, reference):
                    rows = []
                    if 5 <= zoom <= 22 and north-south <= 55 and 0 < width <= 80:
                        if kind in {"high","low"}:
                            rows = reference.viewport_airways(*bounds,2 if kind=="high" else 1)
                        elif kind == "fir":
                            rows = reference.viewport_fir(*bounds)
                        elif zoom >= (8 if kind=="fix" else 7):
                            rows = reference.region_points(*bounds, kind)
                    return jsonify(version=version,features=rows,sources=reference.metadata()["sources"])
            result = store.status()
            if not admin:
                for key in ("staged","audit","inactive","count_changes"):
                    result.pop(key,None)
            return jsonify(dict(result,can_manage=admin))
        except (TypeError, ValueError, KeyError, BadZipFile, gzip.BadGzipFile, EOFError, NotImplementedError) as error:
            return jsonify(error=str(error)),400
        except (OSError,sqlite3.Error):
            app.logger.exception("Navigation reference unavailable")
            return jsonify(error="Navigation reference unavailable. Check the server storage and retry."),503
