"""The update history file: `%LOCALAPPDATA%\\SoftwareUpdater\\history.jsonl`.

One JSON object per line, appended as each update ends, so a run that is
stopped halfway, or a window that is closed, still leaves what it did. It
stays on this machine. Failing to write it never fails an update.

Called from worker threads only.
"""

from __future__ import annotations

import json
import os

from app.core import history

FILE_NAME = "history.jsonl"
#: The newest entries kept; trimmed when the file holds half as many again.
KEEP = 2000


def path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local",
                                                          "share")
    return os.path.join(base, "SoftwareUpdater", FILE_NAME)


def load(where: str | None = None) -> list[history.Entry]:
    """Every entry, oldest first. A damaged line is skipped, not fatal: a
    power cut can leave half of one."""
    out: list[history.Entry] = []
    try:
        with open(where or path(), "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    entry = history.from_dict(json.loads(line))
                except ValueError:
                    continue
                if entry is not None:
                    out.append(entry)
    except OSError:
        return []
    return out


def add(entry: history.Entry, where: str | None = None) -> bool:
    target = where or path()
    line = json.dumps(history.to_dict(entry), ensure_ascii=False) + "\n"
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "a+b") as handle:
            # After half a line, start a new one rather than join it.
            if handle.tell() > 0:
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    line = "\n" + line
            handle.write(line.encode("utf-8", "replace"))
        return True
    except OSError:
        return False


def trim(where: str | None = None, keep: int = KEEP) -> None:
    target = where or path()
    entries = load(target)
    if len(entries) <= keep + keep // 2:
        return
    temporary = target + ".new"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            for entry in entries[-keep:]:
                handle.write(json.dumps(history.to_dict(entry), ensure_ascii=False) + "\n")
        os.replace(temporary, target)
    except OSError:
        pass
