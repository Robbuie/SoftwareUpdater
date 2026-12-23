"""What a failed winget upgrade means, and what is worth trying next. Pure.

winget ends with one result code of its own, and for an installer that failed
that code says only "the installer failed". The useful number, the
installer's own exit code, is in a line of the output, followed by the path
of the installer's log. 0.2.0 showed the last line, which was the path. This
reads both, says them in words, and sorts the failure by what would help:

- **busy**: another installation holds Windows Installer. Waiting helps, so
  the update run waits and tries again by itself.
- **running**: the program is open. Closing it helps; only the user can.
- **installer**: the installer gave up. Many that fail silently work, or at
  least say why, when their own window is shown.
- **network**: the download failed. Worth trying again.
- everything else is explained and not retried, because the same command
  would end the same way. A hash mismatch in particular is never bypassed: it
  means the download is not the file winget's catalogue describes.

The codes are Microsoft's published list (winget-cli, returnCodes.md, read
2026-12-23) and Windows Installer's documented exit codes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core import winget


class Kind:
    BUSY = "busy"
    RUNNING = "running"
    INSTALLER = "installer"
    NETWORK = "network"
    NOT_APPLICABLE = "not-applicable"
    HASH = "hash"
    POLICY = "policy"
    RESTART = "restart"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    OTHER = "other"


#: How a retry would run: the same way, or with the installer's own window.
AGAIN = "again"
WINDOW = "window"

_KINDS: dict[int, str] = {
    0x8A150006: Kind.INSTALLER,
    0x8A150008: Kind.NETWORK,
    0x8A150010: Kind.NOT_APPLICABLE,
    0x8A150011: Kind.HASH,
    0x8A15001B: Kind.POLICY,
    0x8A15001C: Kind.POLICY,
    0x8A15002B: Kind.NOT_APPLICABLE,
    0x8A15002E: Kind.NETWORK,
    0x8A15003A: Kind.POLICY,
    0x8A150049: Kind.INSTALLER,
    0x8A15006D: Kind.NETWORK,
    0x8A150101: Kind.RUNNING,
    0x8A150102: Kind.BUSY,
    0x8A150103: Kind.RUNNING,
    0x8A150107: Kind.NETWORK,
    0x8A150108: Kind.INSTALLER,
    0x8A15010A: Kind.RESTART,
    0x8A15010C: Kind.CANCELLED,
    0x8A15010F: Kind.POLICY,
    0x8A150111: Kind.RUNNING,
    0x8A150112: Kind.INSTALLER,
    0x8A150114: Kind.NOT_APPLICABLE,
    0x8A150115: Kind.INSTALLER,
}

#: Exit codes that mean the same thing whoever returns them: Windows
#: Installer's, and the Windows errors installers pass on. Small numbers (1,
#: 2, 5) are left out, because each installer maker uses them differently.
_INSTALLER: dict[int, tuple[str, str]] = {
    740: (Kind.INSTALLER, "it needs administrator rights"),
    1223: (Kind.CANCELLED, "the administrator prompt was declined"),
    1601: (Kind.INSTALLER, "Windows Installer could not be reached"),
    1602: (Kind.CANCELLED, "it was cancelled"),
    1603: (Kind.INSTALLER, "a fatal error during installation"),
    1612: (Kind.INSTALLER, "the original installer of the old version is missing"),
    1618: (Kind.BUSY, "another installation is in progress"),
    1619: (Kind.INSTALLER, "the installer package could not be opened"),
    1625: (Kind.POLICY, "blocked by this computer's policy"),
    1633: (Kind.NOT_APPLICABLE, "it is not made for this kind of computer"),
    1638: (Kind.NOT_APPLICABLE, "another version is already installed"),
    0x80073D02: (Kind.RUNNING, "the program is open"),
}

#: Windows Installer's "it went in, and wants a restart".
RESTART_CODES = frozenset({1641, 3010})

ADVICE: dict[str, str] = {
    Kind.BUSY: "Wait for the other installation to finish, then try again.",
    Kind.RUNNING: "Close the program, then try again.",
    Kind.INSTALLER: "Try again with the installer's own window, which may say what is wrong.",
    Kind.NETWORK: "Check the connection, then try again.",
    Kind.NOT_APPLICABLE: "winget cannot update this copy. Use the program's own updater, or "
                         "uninstall it and install the new version.",
    Kind.HASH: "The download does not match winget's catalogue, so it was not run. This "
               "usually clears up within a few days.",
    Kind.POLICY: "Your organization's policy blocks this. Ask IT.",
    Kind.RESTART: "Restart Windows, then update it again.",
    Kind.TIMEOUT: "The installer may have been waiting for an answer nobody could see. Try "
                  "again with its window shown.",
}


@dataclass
class Failure:
    kind: str
    text: str
    code: int = 0
    installer_code: int | None = None
    #: Where winget said the installer's log is.
    log: str = ""

    @property
    def advice(self) -> str:
        return ADVICE.get(self.kind, "")

    @property
    def note(self) -> str:
        return f"{self.text} {self.advice}".strip()

    def retry(self, *, window_shown: bool = False) -> str:
        """How trying again could end differently, or "" when it would not."""
        if self.kind in (Kind.BUSY, Kind.RUNNING, Kind.NETWORK):
            return AGAIN
        if self.kind in (Kind.INSTALLER, Kind.TIMEOUT) and not window_shown:
            return WINDOW
        return ""


# "Installer failed with exit code: 1603", or for MSIX "...: 0x80073d02 : text".
_EXIT = re.compile(r"exit code:?\s*(0x[0-9a-f]+|-?\d+)", re.I)
_LOG = re.compile(r"([A-Za-z]:\\[^\r\n]*?\.(?:log|txt))\s*$", re.I)


def installer_code(output: str) -> int | None:
    found = None
    for line in winget.clean_lines(output):
        match = _EXIT.search(line)
        if match:
            found = int(match.group(1), 0) & 0xFFFFFFFF
    return found


def installer_log(output: str) -> str:
    for line in reversed(winget.clean_lines(output)):
        match = _LOG.search(line)
        if match:
            return match.group(1)
    return ""


def last_words(output: str) -> str:
    """The last line that explains something: not a log's path, not progress."""
    for line in reversed(winget.clean_lines(output)):
        text = line.strip()
        if len(text) > 2 and not _LOG.search(text) and any(ch.isalpha() for ch in text):
            return text
    return ""


def read(code: int, output: str) -> Failure:
    """The failure behind one winget run that did not succeed."""
    code &= 0xFFFFFFFF
    kind = _KINDS.get(code, Kind.OTHER)
    text = winget.explain(code)
    inner = installer_code(output)
    log = installer_log(output)
    if inner is not None and inner != 0:
        known = _INSTALLER.get(inner)
        shown = str(inner) if inner < 0x10000 else f"0x{inner:08X}"
        if kind not in (Kind.INSTALLER, Kind.OTHER):
            # winget's own verdict wins where it has one: a package can say
            # what its installer's codes mean.
            text += f" (Installer exit code {shown}.)"
        else:
            kind = known[0] if known else Kind.INSTALLER
            text = (f"The installer stopped with exit code {shown}"
                    + (f": {known[1]}." if known else "."))
    elif code not in winget.RESULTS:
        words = last_words(output)
        if words:
            text += " " + words
    return Failure(kind, text, code, inner, log)


def timed_out(seconds: float) -> Failure:
    return Failure(Kind.TIMEOUT, f"Stopped after {seconds / 60:.0f} minutes without finishing.")
