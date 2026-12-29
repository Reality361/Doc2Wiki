"""Persist plans, source mappings and an undo journal outside the wiki."""

from base64 import b64decode, b64encode
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
from tempfile import NamedTemporaryFile

from .wiki import build_plan, digest, path_key


class Conflict(ValueError):
    """The file or wiki changed after it was reviewed."""


def encode_bytes(value):
    if isinstance(value, bytes):
        return {"$bytes": b64encode(value).decode("ascii")}
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def decode_bytes(value):
    return b64decode(value["$bytes"]) if value.keys() == {"$bytes"} else value


def pack(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=encode_bytes)


def unpack(value: str):
    return json.loads(value, object_hook=decode_bytes)


def state_home() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Doc2Wiki"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "doc2wiki"


@contextmanager
def exclusive_lock(path: Path):
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Conflict("Another Doc2Wiki command is using this wiki.") from exc
        # Closing the handle releases the lock, including after process exit.
        yield


@contextmanager
def open_wiki(root: Path, private_home: Path | None = None):
    root = root.resolve()
    state = (private_home or state_home()).resolve() / digest(path_key(root).encode("utf-8"))
    if state.is_relative_to(root):
        raise ValueError("The private state directory must be outside the wiki.")
    state.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(state / "lock"):
        db = sqlite3.connect(state / "state.sqlite3")
        try:
            wiki = Wiki(root, db)
            wiki.recover()
            yield wiki
        finally:
            db.close()


class Wiki:
    def __init__(self, root: Path, db: sqlite3.Connection):
        self.root = root
        self.db = db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT);
            CREATE TABLE IF NOT EXISTS plans (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT);
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER UNIQUE, payload TEXT, undone INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT);
        """)
        initial = {"revision": 0, "documents": {}, "origins": {}, "files": {}}
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO state VALUES (1, ?)", (pack(initial),))

    def snapshot(self):
        return unpack(self.db.execute("SELECT payload FROM state WHERE id = 1").fetchone()[0])

    def target(self, name: str) -> Path:
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or ":" in name or "\\" in name:
            raise Conflict(f"Unsafe output path: {name}")
        target = self.root.joinpath(*relative.parts)
        if target.resolve() != target or target.is_symlink():
            raise Conflict(f"Refusing to use a linked output path: {target}")
        return target

    def read(self, name: str) -> bytes | None:
        path = self.target(name)
        if path.is_file():
            return path.read_bytes()
        if path.exists():
            raise Conflict(f"Expected a file at {path}")
        return None

    def write(self, name: str, data: bytes | None, expected: bytes | None) -> None:
        path = self.target(name)
        if self.read(name) != expected:
            raise Conflict(f"Output changed during the operation: {path}")
        if data is None:
            path.unlink()
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=".doc2wiki-", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                if expected is None:
                    if os.name == "nt":
                        temporary.rename(path)
                    else:
                        os.link(temporary, path)
                else:
                    if self.read(name) != expected:
                        raise Conflict(f"Output changed during the operation: {path}")
                    os.replace(temporary, path)
            finally:
                handle.close()
                temporary.unlink(missing_ok=True)

    def save_plan(self, inputs: list[Path], label: str) -> tuple[int | None, dict]:
        plan = build_plan(self, inputs, label)
        current = self.snapshot()
        if plan["after"] == current:
            return None, plan
        plan["before_files"] = self.read_expected(plan["changes"], current)
        with self.db:
            plan_id = self.db.execute("INSERT INTO plans (payload) VALUES (?)", (pack(plan),)).lastrowid
        return plan_id, plan

    def get_plan(self, plan_id: int) -> dict:
        row = self.db.execute("SELECT payload FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            raise ValueError(f"Plan {plan_id} does not exist for this wiki.")
        return unpack(row[0])

    def read_expected(self, changes: dict, snapshot: dict) -> dict:
        files = {}
        for name in changes:
            data = self.read(name)
            actual = digest(data) if data is not None else None
            if actual != snapshot["files"].get(name):
                raise Conflict(f"Output exists outside Doc2Wiki or was modified: {self.target(name)}")
            files[name] = data
        return files

    def apply(self, plan_id: int) -> int:
        plan = self.get_plan(plan_id)
        current = self.snapshot()
        if plan["revision"] != current["revision"]:
            raise Conflict("This plan is stale. Run import again and review the new plan.")
        before = self.read_expected(plan["changes"], current)
        for name, checksum in plan["inputs"].items():
            path = Path(name)
            if not path.is_file() or digest(path.read_bytes()) != checksum:
                raise Conflict(f"Source changed after preview: {path}")
            if path.is_relative_to(self.root):
                relative = path.relative_to(self.root).as_posix()
                if relative in plan["changes"]:
                    raise Conflict(f"An output would replace a source document: {path}")

        after = deepcopy(plan["after"])
        after["revision"] = current["revision"] + 1
        history = {"snapshot": current, "files": before}
        with self.file_operation(before, plan["changes"]):
            operation = self.db.execute(
                "INSERT INTO history (plan_id, payload) VALUES (?, ?)", (plan_id, pack(history))
            ).lastrowid
            self.save_snapshot(after)
        return operation

    def undo(self) -> int:
        row = self.db.execute(
            "SELECT id, payload FROM history WHERE undone = 0 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            raise ValueError("No applied import to undo.")
        operation, payload = row
        history = unpack(payload)
        current = self.snapshot()
        before = self.read_expected(history["files"], current)
        after = history["snapshot"]
        after["revision"] = current["revision"] + 1
        with self.file_operation(before, history["files"]):
            self.db.execute("UPDATE history SET undone = 1 WHERE id = ?", (operation,))
            self.save_snapshot(after)
        return operation

    def save_snapshot(self, snapshot: dict) -> None:
        self.db.execute("UPDATE state SET payload = ? WHERE id = 1", (pack(snapshot),))

    @contextmanager
    def file_operation(self, before: dict, after: dict):
        with self.db:
            self.db.execute("INSERT INTO pending VALUES (1, ?)", (pack({"before": before, "after": after}),))
        try:
            for name, data in after.items():
                self.write(name, data, before[name])
            with self.db:
                yield
                self.db.execute("DELETE FROM pending WHERE id = 1")
        except Exception:
            self.recover()
            raise

    def recover(self) -> None:
        row = self.db.execute("SELECT payload FROM pending WHERE id = 1").fetchone()
        if row is None:
            return
        pending = unpack(row[0])
        for name, before in pending["before"].items():
            actual = self.read(name)
            if actual == before:
                continue
            if actual != pending["after"][name]:
                raise Conflict(f"Recovery found a manual change. Preserve it and restore the pending version: {name}")
            self.write(name, before, actual)
        with self.db:
            self.db.execute("DELETE FROM pending WHERE id = 1")
