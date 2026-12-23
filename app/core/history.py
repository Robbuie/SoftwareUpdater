"""What was updated, when, and how it ended: one entry per attempt. Pure.

The activity log is gone when the window closes, and winget deletes its own
logs after about a week, so "it failed last month" used to leave nothing to
look at. `io/history.py` keeps these entries in a file; this is their shape
and their text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

#: Lines of a failed run's output worth keeping.
OUTPUT_LINES = 40


@dataclass
class Entry:
    at: str                      # local time, "2026-12-23 15:04:05"
    key: str
    name: str
    ok: bool
    note: str = ""
    source: str = ""             # winget, pip, npm, Windows Update
    package: str = ""
    before: str = ""
    after: str = ""
    code: int = 0
    installer_code: int | None = None
    log: str = ""
    #: The end of the program's output, for a failure.
    output: str = ""


_FIELDS = {f.name for f in fields(Entry)}


def to_dict(entry: Entry) -> dict:
    return asdict(entry)


def from_dict(data: object) -> Entry | None:
    """An entry from a line of the file, or None when it is not one. Unknown
    keys are dropped, so a newer version's file still reads."""
    if not isinstance(data, dict) or not all(
            isinstance(data.get(k), str) for k in ("at", "key", "name")):
        return None
    try:
        entry = Entry(**{"ok": False, **{k: v for k, v in data.items() if k in _FIELDS}})
    except TypeError:
        return None
    entry.ok = bool(entry.ok)
    for name in ("note", "source", "package", "before", "after", "log", "output"):
        setattr(entry, name, str(getattr(entry, name) or ""))
    entry.code = entry.code if isinstance(entry.code, int) else 0
    if not isinstance(entry.installer_code, int):
        entry.installer_code = None
    return entry


def tail(output: str, lines: int = OUTPUT_LINES) -> str:
    from app.core import winget

    kept = [line for line in winget.clean_lines(output)
            if any(ch.isalnum() for ch in line)]
    return "\n".join(kept[-lines:])


def latest(entries: list[Entry]) -> dict[str, Entry]:
    """The newest attempt for each row, from entries oldest first."""
    return {entry.key: entry for entry in entries}


def details(entry: Entry) -> str:
    """One attempt in full, for the history window and the clipboard."""
    lines = [entry.name, "", f"{'When':<18}{entry.at}",
             f"{'Result':<18}{'Updated' if entry.ok else 'Failed'}"]
    for label, value in (("What happened", entry.note), ("Source", entry.source),
                         ("Package", entry.package), ("From version", entry.before),
                         ("To version", entry.after)):
        if value:
            lines.append(f"{label:<18}{value}")
    if entry.code:
        lines.append(f"{'Result code':<18}0x{entry.code & 0xFFFFFFFF:08X}")
    if entry.installer_code is not None:
        lines.append(f"{'Installer code':<18}{entry.installer_code}")
    if entry.log:
        lines.append(f"{'Installer log':<18}{entry.log}")
    if entry.output:
        lines += ["", "Output:", entry.output]
    return "\n".join(lines)
