"""Per-user viewer registry. Only UUID records with a matching lock are managed."""
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from uuid import uuid4


if os.name == "nt":
    import pywintypes
    import win32con
    import win32file

    @contextmanager
    def _locked(path, *, owner):
        # Delete sharing lets the last concurrent scanner remove a stale lock.
        handle = win32file.CreateFile(
            str(path), win32con.GENERIC_READ | win32con.GENERIC_WRITE,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
            None, win32con.CREATE_NEW if owner else win32con.OPEN_EXISTING,
            win32con.FILE_ATTRIBUTE_NORMAL, None)
        try:
            flags = win32con.LOCKFILE_FAIL_IMMEDIATELY
            if owner:
                flags |= win32con.LOCKFILE_EXCLUSIVE_LOCK
            try:
                win32file.LockFileEx(handle, flags, 1, 0, pywintypes.OVERLAPPED())
            except pywintypes.error as exc:
                if owner or exc.winerror != 33:  # ERROR_LOCK_VIOLATION
                    raise
                yield False
            else:
                yield True
        finally:
            handle.Close()
    _errors = (OSError, pywintypes.error)
else:
    import fcntl

    @contextmanager
    def _locked(path, *, owner):
        # flock tracks an open file description even for discovery in the same process.
        with path.open("xb" if owner else "rb") as handle:
            try:
                fcntl.flock(handle, (fcntl.LOCK_EX if owner else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                if owner:
                    raise
                yield False
            else:
                yield True
    _errors = (OSError,)


def registry_dir():
    return Path.home() / ".anchorscad" / "viewers"


@contextmanager
def register(directory, endpoint, model, key=None, *, secret=None):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    uid = uuid4().hex
    record = directory / (uid + ".json")
    lock = record.with_suffix(".lock")
    temp = record.with_suffix(".tmp")
    entry = dict(instance_id=uid, key=key, pid=os.getpid(), endpoint=endpoint,
                 initial_model=Path(model).name, started_at=datetime.now(timezone.utc).isoformat())
    with ExitStack() as stack:
        # Register cleanup only after acquiring our unique file.
        owner = _locked(lock, owner=True)
        with owner:
            stack.callback(lock.unlink, missing_ok=True)
            if secret is not None:
                credential = record.with_suffix(".auth")
                if os.name == "nt":
                    import win32crypt
                    secret = win32crypt.CryptProtectData(secret, "AnchorSCAD viewer", None, None, None, 0)
                fd = os.open(credential, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
                stack.callback(credential.unlink, missing_ok=True)
                with os.fdopen(fd, "wb") as output:
                    output.write(secret)
            try:
                with temp.open("x", encoding="utf8") as stream:
                    json.dump(entry, stream)
                temp.replace(record)
                yield entry
            finally:
                temp.unlink(missing_ok=True)
                record.unlink(missing_ok=True)



def discover(directory, key=None):
    for record in directory.glob("*.json"):
        if not re.fullmatch("[0-9a-f]{32}", record.stem):
            continue
        lock = record.with_suffix(".lock")
        try:
            if lock.is_symlink() or record.is_symlink():
                continue
            with _locked(lock, owner=False) as acquired:
                if acquired:
                    # Never reuse an instance ID. Competing scans may both reach here.
                    record.unlink(missing_ok=True)
                    record.with_suffix(".auth").unlink(missing_ok=True)
                else:
                    entry = json.loads(record.read_text(encoding="utf8"))
                    if (isinstance(entry, dict) and entry.get("instance_id") == record.stem
                            and (key is None or entry.get("key") == key)):
                        yield {k: entry[k] for k in ("instance_id", "pid", "key", "endpoint",
                                                     "initial_model", "started_at")}
            if acquired:
                lock.unlink(missing_ok=True)
        except _errors + (ValueError, KeyError):
            # Missing, inaccessible or malformed records are never evidence of a stale owner.
            continue


def local_token(instance_id):
    """Read a Settings-started viewer credential for a same-user local client."""
    if not re.fullmatch("[0-9a-f]{32}", instance_id):
        raise ValueError("Invalid viewer instance")
    path = registry_dir() / (instance_id + ".auth")
    data = path.read_bytes()
    if os.name == "nt":
        import win32crypt
        data = win32crypt.CryptUnprotectData(data, None, None, None, 0)[1]
    return data.decode("ascii")
