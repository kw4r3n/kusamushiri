"""Crash-safe action receipts. Uncertain submissions require manual verification."""

import contextlib
import json
import math
import os
import re
import shlex
import socket
import stat
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import cast

from kusamushiri.i18n import tr
from kusamushiri.models import FailureKind, PostActionResult, PostActionTarget
from kusamushiri.parsing import extract_post_id


def _pid_namespace() -> str | None:
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return None


STATES = {"inflight", "success", "retryable", "permanent", "auth", "ambiguous", "pending", "blocked"}
_KEY_PATTERN = re.compile(r"(?:post|repost|like):[0-9]+")


class ActionJournal:
    def __init__(self, path: Path, scope: str) -> None:
        self.path = path
        self.scope = scope
        self.entries: dict[str, str] = {}
        self.cooldown_until = 0.0
        self.cooldown_reason = ""
        self.completed_since_pause = 0
        self._lock_path = path.with_name(path.name + ".lock")
        self._wal_path = path.with_name(path.name + ".wal")
        self._retain_lock = False
        self._lock_owned = False
        self.stop_reason = ""
        self.viewer: str | None = None

    @staticmethod
    def key(target: PostActionTarget) -> str:
        post_id = extract_post_id(target.url)
        if not post_id.isascii() or not post_id.isdecimal() or target.kind not in {"post", "repost", "like"}:
            raise ValueError("Cannot record an action without a numeric post ID and known kind")
        return f"{target.kind}:{post_id}"

    @contextmanager
    def _recovery_guard(self) -> Iterator[None]:
        if os.name != "posix":
            yield
            return
        import fcntl

        # Keep this inode permanently. flock is released even by SIGKILL; unlinking
        # would allow two processes to lock different inodes under the same name.
        fd = os.open(self._lock_path.with_suffix(".recovering"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Journal recovery is in progress; no action was started.") from None
            yield
        finally:
            os.close(fd)

    def __enter__(self) -> "ActionJournal":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._recovery_guard():
            return self._acquire()

    def _acquire(self) -> "ActionJournal":
        try:
            fd = os.open(self._lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as error:
            raise RuntimeError(
                "Action journal is locked; another job may be using it. No action was started."
            ) from error
        os.close(fd)
        self._lock_owned = True
        try:
            self._write_lock("ready")
            self._load()
        except BaseException:
            self._lock_path.unlink()
            self._lock_owned = False
            raise
        return self

    def __exit__(self, typ: type[BaseException] | None, value: BaseException | None, tb: TracebackType | None) -> None:
        try:
            if not self._retain_lock and self._wal_path.exists():
                self._write()
        finally:
            if not self._retain_lock:
                self._lock_path.unlink()
            self._lock_owned = False

    def _sync_directory(self) -> None:
        if os.name == "posix":
            fd = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def arm_isolation_storage(self) -> None:
        """Make the already-held lock durable before allowing scoped continuation."""
        try:
            fd = os.open(self._lock_path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            self._sync_directory()
        except BaseException:
            self._retain_lock = True
            raise

    def persist_isolated_deadline(self, deadline: float) -> None:
        try:
            self.defer_until(deadline, tr("周辺通信の休止期限を保持"))
        except BaseException:
            # The durable pre-existing lock blocks restart even if a new deadline
            # cannot be saved. It requires manual review, never automatic unlink.
            self._retain_lock = True
            raise

    def _load(self) -> None:
        entries: dict[str, str] = {}
        completed = 0
        cooldown_until = 0.0
        cooldown_reason = ""
        stop_reason = ""
        viewer: str | None = None
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            data = None
        if data is not None:
            if not isinstance(data, dict) or data.get("version") != 1 or data.get("scope") != self.scope:
                raise ValueError("Action journal version/profile mismatch; no action was started")
            raw_entries = data.get("entries")
            deadline = data.get("cooldown_until", 0)
            if (
                not isinstance(raw_entries, dict)
                or not all(isinstance(k, str) and _KEY_PATTERN.fullmatch(k) and isinstance(v, str) and v in STATES for k, v in raw_entries.items())
                or isinstance(deadline, bool)
                or not isinstance(deadline, (int, float))
                or not math.isfinite(deadline)
                or deadline < 0
            ):
                raise ValueError("Invalid action journal; no action was started")
            raw_completed = data.get("completed_since_pause", 0)
            if isinstance(raw_completed, bool) or not isinstance(raw_completed, int) or raw_completed < 0:
                raise ValueError("Invalid completion counter; no action was started")
            raw_cooldown_reason = data.get("cooldown_reason", "")
            if not isinstance(raw_cooldown_reason, str) or len(raw_cooldown_reason) > 512:
                raise ValueError("Invalid cooldown reason; no action was started")
            raw_stop_reason = data.get("stop_reason", "")
            raw_viewer = data.get("viewer")
            if not isinstance(raw_stop_reason, str) or len(raw_stop_reason) > 512 or raw_viewer is not None and (not isinstance(raw_viewer, str) or re.fullmatch(r"[A-Za-z0-9_]{1,15}", raw_viewer) is None):
                raise ValueError("Invalid journal stop reason/viewer; no action was started")
            entries = dict(raw_entries)
            completed = raw_completed
            cooldown_reason = raw_cooldown_reason
            cooldown_until = float(deadline)
            stop_reason, viewer = raw_stop_reason, raw_viewer
        completed = self._replay_wal(entries, completed)
        self.entries = entries
        self.completed_since_pause = completed
        self.cooldown_reason = cooldown_reason
        self.cooldown_until = cooldown_until
        self.stop_reason, self.viewer = stop_reason, viewer

    def _replay_wal(self, entries: dict[str, str], completed: int) -> int:
        try:
            raw = self._wal_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return completed
        if not raw:
            return completed
        if not raw.endswith("\n"):
            raise ValueError("Invalid action journal WAL; no action was started")
        for line in raw[:-1].split("\n"):
            item = json.loads(line)
            if not isinstance(item, dict) or set(item.keys()) != {"k", "s", "c"}:
                raise ValueError("Invalid action journal WAL; no action was started")
            key, state, count = item["k"], item["s"], item["c"]
            if (
                not isinstance(key, str)
                or _KEY_PATTERN.fullmatch(key) is None
                or not isinstance(state, str)
                or state not in STATES
                or type(count) is not bool
            ):
                raise ValueError("Invalid action journal WAL; no action was started")
            if entries.get(key) != state:
                if count and state == "success":
                    completed += 1
                entries[key] = state
        return completed

    def _write_lock(self, state: str) -> None:
        if not self._lock_owned:
            return
        # A truncated/interrupted metadata write is deliberately not recoverable.
        with self._lock_path.open("w") as stream:
            json.dump({"version": 1, "pid": os.getpid(), "host": socket.gethostname(),
                       "scope": self.scope, "recovery_state": state, "pid_namespace": _pid_namespace()}, stream)
            stream.flush()
            os.fsync(stream.fileno())

    def recover_lock(self, *, legacy_owner_stopped: bool = False) -> Path | None:
        """Recover dead owners, or back up empty locks with explicit operator attestation."""
        if os.name != "posix":
            raise RuntimeError("Safe owner liveness checks are only supported on POSIX; no lock was removed")
        with self._recovery_guard():
            info = self._lock_path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Journal lock must be a regular file; no lock was removed")
            if info.st_size == 0:
                if not legacy_owner_stopped:
                    raise ValueError("Empty lock (legacy version, or a write interrupted before owner metadata was saved) has no owner metadata. Stop all jobs using this profile, then explicitly use recover --legacy-owner-stopped. No lock was removed.")
                self._load()
                # Keep an exclusive backup before releasing this metadata-free lock.
                backup_fd, backup_name = tempfile.mkstemp(prefix=self._lock_path.name + ".bak-legacy-", dir=self.path.parent)
                os.close(backup_fd)
                backup = Path(backup_name)
                self._sync_directory()
                current = self._lock_path.lstat()
                if (current.st_dev, current.st_ino, current.st_size) != (info.st_dev, info.st_ino, 0):
                    backup.unlink()
                    raise RuntimeError("Journal lock changed during recovery; no lock was removed")
                self._lock_path.replace(backup)
                self._sync_directory()
                return backup
            data = json.loads(self._lock_path.read_text())
            if not isinstance(data, dict) or data.get("version") != 1 or data.get("host") != socket.gethostname() or data.get("scope") != self.scope or data.get("recovery_state") != "ready" or data.get("pid_namespace") != _pid_namespace():
                raise ValueError("Unknown/legacy lock or uncertain storage; automatic recovery is unsafe. No lock was removed.")
            pid = data.get("pid")
            if type(pid) is not int or pid <= 0:
                raise ValueError("Invalid lock owner; no lock was removed")
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Lock owner is still alive; no lock was removed")
            self._load()  # Validate the durable journal before making it available.
            self._lock_path.unlink()
            self._sync_directory()

    def bind_viewer(self, viewer: str) -> None:
        if self.viewer is not None and self.viewer.casefold() != viewer.casefold():
            raise ValueError("Journal account does not match the signed-in account")
        self.viewer = viewer
        self._write()

    def record_stop(self, reason: str) -> None:
        self.stop_reason = reason
        self._write()

    def status(self) -> dict[str, object]:
        self._load()
        return {"states": dict(Counter(self.entries.values())), "stop_reason": self.stop_reason,
                "not_before": self.cooldown_until, "locked": self._lock_path.exists(), "viewer": self.viewer,
                "held": {key: value for key, value in self.entries.items() if value in {"inflight", "ambiguous", "auth", "blocked", "permanent"}}}

    def wait_before_browser(self, cap: float, wait: Callable[[float], bool]) -> None:
        # Caller holds the journal lock: no browser/profile is opened during this wait.
        while (remaining := self.cooldown_until - time.time()) > 0:
            if remaining > cap:
                self.record_stop("single_wait_limit")
                raise ValueError("Saved server deadline exceeds the per-wait cap; deadline retained")
            if wait(remaining):
                self.record_stop("cancelled")
                raise InterruptedError("Resume cancelled; deadline retained")

    def previous_result(self, target: PostActionTarget) -> PostActionResult | None:
        from kusamushiri.actions import action_label_for

        state = self.entries.get(self.key(target))
        if state is None or state in {"retryable", "pending"}:
            return None
        if state == "success":
            return PostActionResult(target, action_label_for(target.kind), True, None, attempts=0)
        kind = "ambiguous" if state == "inflight" else state
        return PostActionResult(
            target,
            action_label_for(target.kind),
            False,
            tr("記録された {state} のため再実行しません。X で確認し、kusamushiri-cli resolve --profile {profile} --kind {kind} --post-id {post_id} に、反映済みなら --verified-applied、未反映なら --verified-not-applied を付けて記録してください。",
               state=kind, profile=shlex.quote(self.scope), kind=target.kind, post_id=extract_post_id(target.url)),
            failure_kind=cast(FailureKind, kind),
            attempts=0,
        )

    def _append_wal(self, key: str, state: str, count_completion: bool) -> None:
        line = json.dumps({"k": key, "s": state, "c": count_completion}, separators=(",", ":")) + "\n"
        created = False
        try:
            try:
                fd = os.open(self._wal_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                created = True
            except FileExistsError:
                fd = os.open(self._wal_path, os.O_WRONLY | os.O_APPEND, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(line)
                stream.flush()
                os.fsync(stream.fileno())
            if created:
                self._sync_directory()
        except BaseException:
            self._retain_lock = True
            raise

    def record(self, target: PostActionTarget, state: str, *, count_completion: bool = True) -> None:
        if state not in STATES:
            raise ValueError("Invalid action state")
        key = self.key(target)
        if self.entries.get(key) == state:
            return  # Already durable; skip redundant WAL append.
        self._append_wal(key, state, count_completion)
        if count_completion and state == "success":
            self.completed_since_pause += 1
        self.entries[key] = state

    def forget_successes(self, keys: Iterable[str]) -> None:
        """Prune redundant receipts; the caller persists the batch state once."""
        for key in list(keys):
            if self.entries.get(key) == "success":
                del self.entries[key]

    def reset_batch_count(self) -> None:
        self.completed_since_pause = 0
        self._write()

    def defer_until(self, deadline: float, reason: str = "") -> None:
        if reason:
            self.cooldown_reason = reason
        elif not deadline:
            self.cooldown_reason = ""
        self.cooldown_until = max(self.cooldown_until, deadline) if deadline else 0.0
        self._write()

    def _write(self) -> None:
        payload = {
            "version": 1,
            "stop_reason": self.stop_reason,
            "viewer": self.viewer,
            "scope": self.scope,
            "entries": self.entries,
            "cooldown_until": self.cooldown_until,
            "cooldown_reason": self.cooldown_reason,
            "completed_since_pause": self.completed_since_pause,
        }
        retained = self._retain_lock
        self._retain_lock = True
        self._write_lock("writing")
        fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(payload, stream, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, self.path)
            with contextlib.suppress(FileNotFoundError):
                self._wal_path.unlink()
            self._sync_directory()
            self._write_lock("ready")
            self._retain_lock = retained
        except BaseException:
            self._retain_lock = True
            with contextlib.suppress(OSError):
                os.unlink(temp_name)
            raise
