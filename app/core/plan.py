"""From chosen rows to the steps that update them. Pure.

Two ways exist to update something, and they behave differently enough that
a plan keeps them apart:

- **winget**, one package at a time, run as the user. Each step is its own
  installer; one failing does not stop the next. A per-machine package's
  installer asks for elevation itself.
- **Windows Update**, every chosen offer in one elevated run. The agent
  downloads and installs a set together and wants one administrator prompt
  for it, not one per driver.

winget steps go first. They are quick, they are what people usually mean,
and the Windows Update run can end with a request to restart.

A row with no way to update it here (old drivers, programs winget does not
know) is listed in `manual`, so the confirmation can say what will not
happen as plainly as what will.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.inventory import Action, Item
from app.core.versions import is_known


@dataclass
class Step:
    key: str
    name: str
    winget_id: str = ""
    winget_source: str = ""
    unknown_version: bool = False
    installed: str = ""
    available: str = ""
    #: Show the installer's own window: a second try after a silent failure.
    interactive: bool = False


@dataclass
class Plan:
    winget: list[Step] = field(default_factory=list)
    wu: list[Item] = field(default_factory=list)
    #: pip and npm packages: one command each, as the user.
    dev: list[Item] = field(default_factory=list)
    manual: list[Item] = field(default_factory=list)

    @property
    def wu_ids(self) -> list[str]:
        seen: dict[str, None] = {}
        for item in self.wu:
            for ident in item.wu_ids:
                seen.setdefault(ident, None)
        return list(seen)

    @property
    def empty(self) -> bool:
        return not self.winget and not self.wu and not self.dev

    def describe(self) -> list[str]:
        lines = []
        if self.winget:
            lines.append(f"{len(self.winget)} with winget, one after another:")
            lines.extend(f"    {s.name}" for s in self.winget)
        if self.wu:
            lines.append(f"{len(self.wu)} from Windows Update, together, after one "
                         "administrator prompt:")
            lines.extend(f"    {i.name}" for i in self.wu)
        if self.dev:
            lines.append(f"{len(self.dev)} developer package(s), with pip or npm:")
            lines.extend(f"    {i.name}" for i in self.dev)
        if self.manual:
            lines.append(f"{len(self.manual)} cannot be updated from here and are left out:")
            lines.extend(f"    {i.name}" for i in self.manual)
        return lines


def build(items: list[Item], *, interactive: frozenset[str] | set[str] = frozenset()) -> Plan:
    """`interactive`: keys of rows whose installer should show its window."""
    plan = Plan()
    planned: set[str] = set()
    for item in items:
        if item.updatable and item.action == Action.WINGET and item.winget_id:
            source = item.winget_source if item.winget_source in ("winget", "msstore") else ""
            # Copies installed side by side share an id, and one command
            # covers the id. A second would find nothing left and "fail".
            if item.winget_id.lower() in planned:
                continue
            planned.add(item.winget_id.lower())
            plan.winget.append(Step(
                item.key, item.name, item.winget_id, source,
                unknown_version=item.winget_unknown or not is_known(item.installed),
                installed=item.installed, available=item.available,
                interactive=item.key in interactive))
        elif item.updatable and item.action == Action.WU and item.wu_ids:
            plan.wu.append(item)
        elif item.updatable and item.action in (Action.PIP, Action.NPM) and item.tool:
            plan.dev.append(item)
        else:
            plan.manual.append(item)
    return plan
