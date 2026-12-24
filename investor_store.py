"""File-based publication transactions. The manifest is the single visibility switch."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from earnings_reports import FINANCIAL, KEY, PUBLICATION_TIME, validated_projection

DIRECTORY = "investor_relations"
TOKEN = re.compile(r"[a-f0-9]{32}")
MANIFEST_LIMIT = 400_000
RECORD_LIMIT = 40_000
HISTORY_PAGE = 30


class StoreError(Exception):
    """Unavailable or invalid store."""


class Conflict(Exception):
    """The publication or draft changed since review."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def directory_sync(directory):
    if os.name != "nt":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_json(path, data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as handle:
            staged = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
        directory_sync(path.parent)
    finally:
        if staged:
            staged.unlink(missing_ok=True)


def read_json(path, limit, *, missing=None):
    try:
        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
        if len(raw) > limit:
            raise StoreError("Publication store exceeded its supported size.")
        return json.loads(raw)
    except FileNotFoundError:
        return missing
    except (ValueError, RecursionError) as exc:
        raise StoreError("Publication store contains an invalid record.") from exc


class Store:
    def __init__(self, root):
        self.root = Path(root)

    def _record(self, folder, key, pattern=TOKEN):
        if not isinstance(key, str) or not pattern.fullmatch(key):
            raise ValueError("Invalid publication reference.")
        return self.root / folder / (key + ".json")

    @contextmanager
    def lock(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / ".writer.lock").open("a+b") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                acquire = lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                release = lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                acquire = lambda: fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                release = lambda: fcntl.flock(handle, fcntl.LOCK_UN)
            try:
                acquire()
            except OSError as exc:
                raise Conflict("Another publication action is in progress. Refresh and try again.") from exc
            try:
                yield
            finally:
                release()

    def manifest(self):
        empty = {"head": None, "reports": {}}
        state = read_json(self.root / "manifest.json", MANIFEST_LIMIT, missing=empty)
        if (not isinstance(state, dict) or set(state) != {"head", "reports"} or not isinstance(state["reports"], dict)
                or len(state["reports"]) > 500 or (state["head"] is not None
                and (not isinstance(state["head"], str) or not TOKEN.fullmatch(state["head"])))):
            raise StoreError("Invalid publication index.")
        for key, record in state["reports"].items():
            if (not KEY.fullmatch(key) or not isinstance(record, dict) or set(record) != {"revision", "ref", "at", "summary"}
                    or type(record["revision"]) is not int or not 1 <= record["revision"] <= 9999
                    or (record["ref"] is not None and (not isinstance(record["ref"], str) or not TOKEN.fullmatch(record["ref"])))
                    or not isinstance(record["at"], str) or not PUBLICATION_TIME.fullmatch(record["at"])
                    or not isinstance(record["summary"], dict) or not record["summary"].keys() <= set(FINANCIAL)
                    or any(type(value) not in (int, float) or not -1e16 <= value <= 1e16 for value in record["summary"].values())):
                raise StoreError("Invalid public index entry.")
        return state

    def artifact(self, ref, key, revision):
        report = read_json(self._record("artifacts", ref), RECORD_LIMIT)
        try:
            validated_projection(report, published=True)
            if report["key"] != key or report["revision"] != revision:
                raise ValueError("Mismatched publication identity.")
        except ValueError as exc:
            raise StoreError("The approved earnings report is unavailable.") from exc
        return report

    def active(self, state, key):
        entry = state["reports"].get(key)
        if not entry or entry["ref"] is None:
            return None
        return self.artifact(entry["ref"], key, entry["revision"])

    def draft(self, key):
        entry = read_json(self._record("drafts", key, KEY), RECORD_LIMIT)
        if entry is not None:
            try:
                if (not isinstance(entry, dict) or set(entry) != {"token", "based_on", "source", "report"}
                        or not TOKEN.fullmatch(entry["token"]) or type(entry["based_on"]) is not int):
                    raise ValueError
                validated_projection(entry["source"])
                validated_projection(entry["report"])
                if entry["report"]["key"] != key or entry["source"]["key"] != key:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise StoreError("The private earnings draft is invalid.") from exc
        return entry

    def drafts(self):
        directory = self.root / "drafts"
        if not directory.exists():
            return []
        return sorted(p.stem for p in directory.iterdir() if p.suffix == ".json" and KEY.fullmatch(p.stem))

    @staticmethod
    def expect_draft(entry, token):
        if token != (entry["token"] if entry else None):
            raise Conflict("The draft changed. Reopen it before continuing.")

    def save_draft(self, key, source, report, expected, revision):
        self.expect_draft(self.draft(key), expected)
        if self.manifest()["reports"].get(key, {}).get("revision", 0) != revision:
            raise Conflict("Publication changed during draft preparation. Refresh and regenerate.")
        validated_projection(report)
        entry = {"token": uuid4().hex, "based_on": revision, "source": source, "report": report}
        write_json(self._record("drafts", key, KEY), entry)
        return entry

    def discard_draft(self, key, token):
        entry = self.draft(key)
        self.expect_draft(entry, token)
        if not entry:
            raise Conflict("This draft no longer exists.")
        path = self._record("drafts", key, KEY)
        path.unlink()
        directory_sync(path.parent)

    def publish(self, key, token, actor):
        state = self.manifest()
        entry = self.draft(key)
        self.expect_draft(entry, token)
        if not entry:
            raise Conflict("Generate and review a draft first.")
        previous = state["reports"].get(key, {}).get("revision", 0)
        if previous != entry["based_on"]:
            raise Conflict("The publication changed. Regenerate and review the draft.")
        revision = previous + 1
        if previous and not entry["report"]["correction"]:
            raise ValueError("Provide an explanation for the corrected revision.")
        if not any(val is not None for val in entry["report"]["metrics"].values()):
            raise ValueError("The draft must contain at least one available public metric.")
        at, ref = utc_now(), uuid4().hex
        report = {**entry["report"], "revision": revision, "published_at": at}
        validated_projection(report, published=True)
        write_json(self._record("artifacts", ref), report)
        self._commit(state, key, ref, {
            "revision": revision, "ref": ref, "at": at,
            "summary": {k: report["metrics"][k] for k in FINANCIAL if report["metrics"].get(k) is not None},
        }, "published" if not previous else "revised", actor, report["correction"])
        # The committed manifest already makes this token unusable (based_on
        # differs). Cleanup is optional, including after a crash at this point.
        try:
            self._record("drafts", key, KEY).unlink(missing_ok=True)
        except OSError:
            pass
        return report

    def withdraw(self, key, revision, reason, actor):
        state = self.manifest()
        record = state["reports"].get(key)
        if not record or record["ref"] is None or record["revision"] != revision:
            raise Conflict("The active publication has changed.")
        self._commit(state, key, uuid4().hex, {
            **record, "ref": None, "summary": {}, "at": utc_now(),
        }, "withdrawn", actor, reason)

    def _commit(self, state, key, ref, record, action, actor, reason):
        event = {"previous": state["head"], "key": key, "revision": record["revision"],
                 "artifact": record["ref"], "at": record["at"], "actor": actor, "action": action, "reason": reason}
        write_json(self._record("history", ref), event)
        state["head"] = ref
        state["reports"][key] = record
        write_json(self.root / "manifest.json", state)

    def history(self, state, cursor=None):
        # Only reachable events are considered committed. An opaque cursor must
        # point into that chain. The format supports many decades of revisions.
        ref = state["head"]
        if cursor is not None and (not isinstance(cursor, str) or not TOKEN.fullmatch(cursor)):
            raise ValueError("Invalid publication history cursor.")
        seen = set()
        rows = []
        while ref and len(seen) < 4096:
            if ref in seen:
                raise StoreError("Invalid publication history chain.")
            seen.add(ref)
            event = read_json(self._record("history", ref), RECORD_LIMIT)
            if not isinstance(event, dict) or set(event) != {"previous", "key", "revision", "artifact", "at", "actor", "action", "reason"}:
                raise StoreError("A publication history record is unavailable.")
            if cursor is None or ref == cursor:
                cursor = None
                rows.append({"id": ref, **event})
            ref = event["previous"]
            if len(rows) == HISTORY_PAGE:
                return rows, ref
        if cursor is not None:
            raise ValueError("Publication history page is unavailable.")
        return rows, None

    def revision(self, state, ref):
        rows, _ = self.history(state, ref)
        if not rows or not rows[0]["artifact"]:
            return None
        row = rows[0]
        return self.artifact(row["artifact"], row["key"], row["revision"])
