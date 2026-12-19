from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import unicodedata
from uuid import UUID


READ_LIMIT = 2**20


def records(stream, limit):
    while limit > 0:
        line = stream.readline(limit)
        if not line:
            break
        limit -= len(line)
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("payload"), dict):
            yield record.get("type", ""), record["payload"]


def label(value):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())


def printable(char):
    return char.isprintable() or char in "\u200c\u200d" or unicodedata.category(char) == "Zs"


def message_text(value):
    if not isinstance(value, str):
        return ""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(char for char in value if char in "\n\t" or printable(char)).strip("\n")


def project_root():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=2,
        )
        if result.returncode == 0:
            return Path(result.stdout.rstrip("\n")).resolve()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return Path.cwd().resolve()


@dataclass
class Session:
    session_id: str
    path: Path
    cwd: Path | None
    updated: datetime
    indexed_title: str

    @property
    def title(self):
        if self.indexed_title:
            return self.indexed_title
        try:
            info = self.path.stat()
        except OSError:
            return self.session_id
        return read_title(self.path, info.st_mtime_ns, info.st_size) or self.session_id

    @property
    def preview(self):
        try:
            info = self.path.stat()
        except OSError:
            return "", ()
        return read_preview(self.path, info.st_mtime_ns, info.st_size)


@lru_cache(maxsize=512)
def read_title(path, _modified_ns, _size):
    try:
        with path.open("rb") as stream:
            for kind, event in records(stream, READ_LIMIT):
                message = preview_message(kind, event)
                if message and message[0] == "You":
                    return label(message[1])
    except OSError:
        pass
    return ""


@lru_cache(maxsize=64)
def read_preview(path, _modified_ns, size):
    model = ""
    messages = deque(maxlen=24)
    try:
        with path.open("rb") as stream:
            offset = max(0, size - READ_LIMIT)
            if offset:
                stream.seek(offset - 1)
                if stream.read(1) != b"\n":
                    stream.readline(READ_LIMIT)
            for kind, payload in records(stream, READ_LIMIT):
                if kind == "turn_context" and isinstance(payload.get("model"), str):
                    model = label(payload["model"])
                message = preview_message(kind, payload)
                if message and (not messages or messages[-1] != message):
                    messages.append(message)
    except OSError:
        pass
    return model, tuple(messages)


def preview_message(kind, payload):
    if payload.get("phase") == "commentary":
        return None
    if kind == "event_msg":
        event_type = payload.get("type")
        if event_type not in ("user_message", "agent_message"):
            return None
        role = "You" if event_type == "user_message" else "Codex"
        text = message_text(payload.get("message"))
    elif kind == "response_item" and payload.get("type") == "message":
        source_role = payload.get("role")
        content = payload.get("content")
        if source_role not in ("user", "assistant") or not isinstance(content, list):
            return None
        role = "You" if source_role == "user" else "Codex"
        text = "\n".join(message_text(part.get("text")) for part in content
                        if isinstance(part, dict) and part.get("type") in ("input_text", "output_text")).strip("\n")
        if role == "You" and text.lstrip().startswith(("# AGENTS.md instructions", "<environment_context>", "<user_action>")):
            return None
    else:
        return None
    return (role, text) if text.strip() else None


def load_sessions():
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    names = {}
    try:
        with (home / "session_index.jsonl").open("rb") as index:
            for line in index:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    title = label(entry.get("thread_name"))
                    if title:
                        names[entry["id"]] = title
    except OSError:
        pass

    paths = []
    for path in (home / "sessions").glob("*/*/*/rollout-*.jsonl"):
        try:
            paths.append((path.stat().st_mtime, path))
        except OSError:
            continue
    seen = set()
    for updated, path in sorted(paths, reverse=True):
        try:
            with path.open("rb") as stream:
                kind, meta = next(records(stream, READ_LIMIT), ("", {}))
                if kind != "session_meta" or not isinstance(meta.get("id"), str):
                    continue
                session_id = str(UUID(meta["id"]))
                source = meta.get("source")
                if session_id in seen or isinstance(source, dict) and "subagent" in source:
                    continue
                raw_cwd = meta.get("cwd")
                cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and Path(raw_cwd).is_absolute() else None
                modified = datetime.fromtimestamp(updated)
        except (OSError, ValueError, OverflowError):
            continue
        seen.add(session_id)
        yield Session(session_id, path, cwd, modified, names.get(session_id, ""))


class History:
    def __init__(self):
        self.root = project_root()
        self.pending = load_sessions()
        self.all = []
        self.local = []
        self.done = False

    def get(self, show_all, minimum):
        sessions = self.all if show_all else self.local
        while len(sessions) < minimum and not self.done:
            session = next(self.pending, None)
            if session is None:
                self.done = True
                break
            self.all.append(session)
            try:
                cwd = session.cwd.resolve() if session.cwd else None
            except (OSError, RuntimeError, ValueError):
                cwd = None
            if cwd and (cwd == self.root or self.root in cwd.parents):
                self.local.append(session)
        return sessions
