#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cross-process atomic JSON state storage with file locking (stdlib only)."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
import uuid
from typing import Any, Callable, Iterator

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextlib.contextmanager
def file_lock(lock_path: str, timeout: float = 1.5) -> Iterator[None]:
    """Acquire an advisory exclusive lock on lock_path; fail-open on timeout/OS errors."""
    parent = os.path.dirname(lock_path)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            yield
            return

    handle = None
    locked = False
    try:
        try:
            handle = open(lock_path, "a+b")
        except OSError:
            yield
            return

        if sys.platform == "win32":
            try:
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
            except OSError:
                pass

        deadline = time.monotonic() + max(0.05, float(timeout))
        delay = 0.01
        while True:
            try:
                if sys.platform == "win32":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(delay)
                delay = min(0.04, delay * 1.5)

        yield
    finally:
        if handle is not None:
            if locked:
                try:
                    if sys.platform == "win32":
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                handle.close()
            except OSError:
                pass


def read_json(
    path: str,
    default_factory: Callable[[], dict[str, Any]],
    on_corrupt: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Read a JSON dict from path, returning default_factory() on missing/corrupt files."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        if not isinstance(value, dict):
            raise ValueError("not a dict")
        return value
    except FileNotFoundError:
        return default_factory()
    except (OSError, ValueError):
        if on_corrupt is not None:
            on_corrupt()
        return default_factory()


def atomic_write_json(path: str, value: Any) -> bool:
    """Atomically write JSON using a process/call-unique temp file and os.replace."""
    parent = os.path.dirname(path)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return False

    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
        last_err: OSError | None = None
        for attempt in range(3):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(0.015)
        if last_err is not None:
            raise last_err
        return False
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def atomic_update_json(
    path: str,
    default_factory: Callable[[], dict[str, Any]],
    mutator: Callable[[dict[str, Any]], dict[str, Any] | None],
    on_corrupt: Callable[[], None] | None = None,
    timeout: float = 1.5,
) -> dict[str, Any]:
    """Lock, read, mutate, and atomically write a JSON dict state file."""
    lock_path = path + ".lock"
    with file_lock(lock_path, timeout=timeout):
        current = read_json(path, default_factory, on_corrupt=on_corrupt)
        updated = mutator(current)
        final = current if updated is None else updated
        atomic_write_json(path, final)
        return final
