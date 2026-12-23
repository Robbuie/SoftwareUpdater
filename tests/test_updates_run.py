"""An update run over a fake winget: what a failure is called, what is tried
again, what the history keeps, and copies installed side by side."""

from __future__ import annotations

import datetime as _dt
import threading

import pytest

from app.core import failures, history, inventory, plan, work
from app.core.failures import AGAIN, WINDOW, Kind
from app.core.inventory import Installed, Sources, Status
from app.core.winget import Row
from app.io import history as store
from app.io.run import Result

FAILED = ("Found Foo [Foo.App] Version 2.0\nStarting package install...\n"
          "Installer failed with exit code: {code}\n"
          "Installer log is available at: C:\\Users\\me\\AppData\\Local\\WinGet-Foo.log\n")
EXE, MSI = 0x8A150006, 0x8A150049


def test_installer_exit_code_is_shown_not_the_log_path():
    failure = failures.read(MSI, FAILED.format(code=1603))
    assert "1603" in failure.text and "fatal error" in failure.text
    assert ".log" not in failure.note
    assert failure.installer_code == 1603 and failure.log.endswith("WinGet-Foo.log")
    assert failure.retry() == WINDOW and failure.retry(window_shown=True) == ""


@pytest.mark.parametrize("code, output, kind, retry", [
    (EXE, FAILED.format(code=1618), Kind.BUSY, AGAIN),
    (EXE, FAILED.format(code=1), Kind.INSTALLER, WINDOW),
    (EXE, FAILED.format(code=-1), Kind.INSTALLER, WINDOW),
    (EXE, FAILED.format(code=1602), Kind.CANCELLED, ""),
    (0x8A150101, FAILED.format(code=5), Kind.RUNNING, AGAIN),
    (EXE, "Installer failed with exit code: 0x80073d02 : in use", Kind.RUNNING, AGAIN),
    (0x8A150011, "Installer hash does not match", Kind.HASH, ""),
    (0x8A15002B, "No applicable upgrade found.", Kind.NOT_APPLICABLE, ""),
    (0x8A15010F, "", Kind.POLICY, ""),
    (0x8A150008, "", Kind.NETWORK, AGAIN),
])
def test_kinds(code, output, kind, retry):
    failure = failures.read(code, output)
    assert (failure.kind, failure.retry()) == (kind, retry)


def test_unknown_code_keeps_wingets_last_words():
    failure = failures.read(0x80070005, "Something\nAccess is denied.\n  - \n")
    assert failure.text == "winget returned 0x80070005. Access is denied."


class Job:
    def __init__(self):
        self.cancel = threading.Event()
        self.events = []

    def progress(self, event):
        self.events.append(event)


@pytest.fixture
def winget(monkeypatch, tmp_path):
    """Answers in order; what was asked is in `.calls`."""
    from app.io import wingetcli

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(work, "BUSY_WAIT", 0.0)

    class Fake:
        answers: list = []
        calls: list = []

    fake = Fake()
    fake.answers, fake.calls = [], []

    def upgrade(exe, package_id, **options):
        fake.calls.append((package_id, options))
        return fake.answers.pop(0)

    monkeypatch.setattr(wingetcli, "upgrade", upgrade)
    return fake


def run(*steps):
    job = Job()
    return job, work.update(job, plan.Plan(winget=list(steps)), work.Settings("winget"))


STEP = plan.Step("winget:Foo.App", "Foo", "Foo.App", installed="1.0", available="2.0")


def test_run_reports_retry_and_writes_history(winget):
    winget.answers = [Result(MSI, FAILED.format(code=1603)), Result(0, "")]
    _job, outcome = run(STEP, plan.Step("winget:Bar", "Bar", "Bar", interactive=True))
    assert outcome.done == ["winget:Bar"] and outcome.retry == {"winget:Foo.App": WINDOW}
    assert [c[1]["interactive"] for c in winget.calls] == [False, True]
    foo, bar = store.load()
    assert not foo.ok and bar.ok
    assert (foo.before, foo.after, foo.installer_code) == ("1.0", "2.0", 1603)
    text = history.details(foo)
    assert "0x8A150049" in text and "1603" in text and "Starting package install" in text


def test_busy_installer_is_waited_out(winget):
    winget.answers = [Result(0x8A150102, ""), Result(0, "")]
    job, outcome = run(STEP)
    assert outcome.done == [STEP.key] and len(winget.calls) == 2
    assert any(e[0] == "wait" for e in job.events)


def test_busy_installer_is_not_waited_for_forever(winget):
    winget.answers = [Result(0x8A150102, "")] * 10
    _job, outcome = run(STEP)
    assert len(winget.calls) == 1 + work.BUSY_TRIES and outcome.retry == {STEP.key: AGAIN}


def test_stop_while_waiting(winget, monkeypatch):
    monkeypatch.setattr(work, "BUSY_WAIT", 30.0)
    winget.answers = [Result(0x8A150102, "")]
    job = Job()
    job.progress = lambda event: job.cancel.set() if event[0] == "wait" else None
    outcome = work.update(job, plan.Plan(winget=[STEP]), work.Settings("winget"))
    assert outcome.cancelled and len(winget.calls) == 1


def test_restart_code_is_success(winget):
    winget.answers = [Result(EXE, FAILED.format(code=3010))]
    _job, outcome = run(STEP)
    assert outcome.done == [STEP.key] and outcome.reboot


def test_history_survives_damage_and_is_trimmed(tmp_path):
    where = str(tmp_path / "deep" / "history.jsonl")
    for n in range(4):
        assert store.add(history.Entry(at="t", key=str(n), name="n", ok=True), where)
    with open(where, "ab") as handle:
        handle.write(b'{"at": "t", "key": "half')
    store.add(history.Entry(at="t", key="last", name="\u30e1\u30e2", ok=False), where)
    assert [e.key for e in store.load(where)] == ["0", "1", "2", "3", "last"]
    store.trim(where, keep=2)
    assert [e.key for e in store.load(where)] == ["3", "last"]
    assert history.latest(store.load(where))["last"].name == "\u30e1\u30e2"
    assert store.load(str(tmp_path / "none")) == []


# ---------------------------------------------------------------- the merge

RUNTIME = "Microsoft.DotNet.Runtime.8"


def build(installed, listed, upgrades):
    return inventory.build(Sources(installed=installed, winget_list=listed,
                                   winget_upgrades=upgrades), today=_dt.date(2026, 12, 23))


def runtimes(*versions):
    return ([Installed(f"Runtime {v}", v) for v in versions],
            [Row(f"Runtime {v}", RUNTIME, v, "", "winget") for v in versions])


def test_only_the_older_copy_is_out_of_date():
    installed, listed = runtimes("8.0.10", "8.0.22")
    items = build(installed, listed, [Row("Runtime 8.0.10", RUNTIME, "8.0.10", "8.0.22",
                                          "winget")])
    assert [i.status for i in items] == [Status.UPDATE, Status.CURRENT]


def test_two_old_copies_are_one_command():
    installed, listed = runtimes("8.0.10", "8.0.15")
    items = build(installed, listed, [Row(f"Runtime {v}", RUNTIME, v, "8.0.22", "winget")
                                      for v in ("8.0.10", "8.0.15")])
    assert [i.status for i in items] == [Status.UPDATE] * 2
    assert len(plan.build(items).winget) == 1


def test_an_offer_no_copy_matches_is_not_lost():
    installed, listed = runtimes("8.0.10", "8.0.15")
    items = build(installed, listed, [Row("Runtime", RUNTIME, "Unknown", "8.0.22", "winget")])
    assert all(i.status == Status.UPDATE for i in items)


def test_unknown_to_winget_but_not_to_the_registry():
    row = Row("Foo", "Foo.App", "Unknown", "4.0", "winget")
    step = plan.build(build([Installed("Foo", "3.1")], [row], [row])).winget[0]
    assert step.unknown_version
