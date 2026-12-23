"""Tests for the V1 measurement probes (src/input/harness/probe.py, plan A Task V1).

No board, no radio, no window, no arduino-cli: the link, the listener/sink, the process list, the board list and
the clock are fakes. `ProbeLink.play()` writes the listener transitions its steps would cause (the board as a
perfect keyboard) into a shared key log that `ProbeSink.stop()` writes as the probe dir's `keys.jsonl`, so the
probe reports run analyze.py / realism.py on real C5 files.
"""
import ast
import asyncio
import dataclasses
import io
import json
import logging
import math
import random
import re
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from returns.result import Failure, Success

from src.input import input_layer
from src.input.harness import analyze, faults, listener, probe, soak
from src.input.harness.listener import VK_BY_KEY
from src.input.link import InputError, SendReport, SessionInfo
from src.input.protocol import Accepted, Done, Key, Step, key_name, transitions

from input_fakes import FakeClock, patch_clock, pong, write_jsonl, write_run  # tests/input/input_fakes.py

MS = 1_000_000
ONE_PORT = json.dumps({"detected_ports": [
    {"port": {"address": "COM4", "properties": {"vid": "0x303A", "pid": "0x1001"}}},
    {"port": {"address": "COM1", "properties": {}}},
]})


# ---- fakes ---------------------------------------------------------------------------------------

class ProbeLink:
    """A BleLink stand-in. play() takes the schedule's duration + 20 ms of fake time and logs the listener
    transitions of its steps (1 ms after the send, at the scheduled offsets) into `keys`, unless the transition's
    running index is in `drop_keys`. `fail_plays` (1-based) fail with `fail_error`, after logging their transitions
    (1 ms after the send) if `fail_delivers`.

    Board clock (M2 phase): with `board_offset_ns` set, the board's u32 microsecond clock reads
    (qpc_ns - board_offset_ns) / 1000, every play logs a PONG stamped at its send, DONE carries
    t0_us = board time of the send + `t0_shift_us(play)` and one late_us per step (0). `grid_ns` puts every
    listener transition on the next multiple of it (the connection-event lattice).

    Key log (M5, M8): `tick(qpc_ns)` gives each event's tick_ms; `injected` sets every event's injected bit;
    `repeat=(delay_ns, period_ns)` adds OS auto-repeat downs of a held key from delay_ns after its down, every
    period_ns, before its up."""

    MAX_PLAYS = 5000

    def __init__(self, clock, keys, fail_plays=(), fail_error=InputError.LINK_LOST, drop_keys=(),
                 board_offset_ns=None, t0_shift_us=lambda play: 0, grid_ns=None, itvl=12, tick=lambda qpc: 0,
                 injected=False, repeat=None, fail_delivers=False):
        self.clock = clock
        self.keys = keys
        self.events = []
        self.plays = 0
        self.fail_plays = set(fail_plays)
        self.fail_error = fail_error
        self.fail_delivers = fail_delivers
        self.drop_keys = set(drop_keys)
        self.n_transitions = 0
        self.pongs = []
        self.connected = False
        self.board_offset_ns = board_offset_ns
        self.t0_shift_us = t0_shift_us
        self.grid_ns = grid_ns
        self.itvl = itvl
        self.tick = tick
        self.injected = injected
        self.repeat = repeat

    def _key(self, qpc, vk, down, repeat=False):
        return {"qpc_ns": qpc, "vk": vk, "down": down, "injected": self.injected, "tick_ms": self.tick(qpc),
                "repeat": repeat}

    def board_us(self, ns):
        return (ns - self.board_offset_ns) // 1_000 % (1 << 32)

    def _pong_at(self, ns):
        return pong(itvl=self.itvl, board_us=123_456 if self.board_offset_ns is None else self.board_us(ns))

    def connect(self, timeout_s=30.0):
        self.events.append("connect")
        self.connected = True
        now = self.clock.clock()
        self.pongs.append((now, self._pong_at(now)))
        return Success(SessionInfo("AA:BB", 247, self._pong_at(now)))

    def close(self):
        self.events.append("close")
        self.connected = False

    def take_pongs(self):
        out, self.pongs = self.pongs, []
        return out

    def faults(self):
        return []

    def play(self, steps):
        self.plays += 1
        assert self.plays <= self.MAX_PLAYS, "runaway probe loop"
        self.events.append("play")
        if self.plays in self.fail_plays:
            if self.fail_delivers:
                sent = self.clock.clock()
                self.keys.extend(self._key(sent + MS + t * 100_000, VK_BY_KEY[k], d) for t, k, d in transitions(steps))
            self.clock.now += 5 * MS
            return Failure(self.fail_error)
        sent = self.clock.clock()
        t0_us, late_us = 0, ()
        if self.board_offset_ns is not None:
            self.pongs.append((sent, self._pong_at(sent)))
            t0_us = (self.board_us(sent) + self.t0_shift_us(self.plays)) % (1 << 32)
            late_us = (0,) * len(steps)
        rows = []
        for t_100us, key, down in transitions(steps):
            qpc = sent + MS + t_100us * 100_000
            if self.grid_ns:
                qpc = -(-qpc // self.grid_ns) * self.grid_ns
            if self.n_transitions not in self.drop_keys:
                rows.append(self._key(qpc, VK_BY_KEY[key], down))
            self.n_transitions += 1
        if self.repeat is not None:
            delay, period = self.repeat
            for i, r in enumerate(list(rows)):
                up = next((u["qpc_ns"] for u in rows[i + 1:] if u["vk"] == r["vk"] and not u["down"]), None)
                t = r["qpc_ns"] + delay
                while r["down"] and up is not None and t < up:
                    rows.append(self._key(t, r["vk"], True, repeat=True))
                    t += period
        self.keys.extend(rows)
        self.clock.now += sum(s.delta_100us for s in steps) * 100_000 + 20 * MS
        n = self.clock.clock()
        return Success(SendReport(seq=self.plays, sent_ns=sent, written_ns=sent + 1_000, accepted_ns=sent + 2_000,
                                  done_ns=n, accepted=Accepted(self.plays, 0),
                                  done=Done(seq=self.plays, status=0, fail_step=None, rc=0, t0_us=t0_us,
                                            late_us=late_us)))

    def release_all(self):
        self.events.append("release_all")
        return Success(None)


class ProbeSink:
    """H1's Listener stand-in: in front unless `away_from_command` (1-based run_command count) is reached; stop()
    appends the shared key log to <run dir>/keys.jsonl (the real listener opens it with "a", listener.py:254).
    `click` False: the start wait never sees the sink."""

    def __init__(self, run_dir, keys, click=True, away_from_check=None):
        self.run_dir = run_dir
        self.keys = keys
        self.click = click
        self.away_from_check = away_from_check
        self.checks = 0
        self.stopped = False

    def sink_is_foreground(self):
        self.checks += 1
        if self.away_from_check is not None and self.checks >= self.away_from_check:
            return False
        return self.click

    def bring_sink_to_foreground(self):
        return self.sink_is_foreground()

    def stop(self):
        self.stopped = True
        with open(self.run_dir / "keys.jsonl", "a", encoding="utf-8", newline="\n") as fh:
            for row in self.keys:
                fh.write(json.dumps(row) + "\n")


class Rig:
    """One fake link + sink per probe, as probe.py makes them; records every one made."""

    def __init__(self, clock, link_kw=None, sink_kw=None):
        self.clock = clock
        self.link_kw = link_kw or {}
        self.sink_kw = sink_kw or {}
        self.links = []
        self.sinks = []
        self.blocked = []  # the block_vks each probe's listener was started with
        self._keys = None

    def new_link(self):
        self._keys = []
        link = ProbeLink(self.clock, self._keys, **self.link_kw)
        self.links.append(link)
        return link

    def start_sink(self, run_dir, block_vks):
        self.blocked.append(block_vks)
        sink = ProbeSink(run_dir, self._keys, **self.sink_kw)
        self.sinks.append(sink)
        return sink


@pytest.fixture(autouse=True)
def no_real_board(monkeypatch):
    """`link_loss_hold` resets the board: whatever a test of this file forgets to fake, no port is looked up with the
    real arduino-cli and no esptool starts."""
    monkeypatch.setattr(faults, "find_board_port", lambda: pytest.fail("a test looked for the real board"))
    monkeypatch.setattr(faults, "reset_board", lambda *a, **k: pytest.fail("a test would have reset the real board"))


@pytest.fixture
def clock(monkeypatch):
    fc = FakeClock()
    patch_clock(monkeypatch, fc, soak, input_layer, probe)
    monkeypatch.setattr(soak, "_read_answer", lambda: Success("y"))
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: Success(ONE_PORT))
    return fc


def _rows(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def _session(run_dir):
    with open(run_dir / "session.json", encoding="utf-8") as fh:
        return json.load(fh)


def _cfg(tmp_path, probes=("delivery",), seed=5):
    return probe.ProbeConfig(probes=tuple(probes), out=tmp_path / "run", seed=seed, cli="arduino-cli")


def _run(tmp_path, clock, probes=("delivery",), rig=None, **kw):
    rig = rig if rig is not None else Rig(clock)
    code = probe.run_probes(_cfg(tmp_path, probes, **kw), rig.new_link, rig.start_sink)
    return code, rig


def _dummy(name, n=2, report=None):
    """A registered-probe stand-in: `n` taps of E, then `report(run_dir)` (default: one line)."""
    def commands(ctx):
        for _ in range(n):
            ctx.issue(soak.Command("tap", (Key.E,)))
    return probe.Probe(name, commands, report or (lambda run_dir: probe.ProbeReport([f"{name} ran"])))


@pytest.fixture
def two_dummies(monkeypatch):
    probes = {"one": _dummy("one"), "two": _dummy("two")}
    monkeypatch.setattr(probe, "PROBES", probes)
    return probes


# ---- step 2: the board port (hard rule 3) --------------------------------------------------------

def test_board_ports_keeps_only_vid_303a_pid_1001_any_case():
    text = json.dumps({"detected_ports": [
        {"port": {"address": "COM4", "properties": {"vid": "0x303a", "pid": "0x1001"}}},
        {"port": {"address": "COM5", "properties": {"vid": "0x303A", "pid": "0x0002"}}},
        {"port": {"address": "COM6", "properties": None}},
        {"port": {"address": "COM7"}},
    ]})
    assert probe.board_ports(text) == ["COM4"]


@pytest.mark.parametrize("ports", [[], ["COM4", "COM9"]])
def test_board_port_is_a_failure_unless_exactly_one(monkeypatch, ports):
    text = json.dumps({"detected_ports": [{"port": {"address": p, "properties": {"vid": "0x303A", "pid": "0x1001"}}}
                                          for p in ports]})
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: Success(text))
    got = probe.board_port("cli")
    assert isinstance(got, Failure) and str(len(ports)) in got.failure() and text in got.failure()


def test_board_port_success_and_cli_failure(monkeypatch):
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: Success(ONE_PORT))
    assert probe.board_port("cli") == Success("COM4")
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: Failure("arduino-cli exited 1"))
    assert probe.board_port("cli") == Failure("arduino-cli exited 1")


def test_board_list_json_runs_the_cli_and_reports_a_missing_exe():
    got = probe._board_list_json("C:/no/such/arduino-cli.exe")
    assert isinstance(got, Failure) and "arduino-cli" in got.failure()


# ---- steps 1/2 and the foreground check: refusals (step 1 is the MapleStory question, exit 2) ----------------

def test_answer_n_refuses_before_any_link_listener_or_dir(tmp_path, clock, monkeypatch, capsys):
    monkeypatch.setattr(soak, "_read_answer", lambda: Success("n"))
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: pytest.fail("the board port is looked up after step 1"))
    code, rig = _run(tmp_path, clock)
    assert code == soak.EXIT_REFUSED
    assert rig.links == [] and rig.sinks == [] and not (tmp_path / "run").exists()
    line = "refused: MapleStory not confirmed closed (answer: n)"
    assert capsys.readouterr().err.splitlines().count(line) == 1  # printed once, no tool prefix


def test_ctrl_c_at_the_question_exits_130(tmp_path, clock, monkeypatch, capsys):
    def interrupted():
        raise KeyboardInterrupt
    monkeypatch.setattr(soak, "_read_answer", interrupted)
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: pytest.fail("the board port is looked up after step 1"))
    code, rig = _run(tmp_path, clock)
    assert code == soak.EXIT_INTERRUPTED
    assert rig.links == [] and rig.sinks == [] and not (tmp_path / "run").exists()
    assert "interrupted (Ctrl-C) at the MapleStory question; nothing was sent" in capsys.readouterr().err


def test_no_board_port_is_blocked_before_any_link_listener_or_dir(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(probe, "_board_list_json", lambda cli: Success(json.dumps({"detected_ports": []})))
    code, rig = _run(tmp_path, clock)
    assert code == probe.EXIT_BLOCKED
    assert rig.links == [] and rig.sinks == [] and not (tmp_path / "run").exists()


def test_sink_never_in_front_is_blocked_with_nothing_sent_and_later_probes_not_run(tmp_path, clock, two_dummies,
                                                                                   capsys):
    rig = Rig(clock, sink_kw={"click": False})
    code, rig = _run(tmp_path, clock, probes=("one", "two"), rig=rig)
    assert code == probe.EXIT_BLOCKED
    link = rig.links[0]
    assert "connect" not in link.events and "play" not in link.events
    assert rig.sinks[0].stopped and len(rig.links) == 1
    assert _session(tmp_path / "run" / "one")["end_ns"] is not None
    assert not (tmp_path / "run" / "two").exists()
    err = capsys.readouterr().err
    assert "BLOCKED" in err and "not run: two" in err


# ---- the runner: per-probe dirs, links, listeners ---------------------------------------------------------

def test_each_probe_gets_its_own_link_listener_and_complete_run_dir(tmp_path, clock, two_dummies, capsys):
    code, rig = _run(tmp_path, clock, probes=("one", "two"))
    assert code == probe.EXIT_OK
    assert len(rig.links) == 2 and len(rig.sinks) == 2
    for name, link, sink in zip(("one", "two"), rig.links, rig.sinks):
        d = tmp_path / "run" / name
        assert sink.run_dir == d and sink.stopped
        assert link.events == ["connect", "play", "play", "close"]  # no release_all on a normal end
        for f in ("commands.jsonl", "pongs.jsonl", "link_faults.jsonl", "faults.jsonl", "link.log", "session.json",
                  "keys.jsonl", "report.txt"):
            assert (d / f).exists(), (name, f)
        rows = _rows(d / "commands.jsonl")
        assert [r["seq"] for r in rows] == [0, 1] and all(r["stimulus_ns"] is not None for r in rows)
        s = _session(d)
        assert s["seed"] == 5 and s["connected_ns"] is not None and s["process_check"] == "answered y: MapleStory closed"
        assert (d / "report.txt").read_text(encoding="utf-8") == f"{name} ran\n"
    out = capsys.readouterr().out
    assert "one ran" in out and "two ran" in out


def test_the_report_runs_on_closed_files(tmp_path, clock, monkeypatch):
    seen = {}

    def report(run_dir):
        seen["session"] = _session(run_dir)  # written by RunWriter.close()
        seen["keys"] = _rows(run_dir / "keys.jsonl")  # written by the sink's stop()
        return probe.ProbeReport(["ok"])
    monkeypatch.setattr(probe, "PROBES", {"one": _dummy("one", report=report)})
    code, _ = _run(tmp_path, clock, probes=("one",))
    assert code == probe.EXIT_OK
    assert seen["session"]["end_ns"] is not None and len(seen["keys"]) == 4  # 2 taps: down + up each


def test_probe_streams_depend_on_the_seed_and_the_probe_name_only():
    def draw(seed, name):
        return [g.integers(1 << 30) for g in probe.probe_streams(seed, name)]
    assert draw(5, "two") == draw(5, "two")
    assert draw(5, "two") != draw(6, "two") and draw(5, "two") != draw(5, "one")


def test_exit_codes_blocked_and_stop_are_3_and_4_and_distinct_from_the_soaks():
    # the run sheet and the operator rely on these literals (A-V1-Ra m2)
    assert probe.EXIT_BLOCKED == 3 and probe.EXIT_STOP == 4
    soak_codes = {soak.EXIT_OK, soak.EXIT_ABORT, soak.EXIT_REFUSED, soak.EXIT_INTERRUPTED}
    assert soak_codes == {0, 1, 2, 130} and not soak_codes & {probe.EXIT_BLOCKED, probe.EXIT_STOP}


def test_a_reused_run_dir_starts_each_probes_keys_jsonl_fresh(tmp_path, clock, two_dummies):
    # A-V1-Ra m1: the listener appends to keys.jsonl; after a reboot the old qpc_ns can be larger than this run's,
    # so stale lines would land in the last windows as extras / dropped deliveries
    stale = json.dumps({"qpc_ns": 10**18, "vk": 69, "down": True, "injected": False, "tick_ms": 0, "repeat": False})
    for name in ("one", "two"):
        d = tmp_path / "run" / name
        d.mkdir(parents=True)
        (d / "keys.jsonl").write_text(stale + "\n", encoding="utf-8")
    code, _ = _run(tmp_path, clock, probes=("one", "two"))
    assert code == probe.EXIT_OK
    for name in ("one", "two"):
        text = (tmp_path / "run" / name / "keys.jsonl").read_text(encoding="utf-8")
        assert stale not in text and len(text.splitlines()) == 4  # this run's two taps: down + up each


def test_review_items_print_and_a_stop_ends_the_run(tmp_path, clock, monkeypatch, capsys):
    stop = probe.ProbeReport(["measured"], review=["writes can reorder"], stop="reorder seen")
    monkeypatch.setattr(probe, "PROBES", {"one": _dummy("one", report=lambda d: stop), "two": _dummy("two")})
    code, rig = _run(tmp_path, clock, probes=("one", "two"))
    assert code == probe.EXIT_STOP
    assert len(rig.links) == 1 and not (tmp_path / "run" / "two").exists()
    out, err = capsys.readouterr()
    assert "[review] one: writes can reorder" in out
    assert "reorder seen" in err and "not run: two" in err
    assert "[review] one: writes can reorder" in (tmp_path / "run" / "one" / "report.txt").read_text(encoding="utf-8")


# ---- aborts: FOCUS_LOST, link loss, the one question asked once, Ctrl-C ----------------------------------------

def test_focus_lost_stops_like_the_soak_and_names_the_probes_not_run(tmp_path, clock, two_dummies, capsys):
    # check 1: wait_for_click's bring; 2: command 0's focus check; 3: command 1's -> away, never back
    rig = Rig(clock, sink_kw={"away_from_check": 3})
    code, rig = _run(tmp_path, clock, probes=("one", "two"), rig=rig)
    assert code == probe.EXIT_ABORT
    d = tmp_path / "run" / "one"
    rows = _rows(d / "commands.jsonl")
    assert rows[-1]["status"] == "FOCUS_LOST" and rows[-1]["seq"] == 1 and len(rows) == 2
    assert rig.links[0].events == ["connect", "play", "release_all", "close"]
    assert rig.sinks[0].stopped and _session(d)["end_ns"] is not None
    assert len(rig.links) == 1 and not (tmp_path / "run" / "two").exists()
    assert not (d / "report.txt").exists()
    err = capsys.readouterr().err
    assert "[review] FOCUS_LOST in probe one" in err and "not run: two" in err


def test_link_loss_aborts_with_release_all(tmp_path, clock, two_dummies, capsys):
    rig = Rig(clock, link_kw={"fail_plays": {1}, "fail_error": InputError.LINK_LOST})
    code, rig = _run(tmp_path, clock, probes=("one", "two"), rig=rig)
    assert code == probe.EXIT_ABORT
    assert rig.links[0].events == ["connect", "play", "release_all", "close"]
    rows = _rows(tmp_path / "run" / "one" / "commands.jsonl")
    assert rows[-1]["error"] == "LINK_LOST"
    assert "not run: two" in capsys.readouterr().err


def test_a_non_link_failure_is_logged_and_the_probe_goes_on(tmp_path, clock, two_dummies):
    rig = Rig(clock, link_kw={"fail_plays": {1}, "fail_error": InputError.REJECTED})
    code, rig = _run(tmp_path, clock, probes=("one",), rig=rig)
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "one" / "commands.jsonl")
    assert [r["error"] for r in rows] == ["REJECTED", None]


def test_read_answer_is_called_once_per_run(tmp_path, clock, two_dummies, monkeypatch):
    """Two probes, each command 61 s long: a left-in 60 s re-check (or a per-probe check) would ask again."""
    calls = []

    def counting():
        calls.append(1)
        return Success("y")
    monkeypatch.setattr(soak, "_read_answer", counting)

    rig = Rig(clock)
    orig_new = rig.new_link

    def new_link():
        link = orig_new()
        base = link.play

        def play(steps):
            clock.now += 61 * 1_000_000_000  # every command passes the old 60 s re-check period
            return base(steps)
        link.play = play
        return link
    start_ns = clock.now
    code = probe.run_probes(_cfg(tmp_path, ("one", "two")), new_link, rig.start_sink)
    assert code == probe.EXIT_OK
    assert clock.now - start_ns > 2 * 2 * 61 * 1_000_000_000  # 2 probes x 2 commands x 61 s
    assert len(calls) == 1
    assert all(link.events == ["connect", "play", "play", "close"] for link in rig.links) and len(rig.links) == 2


def test_two_probes_share_one_answer(tmp_path, clock, two_dummies, monkeypatch):
    calls = []

    def once():
        calls.append(1)
        assert len(calls) == 1, "asked a second time"
        return Success("y")
    monkeypatch.setattr(soak, "_read_answer", once)
    code, rig = _run(tmp_path, clock, probes=("one", "two"))
    assert code == probe.EXIT_OK and len(rig.links) == 2
    for name in ("one", "two"):
        assert _session(tmp_path / "run" / name)["process_check"] == "answered y: MapleStory closed"


def test_ctrl_c_releases_and_closes(tmp_path, clock, monkeypatch):
    def commands(ctx):
        raise KeyboardInterrupt
    monkeypatch.setattr(probe, "PROBES", {"one": probe.Probe("one", commands, lambda d: probe.ProbeReport([]))})
    code, rig = _run(tmp_path, clock, probes=("one",))
    assert code == probe.EXIT_INTERRUPTED
    assert rig.links[0].events == ["connect", "release_all", "close"] and rig.sinks[0].stopped


def test_listener_start_failure_aborts_without_connecting(tmp_path, clock, two_dummies):
    rig = Rig(clock)

    def start_sink(run_dir, block_vks):
        raise OSError("hook not installed")
    code = probe.run_probes(_cfg(tmp_path, ("one",)), rig.new_link, start_sink)
    assert code == probe.EXIT_ABORT and "connect" not in rig.links[0].events


def test_connect_failure_aborts(tmp_path, clock, two_dummies):
    rig = Rig(clock)
    orig = rig.new_link

    def new_link():
        link = orig()
        link.connect = lambda timeout_s=30.0: Failure("no device named 'Guiness' found")
        return link
    code = probe.run_probes(_cfg(tmp_path, ("one",)), new_link, rig.start_sink)
    assert code == probe.EXIT_ABORT and "play" not in rig.links[0].events


# ---- probe: every command type (delivery) ------------------------------------------------------------------

def test_delivery_issues_every_command_type_twenty_times(tmp_path, clock):
    code, rig = _run(tmp_path, clock)
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "delivery" / "commands.jsonl")
    assert len(rows) == 7 * 20 + 20 + 4 * 20 + 20 + 20
    by = {}
    for r in rows:
        by.setdefault(r["action"], []).append(r)
    assert {a: len(v) for a, v in by.items()} == {"tap": 140, "walk": 20, "teleport": 80, "drop": 20, "sequence": 20}
    assert all(r["intended_ms"] == 1000.0 for r in by["walk"])
    assert all(r["status"] == "OK" for r in rows)
    first_keys = [r["steps"][0][1] for r in by["tap"]]
    assert sorted(set(first_keys)) == sorted(int(k) for k in soak.TAP_KEYS)
    assert all(first_keys.count(int(k)) == 20 for k in soak.TAP_KEYS)
    tele = [r["steps"][0][1] for r in by["teleport"]]  # the direction goes down first (C3 teleport: dir + Alt)
    assert all(tele.count(int(k)) == 20 for k in soak.ARROWS)
    for r in by["sequence"]:
        downs = sum(1 for prev, cur in zip([[0, 0]] + r["steps"], r["steps"]) if cur[1] & ~prev[1])
        assert downs == 4


def test_delivery_report_passes_on_a_perfect_board(tmp_path, clock, capsys):
    code, _ = _run(tmp_path, clock)
    assert code == probe.EXIT_OK
    report = (tmp_path / "run" / "delivery" / "report.txt").read_text(encoding="utf-8")
    assert "Delivery: PASS" in report and "Listener liveness: PASS" in report
    assert "delivery probe: PASS" in report and "[review]" not in report


def test_delivery_report_fails_with_a_review_item_on_a_dropped_key(tmp_path, clock, capsys):
    rig = Rig(clock, link_kw={"drop_keys": {7}})
    code, _ = _run(tmp_path, clock, rig=rig)
    assert code == probe.EXIT_OK  # reported, not a stop (plan V1 step 3)
    report = (tmp_path / "run" / "delivery" / "report.txt").read_text(encoding="utf-8")
    assert "Delivery: FAIL" in report and "dropped 1" in report
    assert "[review] delivery:" in report


def test_delivery_is_seeded(tmp_path, clock):
    _run(tmp_path / "a", clock, seed=9)
    _run(tmp_path / "b", clock, seed=9)
    a = _rows(tmp_path / "a" / "run" / "delivery" / "commands.jsonl")
    b = _rows(tmp_path / "b" / "run" / "delivery" / "commands.jsonl")
    assert [r["steps"] for r in a] == [r["steps"] for r in b]


# ---- CLI ------------------------------------------------------------------------------------------------

def test_cli_defaults_and_probe_selection():
    cfg = probe.config_from_args(probe.parse_args(["--seed", "3"]))
    assert cfg.probes == probe.default_probes() == ("delivery", "m2", "m4", "m5", "m6", "m8", "m7",
                                                        "release_mid_hold", "release_ordering")
    assert cfg.seed == 3
    assert cfg.out.parent == probe.PROBE_ROOT and cfg.cli == probe.CLI_DEFAULT
    cfg = probe.config_from_args(probe.parse_args(["--probes", "delivery", "--run", "r1", "--cli", "x.exe"]))
    assert cfg.probes == ("delivery",) and cfg.out == probe.PROBE_ROOT / "r1" and cfg.cli == "x.exe"


def test_cli_refuses_an_unknown_probe_before_anything_runs(monkeypatch, capsys):
    monkeypatch.setattr(probe, "_new_link", lambda: pytest.fail("no link may be made"))
    assert probe.main(["--probes", "delivery,nope"]) == probe.EXIT_REFUSED
    assert "nope" in capsys.readouterr().err


def test_main_runs_the_selected_probes(tmp_path, clock, monkeypatch):
    rig = Rig(clock)
    monkeypatch.setattr(probe, "_new_link", rig.new_link)
    monkeypatch.setattr(probe, "_start_sink", rig.start_sink)
    monkeypatch.setattr(probe, "PROBES", {"one": _dummy("one"), "two": _dummy("two")})
    assert probe.main(["--probes", "two", "--out", str(tmp_path / "x"), "--seed", "1"]) == probe.EXIT_OK
    assert (tmp_path / "x" / "two" / "report.txt").exists() and not (tmp_path / "x" / "one").exists()


def test_main_prints_reports_verbatim_through_a_cp1252_stdout(tmp_path, clock, monkeypatch):
    # A-V1live-D1: a redirected stdout is cp1252 on Windows and the reports quote analyze's "≥"/"≤" targets, so the
    # first report print crashed (UnicodeEncodeError) without PYTHONIOENCODING=utf-8 in the environment
    rig = Rig(clock)
    monkeypatch.setattr(probe, "_new_link", rig.new_link)
    monkeypatch.setattr(probe, "_start_sink", rig.start_sink)
    monkeypatch.setattr(probe, "PROBES", {"one": _dummy("one", report=lambda run_dir: probe.ProbeReport(
        ["target: ≥10,000 commands, p99 ≤ 100 ms"]))})
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="cp1252"))
    assert probe.main(["--probes", "one", "--out", str(tmp_path / "x"), "--seed", "1"]) == probe.EXIT_OK
    sys.stdout.flush()
    assert "target: ≥10,000 commands, p99 ≤ 100 ms" in buf.getvalue().decode("utf-8")


# ---- piece 2: shared helpers --------------------------------------------------------------------------

def test_histogram_bins_counts_and_out_of_range():
    lines = probe.histogram("h", [-1.0, 0.0, 0.5, 1.0, 2.0, 5.0], 0.0, 2.0, 2)
    assert lines[0].startswith("h: n 6") and "below 0: 1, above 2: 1" in lines[0]
    assert lines[1].split()[2:4] == ["1.000)", "2"] and lines[2].split()[2:4] == ["2.000]", "2"]
    assert probe.histogram("h", [], 0.0, 1.0, 4) == ["h: n/a n 0"]


def _p(qpc_ns, board_us, itvl=12):
    return {"qpc_ns": qpc_ns, "board_us": board_us, "itvl_units": itvl}


def test_board_send_ns_takes_the_tightest_pong_across_the_u32_wrap():
    sent = 10_000 * MS
    # board time of `sent` is 2^32 - 100 us; t0 is 300 us later (past the wrap), first step 0, late 50 us
    row = {"sent_ns": sent, "t0_us": 200, "late_us": [50, 0], "steps": [[0, 1], [500, 0]]}
    pongs = [_p(sent, (1 << 32) - 100),                    # on time: send = sent + 350 us
             _p(sent + 2 * MS, (1 << 32) - 100 + 1_000),   # 1 ms delivery delay: would say sent + 1.35 ms
             _p(sent + 6_000 * MS, 5)]                     # outside the 5 s window
    assert probe.board_send_ns(row, pongs) == sent + 350_000
    assert probe.board_send_ns({**row, "late_us": []}, pongs) is None
    assert probe.board_send_ns(row, pongs[2:]) is None


def test_ci_ms_at_uses_the_last_pong_at_or_before():
    pongs = [_p(10, 0, itvl=6), _p(20, 0, itvl=12)]
    assert probe.ci_ms_at(pongs, 5) == 7.5 and probe.ci_ms_at(pongs, 15) == 7.5 and probe.ci_ms_at(pongs, 20) == 15.0
    assert probe.ci_ms_at([], 5) is None


# ---- piece 2: M2 (jitter on / off) ------------------------------------------------------------------------

def _board_rig(clock, **kw):
    # the board's u32 microsecond clock wraps 50 ms after the fake clock starts
    return Rig(clock, link_kw={"board_offset_ns": clock.now - ((1 << 32) - 50_000) * 1_000, **kw})


def _report(tmp_path, name):
    return (tmp_path / "run" / name / "report.txt").read_text(encoding="utf-8")


def test_m2_and_m2_nojitter_send_the_same_100_commands_of_holds_chords_and_gaps(tmp_path, clock):
    code, _ = _run(tmp_path / "a", clock, probes=("m2",))
    assert code == probe.EXIT_OK
    code, _ = _run(tmp_path / "b", clock, probes=("m2_nojitter",))
    assert code == probe.EXIT_OK
    a = _rows(tmp_path / "a" / "run" / "m2" / "commands.jsonl")
    b = _rows(tmp_path / "b" / "run" / "m2_nojitter" / "commands.jsonl")
    # same action and the same keys pressed in the same order (the step masks differ only by the drawn timings)
    shape = [[(r["action"], [vk for vk, down in analyze.expected_transitions(r) if down]) for r in rows]
             for rows in (a, b)]
    assert len(a) == probe.M2_N and shape[0] == shape[1]
    assert {r["action"] for r in a} == {"tap", "teleport", "sequence", "drop"}
    types = {s["type"] for r in a for s in r["samples"]}
    assert {"hold", "chord_offset", "gap"} <= types and "hold_clipped" not in types


def test_m2_phase_locked_to_one_point_is_a_review_item_with_jitter_on(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m2",), rig=_board_rig(clock))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m2")
    assert "START_JITTER on" in rep and "measured - chosen hold (unpaired 0): n " in rep
    assert "measured - chosen chord_offset (unpaired 0): n 50" in rep
    assert "measured - chosen gap (unpaired 0): n 50" in rep
    # perfect board: key-down 1 ms after the send, CI 15 ms -> every phase is 1/15 of the CI
    assert "board send -> first key-down: n 100 min 1.000 ms p50 1.000 ms" in rep
    assert "mean resultant length R 1.000" in rep
    assert "[review] m2: phase with START_JITTER on is not U(0, CI)" in rep


def test_m2_phase_spread_over_the_ci_passes_and_jitter_off_never_reviews(tmp_path, clock):
    spread = {"t0_shift_us": lambda play: (play * 7_919) % 15_000}
    code, _ = _run(tmp_path / "on", clock, probes=("m2",), rig=_board_rig(clock, **spread))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path / "on", "m2")
    assert "phase vs U(0, CI): KS D" in rep and "[review]" not in rep
    code, _ = _run(tmp_path / "off", clock, probes=("m2_nojitter",), rig=_board_rig(clock))
    rep = _report(tmp_path / "off", "m2_nojitter")
    assert "START_JITTER off" in rep and "R 1.000" in rep and "[review]" not in rep


def test_m2_hold_mod_ci_on_the_connection_event_lattice(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m2",), rig=_board_rig(clock, grid_ns=15 * MS))
    assert code == probe.EXIT_OK
    head = next(line for line in _report(tmp_path, "m2").splitlines() if line.startswith("measured hold mod CI"))
    assert "max 0.000" in head  # every measured hold is a whole number of 15 ms connection events


def test_m2_phase_is_na_without_board_times(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m2",))
    assert code == probe.EXIT_OK and "phase: n/a" in _report(tmp_path, "m2")


@pytest.mark.parametrize("pvalue, reviewed", [(0.0099, True), (0.01, False)])
def test_m2_phase_ks_review_is_p_strictly_below_alpha_0_01(tmp_path, clock, monkeypatch, pvalue, reviewed):
    # A-V1-Ra M9 / A-CP7: the plan's alpha 0.01, and p == alpha is not a review item
    code, _ = _run(tmp_path, clock, probes=("m2",), rig=_board_rig(clock))
    assert code == probe.EXIT_OK
    monkeypatch.setattr(probe.stats, "kstest", lambda *a, **k: SimpleNamespace(statistic=0.5, pvalue=pvalue))
    review = probe.m2_report(tmp_path / "run" / "m2", jitter=True).review
    assert any("not U(0, CI)" in r for r in review) is reviewed


# ---- piece 2: M4 (fixed chord offsets) ------------------------------------------------------------------

def test_fixed_chord_model_calls_the_base_draw_first_then_cycles_the_offsets():
    import numpy as np
    from src.input.timing import TimingModel
    fixed, base = probe.FixedChordModel(np.random.default_rng(1)), TimingModel(np.random.default_rng(1))
    got = [fixed.chord_offset() for _ in range(8)]
    for _ in range(8):
        base.chord_offset()
    assert got == list(probe.M4_OFFSETS_MS) + [probe.M4_OFFSETS_MS[0]]
    assert fixed.draws == base.draws == 8 and fixed.hold() == base.hold()  # same stream position (C3)


def test_m4_teleports_fifty_per_fixed_offset(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m4",))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "m4" / "commands.jsonl")
    offs = [s["chosen_ms"] for r in rows for s in r["samples"] if s["type"] == "chord_offset"]
    assert {r["action"] for r in rows} == {"teleport"} and len(rows) == 350
    assert {x: offs.count(x) for x in set(offs)} == {x: 50 for x in probe.M4_OFFSETS_MS}
    rep = _report(tmp_path, "m4")
    assert "commanded 2 ms: collapsed (< 1 ms) 0/50 (0.0%), unpaired 0" in rep
    assert "model-weighted collapse share: 0.0%" in rep and "Chord order: PASS" in rep and "[review]" not in rep


def test_m4_reviews_against_spec_l15_when_most_model_offsets_collapse(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m4",), rig=Rig(clock, link_kw={"grid_ns": 100 * MS}))
    assert code == probe.EXIT_OK
    assert "[review] m4: against spec:L15" in _report(tmp_path, "m4")


def test_m4_expected_collapse_weights_by_the_model_mass():
    mass = probe.m4_model_mass()
    assert abs(sum(mass.values()) - 1) < 1e-9 and mass[2.0] == mass[5.0] == 0.0  # the model's offsets are >= 8 ms
    assert probe.m4_expected_collapse({x: 1.0 for x in probe.M4_OFFSETS_MS}) == pytest.approx(1.0)
    only_small = {x: (1.0 if x <= 15 else 0.0) for x in probe.M4_OFFSETS_MS}
    assert probe.m4_expected_collapse(only_small) == pytest.approx(mass[10.0] + mass[15.0])
    assert probe.m4_expected_collapse({2.0: 1.0}) is None


@pytest.mark.parametrize("share, reviewed", [(0.5, False), (0.5001, True)])
def test_m4_review_is_a_collapse_share_strictly_above_half(tmp_path, clock, monkeypatch, share, reviewed):
    # A-V1-Ra M19 / A-CP7: "most model offsets collapse" (plan V1 M4) is > 50%, and exactly 50% is not
    code, _ = _run(tmp_path, clock, probes=("m4",))
    assert code == probe.EXIT_OK
    monkeypatch.setattr(probe, "m4_expected_collapse", lambda shares: share)
    review = probe.m4_report(tmp_path / "run" / "m4").review
    assert any("against spec:L15" in r for r in review) is reviewed


# ---- piece 2: M7 -----------------------------------------------------------------------------------

def test_m7_prints_latency_and_the_m7_split(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m7",))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "m7" / "commands.jsonl")
    assert len(rows) == probe.M7_N and {r["action"] for r in rows} == {"tap"}
    rep = _report(tmp_path, "m7")
    assert "Latency: PASS p99 1.000 ms over 100 commands" in rep
    for part in ("write", "board accept", "board to listener", "total"):
        assert f"M7 {part} p50" in rep
    assert "[review]" not in rep


# ---- piece 2: CLI and the run sheet --------------------------------------------------------------------

def test_m2_nojitter_runs_alone(monkeypatch, capsys):
    monkeypatch.setattr(probe, "run_probes", lambda *a: pytest.fail("must refuse before running"))
    assert probe.main(["--probes", "m2,m2_nojitter"]) == probe.EXIT_REFUSED
    assert "m2_nojitter runs alone" in capsys.readouterr().err
    assert "m2_nojitter" not in probe.default_probes()


def test_run_sheet_prints_every_step_and_executes_nothing(monkeypatch, capsys):
    def boom(*a, **k):
        pytest.fail("the run sheet must execute nothing")
    monkeypatch.setattr(probe.subprocess, "run", boom)
    monkeypatch.setattr(probe, "run_probes", boom)
    monkeypatch.setattr(probe, "_new_link", boom)
    monkeypatch.setattr(probe, "_start_sink", boom)
    monkeypatch.setattr(soak, "_read_answer", boom)
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    assert ('--probes delivery,m2,m4,m5,m6,m8,m7,release_mid_hold,release_ordering --run "$RUN" '
            '--seed "$SEED"') in out
    assert ('"$CLI" compile -b "$FQBN" -u -p "$PORT" --output-dir $REPO/firmware/build/probe-nojitter '
            '--build-property "compiler.cpp.extra_flags=-DSTART_JITTER=0" $REPO/firmware/Helix_BLE') in out
    assert '"$CLI" compile -b "$FQBN" -u -p "$PORT" --output-dir $REPO/firmware/build $REPO/firmware/Helix_BLE' in out
    assert "build.extra_flags" not in out
    # order: jitter-off flash, then m2_nojitter, then the HEAD reflash; a MapleStory check and port lookup each flash
    i_off, i_run, i_head = (out.index("probe-nojitter"), out.index("--probes m2_nojitter"),
                            out.index("--output-dir $REPO/firmware/build $REPO"))
    assert i_off < i_run < i_head
    assert out.count('PORT=$("$CLI" board list --format json') == 2 and out.count(probe.MAPLE_CHECK) == 2


def test_run_sheet_states_its_preconditions(capsys):
    # A-V1-Ra m4 / Rb m2-m4: the printed sheet is what the operator follows
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    # run from the checkout whose branch drives the board (B4-U3R: with the main folder on wire version 1, a sheet that
    # names it would put the old firmware back); the .venv and the proofs are the main folder's
    assert "  MAIN=/c/Users/Qing_programming/Desktop/helix-claude-clone " in out
    assert "  REPO=$(git rev-parse --show-toplevel) " in out and "  PY=$MAIN/.venv/Scripts/python.exe" in out
    assert "run from the checkout (REPO) whose branch drives the board" in out
    assert "main tree" not in out and "p1a-v1" not in out
    assert "grep -o 'VER = [0-9]*' \"$REPO/firmware/Helix_BLE/protocol.h\"" in out  # shows the version it would flash
    # the board must already run HEAD's firmware, else steps 2e-2g (MapleStory check, PORT lookup, flash) first
    assert "running HEAD's firmware (else do steps 2e-2g first)" in out
    # step 2 only after step 1 exited 0; otherwise stop and report
    assert "Only after step 1 exited 0; on exit 1, 2, 3 or 4 stop and report" in out
    assert out.index("before step 1") < out.index("1. Probes on HEAD's firmware") < out.index("2. M2 with START_JITTER")


def test_run_sheet_says_check_maplestory_by_eye(capsys):
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    assert "Check that MapleStory is closed (no game window, no game on the taskbar)." in out
    assert "ProcessName -match 'maple'" not in out
    # step 1 names the question, an agent's rule for the answer, and exit 2 = refused
    assert "probe.py asks 'Is MapleStory closed? y/n' once" in out and "exit 2 = refused, exit 3 = BLOCKED" in out
    assert "PowerShell MapleStory check" not in out


def test_run_sheet_describes_the_sink_and_how_to_raise_it(capsys):
    # A-LFK-R m5, A-M6live, A-V3: the sink may cover the console; click it at once, or the agent raises it by
    # Get-Process MainWindowHandle (not FindWindow by title)
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    assert f"titled '{listener.SINK_TITLE}', topmost and centred" in out
    assert "reading 'Helix test window / click here once, then don't type'" in out
    assert "may cover part of this console, so click it once as soon as it appears" in out
    assert "Get-Process python, take the MainWindowHandle" in out and "SetForegroundWindow" in out
    # A-FC-R m2, A-final-R M-2.1: the fallback is no licence for an unattended live step
    assert "(unattended runs under H15; no key is ever synthesised)" in out


def test_run_sheet_tees_each_flash_into_data(capsys):
    # A-V3-V: the flash output and its exit code are kept on disk next to the run
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    for name in ("flash-nojitter", "flash-head"):
        f = f"$REPO/data/probe/$RUN.{name}.txt"
        assert f'2>&1 | tee {f}; echo "exit ${{PIPESTATUS[0]}}" | tee -a {f}' in out
    assert out.count("mkdir -p $REPO/data/probe && ") == 2


def test_run_sheet_deletes_the_three_proofs_before_each_flash(capsys):
    # firmware/README.md, "Before every flash": the proofs that allow unattended runs hold for the old firmware only.
    # In the flash's own command, so that it cannot be left out; if the delete fails, nothing is flashed.
    assert probe.main(["--run-sheet"]) == probe.EXIT_OK
    out = capsys.readouterr().out
    rm = "rm -f $MAIN/data/farm/m1.json $MAIN/data/farm/m2.json $MAIN/data/farm/link_loss.json"
    readme = (Path(probe.__file__).parents[3] / "firmware" / "README.md").read_text(encoding="utf-8")
    assert rm in readme.splitlines()
    flashes = [line for line in out.splitlines() if " -u -p " in line]
    assert len(flashes) == 2
    for line in flashes:
        assert f"{rm} && mkdir -p " in line and line.index(rm) < line.index(" -u -p ")
    assert "focus_check" in out  # who writes them again


# ---- piece 3: raw plans through the InputLayer -------------------------------------------------------------

def test_raw_plan_refuses_an_invalid_schedule_and_logs_no_samples():
    with pytest.raises(ValueError):
        probe.raw_plan("open", (Step(0, Key.E),))  # the last mask must be 0
    plan = probe.raw_plan("e_burst", probe.M6_STEPS)
    assert len(plan.steps) == 16 and plan.samples == ()


# ---- piece 3: M5 (3 s arrow hold) --------------------------------------------------------------------------

def test_m5_holds_each_arrow_3_s_and_reports_repeats_and_their_spacing(tmp_path, clock):
    rig = Rig(clock, link_kw={"repeat": (500 * MS, 33 * MS)})
    code, _ = _run(tmp_path, clock, probes=("m5",), rig=rig)
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "m5" / "commands.jsonl")
    assert len(rows) == probe.M5_N and {r["action"] for r in rows} == {"arrow_hold"}
    assert all(r["status"] == "OK" and r["reaction_ms"] >= 110 for r in rows)  # analyze's windows apply
    held = [r["steps"][0][1] for r in rows]
    assert all(r["steps"] == [[0, r["steps"][0][1]], [30_000, 0]] for r in rows)
    assert all(held.count(int(k)) == probe.M5_N // 4 for k in soak.ARROWS)
    rep = _report(tmp_path, "m5")
    # repeats at 500 + 33 k ms while 500 + 33 k < 3000: 76 per hold, 75 spacings each
    assert f"repeat downs per hold: n {probe.M5_N} min 76.000 p50 76.000" in rep
    assert "first repeat after the down: n 8 min 500.000 ms p50 500.000 ms" in rep
    assert "repeat spacing: n 600 min 33.000 ms p50 33.000 ms" in rep
    assert "measured hold (down -> up): n 8 min 3000.000 ms" in rep
    assert "injected events: 0 of " in rep and "[review]" not in rep


def test_m5_reports_no_repeat_and_reviews_an_injected_bit(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m5",), rig=Rig(clock, link_kw={"injected": True}))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m5")
    assert "repeat downs per hold: n 8 min 0.000" in rep and "repeat spacing: n/a n 0" in rep
    assert "[review] m5: injected events: 16 of 16" in rep


# ---- piece 3: M6 (16 zero-delta E steps) -------------------------------------------------------------------

def test_m6_sends_fifty_16_step_zero_delta_e_bursts(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m6",))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "m6" / "commands.jsonl")
    assert len(rows) == probe.M6_N and {r["action"] for r in rows} == {"e_burst"}
    assert all(r["steps"] == [[0, int(Key.E)], [0, 0]] * 8 and r["samples"] == [] for r in rows)
    assert all(r["reaction_ms"] >= 110 for r in rows)
    rep = _report(tmp_path, "m6")
    assert "DONE OK 50, NOTIFY_FAILED 0, other failures 0" in rep
    assert "reports seen on DONE OK commands: 800 of 800 expected" in rep
    assert "silent drops (DONE OK, a report missing): 0" in rep and "[review]" not in rep
    assert "reports seen on other failed commands: n/a n 0" in rep


def test_m6_counts_notify_failed_and_the_input_layer_releases_after_it(tmp_path, clock):
    rig = Rig(clock, link_kw={"fail_plays": {3}, "fail_error": InputError.NOTIFY_FAILED})
    code, rig = _run(tmp_path, clock, probes=("m6",), rig=rig)
    assert code == probe.EXIT_OK  # NOTIFY_FAILED reaches the caller: counted, not a stop
    assert rig.links[0].events[:5] == ["connect", "play", "play", "play", "release_all"]
    rep = _report(tmp_path, "m6")
    assert "DONE OK 49, NOTIFY_FAILED 1, other failures 0" in rep
    assert "reports seen on NOTIFY_FAILED commands: n 1 min 0.000" in rep
    assert "reports seen on other failed commands: n/a n 0" in rep    # NOTIFY_FAILED is not an "other" failure
    assert "silent drops (DONE OK, a report missing): 0" in rep


def test_m6_says_how_many_reports_other_failed_commands_delivered(tmp_path, clock):
    # an ACK_TIMEOUT whose 16 key reports all reached the listener (A-M6 fyi, A-FC-D4)
    rig = Rig(clock, link_kw={"fail_plays": {3}, "fail_error": InputError.ACK_TIMEOUT, "fail_delivers": True})
    _run(tmp_path, clock, probes=("m6",), rig=rig)
    rep = _report(tmp_path, "m6")
    assert "NOTIFY_FAILED 0, other failures 1" in rep
    assert "reports seen on NOTIFY_FAILED commands: n/a n 0" in rep
    assert "reports seen on other failed commands: n 1 min 16.000" in rep


def test_m6_silent_drop_stops_probe_py(tmp_path, clock, monkeypatch, capsys):
    monkeypatch.setattr(probe, "PROBES", {"m6": probe.PROBES["m6"], "two": _dummy("two")})
    code, rig = _run(tmp_path, clock, probes=("m6", "two"), rig=Rig(clock, link_kw={"drop_keys": {5}}))
    assert code == probe.EXIT_STOP and len(rig.links) == 1
    rep = _report(tmp_path, "m6")
    assert "silent drops (DONE OK, a report missing): 1 (seq 0)" in rep
    assert "[review] m6: silent drop" in rep
    err = capsys.readouterr().err
    assert "silent drop" in err and "not run: two" in err


def test_m6_a_silent_listener_stops_too(tmp_path, clock):
    rig = Rig(clock, link_kw={"drop_keys": set(range(16 * probe.M6_N))})
    code, _ = _run(tmp_path, clock, probes=("m6",), rig=rig)
    assert code == probe.EXIT_STOP
    assert "unmeasured (listener silent from seq 0): 50" in _report(tmp_path, "m6")


# ---- piece 3: M8 (tick_ms granularity) ---------------------------------------------------------------------

def _ticks(step_ms):
    return lambda qpc: int(math.floor(qpc / MS / step_ms) * step_ms)


def test_m8_confirms_a_tick_granularity_of_10_to_16_ms(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m8",), rig=Rig(clock, link_kw={"tick": _ticks(15.625)}))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "m8" / "commands.jsonl")
    assert len(rows) == probe.M8_N and {r["action"] for r in rows} == {"tap"}
    rep = _report(tmp_path, "m8")
    assert "M8 tick_ms granularity: CONFIRMED" in rep and "nonzero tick steps between events" in rep
    assert "[review]" not in rep


def test_m8_reviews_a_granularity_above_the_upper_bound(tmp_path, clock):
    # A-V1-Rb m1: ~20 ms ticks are past 16 ms + the 1 ms tolerance for whole-ms ticks
    code, _ = _run(tmp_path, clock, probes=("m8",), rig=Rig(clock, link_kw={"tick": _ticks(20)}))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m8")
    est = float(re.search(r"M8 tick_ms granularity: NOT CONFIRMED ~([\d.]+) ms", rep).group(1))
    assert 17 < est < 21 and "[review] m8: tick_ms granularity" in rep


def test_m8_reviews_a_granularity_outside_10_to_16_ms(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m8",), rig=Rig(clock, link_kw={"tick": _ticks(1)}))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m8")
    assert "M8 tick_ms granularity: NOT CONFIRMED" in rep and "[review] m8: tick_ms granularity" in rep


def _lagged_ticks(step_ms, max_lag_ticks, seed=7):
    """tick_ms on a `step_ms` grid that trails each event by a random 0..max_lag_ticks ticks: BLE-HID input live
    (A-M8: tick_ms trails the hook's qpc_ns by ~2 ticks, so tick_ms - qpc_ns spans ~2 ticks, not 1)."""
    rng = random.Random(seed)
    return lambda qpc: int(math.floor((qpc / MS - rng.uniform(0, max_lag_ticks * step_ms)) / step_ms) * step_ms)


def test_m8_confirms_the_granularity_through_up_to_two_ticks_of_arrival_lag(tmp_path, clock):
    # the live V1 try-3 failure: 15.625 ms ticks, p99 - p1 of tick_ms - qpc_ns read ~27 ms (A-M8)
    code, _ = _run(tmp_path, clock, probes=("m8",), rig=Rig(clock, link_kw={"tick": _lagged_ticks(15.625, 2)}))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m8")
    est = float(re.search(r"M8 tick_ms granularity: CONFIRMED ~([\d.]+) ms", rep).group(1))
    assert 15.5 < est < 15.75 and "[review]" not in rep


def test_m8_a_tick_that_never_advances_is_n_a_and_reviewed(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("m8",))  # the rig's default tick_ms is 0 for every event
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "m8")
    assert "M8 tick_ms granularity: n/a" in rep and "[review] m8: tick_ms granularity: n/a" in rep
    assert "CONFIRMED" not in rep


def _n_offset_ticks(n, step_ms=15.625):
    """Event k's tick_ms is min(k, n) whole steps of 15.625 ms: exactly n distinct nonzero offsets from the first."""
    calls = []

    def tick(qpc):
        calls.append(qpc)
        return int(min(len(calls) - 1, n) * step_ms)
    return tick


@pytest.mark.parametrize("n, verdict", [(9, "n/a (tick_ms showed fewer than 10 distinct offsets"), (10, "CONFIRMED")])
def test_m8_is_n_a_below_10_distinct_tick_offsets(tmp_path, clock, n, verdict):
    # A-M8fix-R m1 / A-FC-D2: with 3-9 offsets the fit gave false CONFIRMED and 2x reads; 10 is enough
    code, _ = _run(tmp_path, clock, probes=("m8",), rig=Rig(clock, link_kw={"tick": _n_offset_ticks(n)}))
    assert code == probe.EXIT_OK
    assert f"M8 tick_ms granularity: {verdict}" in _report(tmp_path, "m8")


# ---- piece 4: release-all probes (a second thread) ---------------------------------------------------------

class ReleaseLink(ProbeLink):
    """A BleLink for the release-all probes. play() stamps its send, runs the `_before_write` hook the probe set on
    this instance (P4's m4 seam, as BleLink._play awaits it before the write) and then, as a board holding the keys,
    waits for the second thread's release_all(): the schedule's transitions before the release call are logged;
    the release lifts every key still down at its done_ns + `up_shift_ns` (unless `lift` is False) and the play
    ends Failure(ABORTED). `reorder`: the PLAY reaches the board after the RELEASE_ALL, so its whole schedule plays
    from the release's done_ns + 50 ms and the play ends Success. release_all() is done 4 ms after its call.

    One reason at a time for release_ordering_report (each leaves the others clean): `play_ok` the play ends Success
    with nothing else wrong; `release_fail` release_all() returns that InputError; `late_down_ns` an extra short E
    tap at done_ns + that (past done_ns + CI + 5 ms); `up_shift_ns` 600 ms = a 600 ms E hold; `lift` False = E left
    down. `reorder_aborted`: the realistic reorder, the schedule plays 50 ms after done_ns but the PC marked the
    play ABORTED on the RELEASE_ALL's DONE (P4's abort rules)."""

    def __init__(self, clock, keys, reorder=False, lift=True, up_shift_ns=-1 * MS, play_ok=False, release_fail=None,
                 late_down_ns=None, reorder_aborted=False, **kw):
        super().__init__(clock, keys, **kw)
        self.reorder = reorder
        self.play_ok = play_ok
        self.release_fail = release_fail
        self.late_down_ns = late_down_ns
        self.reorder_aborted = reorder_aborted
        self.lift = lift
        self.up_shift_ns = up_shift_ns
        self.released = threading.Event()
        self.release_call_ns = self.release_done_ns = None
        self.release_threads = []

    async def _before_write(self, seq):
        pass

    def play(self, steps):
        self.plays += 1
        assert self.plays <= self.MAX_PLAYS, "runaway probe loop"
        self.events.append("play")
        self.released.clear()
        sent = self.clock.clock()
        asyncio.run(self._before_write(self.plays))
        assert self.released.wait(10), "no release_all() from the second thread"
        rel, done = self.release_call_ns, self.release_done_ns
        trans = [(t * 100_000, VK_BY_KEY[k], d) for t, k, d in transitions(steps)]
        if self.reorder or self.reorder_aborted:
            rows = [self._key(done + 50 * MS + t, vk, d) for t, vk, d in trans]
        else:
            rows = [self._key(sent + MS + t, vk, d) for t, vk, d in trans if sent + MS + t < rel]
            held = [vk for vk in dict.fromkeys(r["vk"] for r in rows)
                    if [r["down"] for r in rows if r["vk"] == vk][-1]]
            if self.lift:
                rows += [self._key(done + self.up_shift_ns, vk, False) for vk in held]
            if self.late_down_ns is not None:
                e = VK_BY_KEY[Key.E]
                rows += [self._key(done + self.late_down_ns, e, True),
                         self._key(done + self.late_down_ns + 2 * MS, e, False)]
        self.keys.extend(rows)
        self.clock.now = max([self.clock.now] + [r["qpc_ns"] for r in rows]) + 20 * MS
        if not self.reorder and not self.play_ok:
            return Failure(InputError.ABORTED)
        return Success(SendReport(seq=self.plays, sent_ns=sent, written_ns=sent + 1_000, accepted_ns=sent + 2_000,
                                  done_ns=self.clock.clock(), accepted=Accepted(self.plays, 0),
                                  done=Done(seq=self.plays, status=0, fail_step=None, rc=0, t0_us=0, late_us=())))

    def release_all(self):
        self.events.append("release_all")
        self.release_threads.append(threading.current_thread().name)
        self.release_call_ns = self.clock.clock()
        self.release_done_ns = self.release_call_ns + 4 * MS
        self.released.set()
        if self.release_fail is not None:
            return Failure(self.release_fail)
        return Success(SendReport(seq=0, sent_ns=self.release_call_ns, written_ns=self.release_call_ns + 1_000,
                                  accepted_ns=None, done_ns=self.release_done_ns, accepted=None,
                                  done=Done(seq=0, status=0, fail_step=None, rc=0, t0_us=0, late_us=())))


class ReleaseRig(Rig):
    def new_link(self):
        self._keys = []
        link = ReleaseLink(self.clock, self._keys, **self.link_kw)
        self.links.append(link)
        return link


def _releases(tmp_path, name):
    return _rows(tmp_path / "run" / name / probe.RELEASES_FILE)


def test_release_mid_hold_walks_right_and_chords_right_e_with_a_release_from_a_second_thread(tmp_path, clock):
    code, rig = _run(tmp_path, clock, probes=("release_mid_hold",), rig=ReleaseRig(clock))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "release_mid_hold" / "commands.jsonl")
    n = probe.RELEASE_MID_N
    assert [r["action"] for r in rows] == ["walk"] * n + ["chord_hold"] * n
    assert all(r["intended_ms"] == 3000.0 for r in rows[:n]) and all(r["error"] == "ABORTED" for r in rows)
    rel = _releases(tmp_path, "release_mid_hold")
    assert [r["seq"] for r in rel] == list(range(2 * n)) and all(r["release_status"] == "OK" for r in rel)
    delays = [(r["release_call_ns"] - r["write_ns"]) / MS for r in rel]
    assert all(500 <= d <= 2500.01 for d in delays) and len(set(round(d) for d in delays)) > 10
    # every release_all() ran on the second thread, none on the probe's (no abort path either)
    assert len(rig.links[0].release_threads) == 2 * n and "MainThread" not in rig.links[0].release_threads
    rep = _report(tmp_path, "release_mid_hold")
    assert f"walk: {n} trials, play ABORTED {n}, release_all OK {n}, keys left down 0, no up after the call 0" in rep
    assert f"chord_hold: {n} trials, play ABORTED {n}" in rep
    # release call -> last up of a held key: done (call + 4 ms) - 1 ms = 3 ms (+1 us: the fake clock's read)
    assert "walk release_all() -> all keys up: n 20 min 3.001 ms p50 3.001 ms p99 3.001 ms max 3.001 ms" in rep
    assert "chord_hold release_all() -> all keys up: n 20 min 3.001 ms" in rep
    assert "[review]" not in rep


def test_release_mid_hold_chord_holds_right_and_e_together():
    plan = probe.raw_plan("chord_hold", probe.RELEASE_CHORD_STEPS)
    assert [(t, k, d) for t, k, d in transitions(plan.steps)] == [
        (0, Key.RIGHT, True), (0, Key.E, True), (30_000, Key.E, False), (30_000, Key.RIGHT, False)]


def test_release_mid_hold_reviews_a_key_left_down_but_does_not_stop(tmp_path, clock):
    code, _ = _run(tmp_path, clock, probes=("release_mid_hold",), rig=ReleaseRig(clock, link_kw={"lift": False}))
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "release_mid_hold")
    assert "keys left down 20, no up after the call 20" in rep
    assert "[review] release_mid_hold: walk: " in rep and "[review] release_mid_hold: chord_hold: " in rep


def test_release_ordering_e_holds_released_by_a_second_thread_within_20_ms(tmp_path, clock):
    code, rig = _run(tmp_path, clock, probes=("release_ordering",), rig=ReleaseRig(clock))
    assert code == probe.EXIT_OK
    rows = _rows(tmp_path / "run" / "release_ordering" / "commands.jsonl")
    n = probe.RELEASE_ORDER_N
    assert len(rows) == n and {r["action"] for r in rows} == {"e_hold"}
    assert all(r["error"] == "ABORTED" and r["stimulus_ns"] is not None for r in rows)
    rel = _releases(tmp_path, "release_ordering")
    delays = [(r["release_call_ns"] - r["write_ns"]) / MS for r in rel]
    assert len(rel) == n and all(0 <= d <= 20.01 for d in delays)
    assert "MainThread" not in rig.links[0].release_threads
    rep = _report(tmp_path, "release_ordering")
    assert f"play ABORTED {n} of {n}" in rep and f"release_all OK {n} of {n}" in rep
    # a trial released before the E-down (delay < 1 ms on the fake) has no E event at all
    assert "E-up - release done_ns: n " in rep and " min -1.000 ms p50 -1.000 ms p99 -1.000 ms max -1.000 ms" in rep
    assert "key-downs past done_ns + CI + 5 ms: 0" in rep and "E holds >= 500 ms: 0" in rep
    assert "release-all ordering: as expected in 50 of 50" in rep and "[review]" not in rep


def test_release_ordering_a_reordered_play_stops_with_a_review_item(tmp_path, clock, monkeypatch, capsys):
    monkeypatch.setattr(probe, "PROBES", {"release_ordering": probe.PROBES["release_ordering"], "two": _dummy("two")})
    rig = ReleaseRig(clock, link_kw={"reorder": True})
    code, _ = _run(tmp_path, clock, probes=("release_ordering", "two"), rig=rig)
    assert code == probe.EXIT_STOP and len(rig.links) == 1
    rep = _report(tmp_path, "release_ordering")
    assert "play ABORTED 0 of 50 (other: OK 50)" in rep
    assert "key-downs past done_ns + CI + 5 ms: 50" in rep and "E holds >= 500 ms: 50" in rep
    assert "[review] release_ordering: the writes can reorder" in rep and "P4's abort rules" in rep
    err = capsys.readouterr().err
    assert "not run: two" in err


def _ordering_outcomes(rep):
    """The reasons on the report's 'other outcomes:' line, as {reason: trials}."""
    tail = [ln for ln in rep.splitlines() if ln.startswith("release-all ordering:")][0].partition("other outcomes: ")[2]
    return {k: int(v) for k, v in re.findall(r"(.+?) (\d+)(?:, |$)", tail)}


@pytest.mark.parametrize("reason, link_kw", [
    ("play OK", {"play_ok": True}),
    ("release_all not OK", {"release_fail": InputError.WRITE_FAILED}),
    ("key-down past the margin", {"late_down_ns": 50 * MS}),
    ("E hold >= 500 ms", {"up_shift_ns": 600 * MS}),
    ("E left down", {"lift": False}),
], ids=["play-not-aborted", "release-all-failed", "late-key-down", "long-e-hold", "e-left-down"])
def test_release_ordering_stops_for_each_reason_alone(tmp_path, clock, reason, link_kw):
    # A-V1-Rb I1: plan V1 "any other outcome ... stop"; each per-trial reason, the others clean, must stop on its own
    code, _ = _run(tmp_path, clock, probes=("release_ordering",), rig=ReleaseRig(clock, link_kw=link_kw))
    rep = _report(tmp_path, "release_ordering")
    kinds = _ordering_outcomes(rep)
    assert kinds.keys() == {reason} and 0 < kinds[reason] <= probe.RELEASE_ORDER_N
    assert code == probe.EXIT_STOP
    assert "[review] release_ordering: the writes can reorder" in rep and f"{reason} {kinds[reason]}" in rep


def test_release_ordering_stops_on_the_realistic_reorder_that_the_pc_marked_aborted(tmp_path, clock):
    # P4's abort rules: the PC ends the play ABORTED on the RELEASE_ALL's DONE, the board still plays the 1 s E hold
    # 50 ms after done_ns: play ABORTED and release OK, so only the key-down and the hold betray it (A-V1-Rb I1)
    rig = ReleaseRig(clock, link_kw={"reorder_aborted": True})
    code, _ = _run(tmp_path, clock, probes=("release_ordering",), rig=rig)
    rep = _report(tmp_path, "release_ordering")
    n = probe.RELEASE_ORDER_N
    assert f"play ABORTED {n} of {n}" in rep and f"release_all OK {n} of {n}" in rep
    assert _ordering_outcomes(rep) == {"key-down past the margin": n, "E hold >= 500 ms": n}
    assert code == probe.EXIT_STOP and "[review] release_ordering: the writes can reorder" in rep


def test_release_ordering_an_e_up_late_past_done_ns_is_reported_not_gated(tmp_path, clock):
    # E-up 30 ms after done_ns (PC-side path skew): reported only; the E hold is still far below 500 ms
    rig = ReleaseRig(clock, link_kw={"up_shift_ns": 30 * MS})
    code, _ = _run(tmp_path, clock, probes=("release_ordering",), rig=rig)
    assert code == probe.EXIT_OK
    rep = _report(tmp_path, "release_ordering")
    assert " min 30.000 ms p50 30.000 ms p99 30.000 ms max 30.000 ms (reported, not gated" in rep
    assert "[review]" not in rep


def test_release_probe_focus_lost_aborts_without_a_second_thread_release(tmp_path, clock):
    rig = ReleaseRig(clock, sink_kw={"away_from_check": 2})
    code, _ = _run(tmp_path, clock, probes=("release_ordering",), rig=rig)
    assert code == probe.EXIT_ABORT
    # only the abort path's release_all (on the probe's thread); the second thread never released
    assert rig.links[0].release_threads == ["MainThread"] and rig.links[0].plays == 0
    path = tmp_path / "run" / "release_ordering" / probe.RELEASES_FILE
    assert not path.exists() or _rows(path) == []
    assert [t for t in threading.enumerate() if t.name == probe.RELEASE_THREAD] == []


def test_release_trial_on_a_real_ble_link_aborts_a_written_play(tmp_path):
    # P4's seam on a real BleLink (test_link's FakeBoard answers as F5): the hook runs before the PLAY write, the
    # second thread's release_all() covers the written PLAY, the board's DONE 3 ends it ABORTED.
    from types import SimpleNamespace
    from test_link import FakeBoard, connected_link
    from src.input.protocol import OP_PLAY
    board = FakeBoard()
    lk = connected_link(board)
    try:
        ctx = SimpleNamespace(link=lk, run_dir=tmp_path)
        row = {"seq": 7, "action": "e_hold"}
        out = probe.release_trial(ctx, lambda: soak.CommandOutcome(row, lk.play(probe.RELEASE_ORDER_STEPS), None),
                                  0.01, lk.release_all)
        assert out.result.failure() == InputError.ABORTED and len(board.ops(OP_PLAY)) == 1
        (rel,) = _rows(tmp_path / probe.RELEASES_FILE)
        assert rel["seq"] == 7 and rel["release_status"] == "OK"
        assert rel["write_ns"] + 10 * MS <= rel["release_call_ns"] < rel["release_done_ns"]
    finally:
        lk.close()

# ---- --link-debug (A-M6diag) --------------------------------------------------------------------------

def _logging_dummy(name):
    """A probe that logs one DEBUG and one WARNING record on the link logger between two taps."""
    def commands(ctx):
        ctx.issue(soak.Command("tap", (Key.E,)))
        logging.getLogger(soak.LINK_LOGGER).debug("rx from %s", name)
        logging.getLogger(soak.LINK_LOGGER).warning("warn from %s", name)
        ctx.issue(soak.Command("tap", (Key.E,)))
    return probe.Probe(name, commands, lambda run_dir: probe.ProbeReport([f"{name} ran"]))


def test_link_debug_is_off_by_default_and_parsed():
    assert probe.config_from_args(probe.parse_args([])).link_debug is False
    assert probe.config_from_args(probe.parse_args(["--link-debug", "--probes", "m6"])).link_debug is True


@pytest.mark.parametrize("on", [False, True])
def test_link_debug_writes_each_probes_debug_records_to_its_own_file(tmp_path, clock, monkeypatch, on):
    monkeypatch.setattr(probe, "PROBES", {"one": _logging_dummy("one"), "two": _logging_dummy("two")})
    logger = logging.getLogger(soak.LINK_LOGGER)
    level, handlers = logger.level, list(logger.handlers)
    cfg = dataclasses.replace(_cfg(tmp_path, ("one", "two")), link_debug=on)
    rig = Rig(clock)
    assert probe.run_probes(cfg, rig.new_link, rig.start_sink) == probe.EXIT_OK
    for name, other in (("one", "two"), ("two", "one")):
        run_dir = cfg.out / name
        link_log = (run_dir / soak.LINK_LOG_FILE).read_text(encoding="utf-8")
        assert f"warn from {name}" in link_log and "rx from" not in link_log  # link.log stays WARNING (C5)
        debug = run_dir / probe.LINK_DEBUG_FILE
        assert debug.exists() == on
        if on:
            lines = debug.read_text(encoding="utf-8").splitlines()
            assert any(line.endswith(f"DEBUG rx from {name}") for line in lines)
            assert any(line.endswith(f"WARNING warn from {name}") for line in lines)
            assert not any(other in line for line in lines)
            assert all(int(line.split()[1]) > 0 for line in lines)  # perf_ns stamped, link.log's format
    assert logger.level == level and logger.handlers == handlers


# ---- the probes that are run by name only (B4 U6) -----------------------------------------------------------

ALL_VKS = frozenset(VK_BY_KEY.values())


def test_by_name_probes_are_not_in_the_default_run_and_may_be_combined(monkeypatch, capsys):
    assert probe.BY_NAME_ONLY == ("keys", "link_loss_hold")
    assert not set(probe.BY_NAME_ONLY) & set(probe.default_probes())
    ran = []
    monkeypatch.setattr(probe, "run_probes", lambda cfg, *a: ran.append(cfg.probes) or probe.EXIT_OK)
    assert probe.main(["--probes", "keys,delivery,link_loss_hold"]) == probe.EXIT_OK
    assert ran == [("keys", "delivery", "link_loss_hold")]
    with pytest.raises(SystemExit):
        probe.parse_args(["--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "by name only: keys" in text and "link_loss_hold" in text


def test_each_probe_blocks_its_own_keys(tmp_path, clock, two_dummies, monkeypatch):
    monkeypatch.setattr(probe, "PROBES", {**two_dummies, "all": dataclasses.replace(two_dummies["one"], name="all",
                                                                                    block_vks=ALL_VKS)})
    code, rig = _run(tmp_path, clock, probes=("one", "all", "two"))
    assert code == probe.EXIT_OK
    assert rig.blocked == [listener.BOT_VKS, ALL_VKS, listener.BOT_VKS]


def test_only_the_two_new_probes_change_what_is_blocked():
    changed = {n: p.block_vks for n, p in probe.PROBES.items() if p.block_vks != listener.BOT_VKS}
    assert changed == {"keys": ALL_VKS, "link_loss_hold": frozenset()}


def test_start_sink_hands_the_blocked_keys_to_the_listener(monkeypatch):
    seen = []
    monkeypatch.setattr(listener, "start", lambda run_dir, **kw: seen.append((run_dir, kw)))
    probe._start_sink(Path("d"), frozenset({0x41}))
    assert seen == [(Path("d"), {"block_vks": frozenset({0x41})})]


@pytest.mark.parametrize("blocks", [True, False])
def test_a_probe_that_blocks_no_key_says_so_before_the_start_wait(tmp_path, clock, two_dummies, monkeypatch, capsys,
                                                                  blocks):
    if not blocks:
        monkeypatch.setitem(probe.PROBES, "one", dataclasses.replace(two_dummies["one"], block_vks=frozenset()))
    code, _ = _run(tmp_path, clock, probes=("one",), rig=Rig(clock, sink_kw={"click": False}))
    assert code == probe.EXIT_BLOCKED
    lines = capsys.readouterr().err.splitlines()  # the stream of wait_for_click's prompt, so the order is kept
    said = [i for i, line in enumerate(lines) if line == "This probe blocks no key."]
    prompt = next(i for i, line in enumerate(lines) if line.startswith(">>> CLICK the window"))
    assert (len(said) == 0) if blocks else (len(said) == 1 and said[0] < prompt)


# ---- keys: every key arrives as its Windows code

def _keys_run(tmp_path, clock):
    code, rig = _run(tmp_path, clock, probes=("keys",))
    assert code == probe.EXIT_OK
    return tmp_path / "run" / "keys", rig


def test_keys_issues_every_key_exactly_twice_and_passes_on_a_perfect_board(tmp_path, clock, capsys):
    run_dir, rig = _keys_run(tmp_path, clock)
    rows = _rows(run_dir / "commands.jsonl")
    assert all(r["action"] == "tap" and r["error"] is None for r in rows)
    assert [Key(r["steps"][0][1]) for r in rows] == [k for k in Key for _ in range(2)]
    assert len(rows) == 150 and rig.blocked == [ALL_VKS]
    rep = _report(tmp_path, "keys")
    assert [line for line in rep.splitlines() if line.startswith("keys probe: ")] == [
        "keys probe: PASS (150 of 150 taps gave one down and one up of their own code, no other code came)"]
    assert "[review]" not in rep and "keys probe: PASS" in capsys.readouterr().out


def _tamper(run_dir, change):
    """Rewrites the closed keys.jsonl: `change` gets the two rows of Q's second tap and returns what takes their place."""
    keys = _rows(run_dir / "keys.jsonl")
    q = [i for i, e in enumerate(keys) if e["vk"] == VK_BY_KEY[Key.Q]][2:4]
    keys[q[0]:q[1] + 1] = change(*[keys[i] for i in q])
    write_jsonl(run_dir / "keys.jsonl", keys)


@pytest.mark.parametrize("change, seen", [
    (lambda d, u: [d | {"vk": 0x41}, u | {"vk": 0x41}], "0x41 down, 0x41 up"),
    (lambda d, u: [d], "0x51 down"),
    (lambda d, u: [], "nothing"),
    (lambda d, u: [d, d | {"vk": 0x07}, u | {"vk": 0x07}, u], "0x51 down, 0x07 down, 0x07 up, 0x51 up"),
    (lambda d, u: [d, u, d | {"qpc_ns": u["qpc_ns"] + 1}, u | {"qpc_ns": u["qpc_ns"] + 2}],
     "0x51 down, 0x51 up, 0x51 down, 0x51 up"),
], ids=["wrong_code", "missing_up", "nothing", "extra_code", "twice"])
def test_keys_report_fails_and_names_the_key_with_the_expected_and_the_seen_code(tmp_path, clock, change, seen):
    run_dir, _ = _keys_run(tmp_path, clock)
    _tamper(run_dir, change)
    rep = probe.keys_report(run_dir)
    assert [line for line in rep.lines if line.startswith("Q ")] == [
        f"Q (tap 2): expected 0x51 down, 0x51 up; seen {seen}"]
    assert "keys probe: FAIL (1 of 150 taps wrong: Q)" in rep.lines
    assert rep.review == ["keys probe: 1 of 150 taps wrong: Q"]


def test_keys_report_ignores_the_repeats_of_a_long_press(tmp_path, clock):
    run_dir, _ = _keys_run(tmp_path, clock)
    _tamper(run_dir, lambda d, u: [d, d | {"repeat": True}, u])
    assert probe.keys_report(run_dir).review == []


def test_keys_report_fails_on_a_code_before_the_first_tap(tmp_path, clock):
    run_dir, _ = _keys_run(tmp_path, clock)
    keys = _rows(run_dir / "keys.jsonl")
    connected = _session(run_dir)["connected_ns"]
    write_jsonl(run_dir / "keys.jsonl", [keys[0] | {"vk": 0x07, "qpc_ns": connected + 1}] + keys)
    rep = probe.keys_report(run_dir)
    assert "keys probe: FAIL (before the first tap: 0x07 down)" in rep.lines and rep.review


def test_keys_report_names_every_key_when_the_listener_heard_nothing(tmp_path, clock):
    run_dir, _ = _keys_run(tmp_path, clock)
    write_jsonl(run_dir / "keys.jsonl", [])
    rep = probe.keys_report(run_dir)
    assert sum(line.endswith("seen nothing") for line in rep.lines) == 150
    assert any(line.startswith("keys probe: FAIL (150 of 150 taps wrong: LEFT, RIGHT, ") for line in rep.lines)


def test_keys_report_fails_on_a_tap_the_board_did_not_finish(tmp_path, clock):
    rig = Rig(clock, link_kw={"fail_plays": (3,), "fail_error": InputError.NOTIFY_FAILED, "fail_delivers": True})
    code, _ = _run(tmp_path, clock, probes=("keys",), rig=rig)
    assert code == probe.EXIT_OK
    assert "RIGHT (tap 1): expected 0x27 down, 0x27 up; seen 0x27 down, 0x27 up; the command ended NOTIFY_FAILED" in (
        _report(tmp_path, "keys").splitlines())


# ---- a lost link: only link_loss_hold goes on

@pytest.mark.parametrize("error, link_loss_ok, aborts", [
    (InputError.LINK_LOST, False, True), (InputError.NOT_CONNECTED, False, True),
    (InputError.LINK_LOST, True, False), (InputError.NOT_CONNECTED, True, True)])
def test_a_lost_link_still_ends_every_other_probe(tmp_path, clock, monkeypatch, error, link_loss_ok, aborts):
    outcomes = []
    kw = {"link_loss_ok": True} if link_loss_ok else {}

    def commands(ctx):
        outcomes.append(probe.play_raw(ctx, probe.raw_plan("e", (Step(0, Key.E), Step(10, Key(0)))), **kw))
    monkeypatch.setattr(probe, "PROBES", {"one": dataclasses.replace(_dummy("one"), commands=commands)})
    code, _ = _run(tmp_path, clock, probes=("one",),
                   rig=Rig(clock, link_kw={"fail_plays": (1,), "fail_error": error}))
    assert code == (soak.EXIT_ABORT if aborts else probe.EXIT_OK)
    assert [o.result for o in outcomes] == ([] if aborts else [Failure(error)])


def test_only_link_loss_hold_accepts_a_lost_link():
    tree = ast.parse(Path(probe.__file__).read_text(encoding="utf-8"))
    users = [f.name for f in tree.body if isinstance(f, ast.FunctionDef) for n in ast.walk(f)
             if isinstance(n, ast.keyword) and n.arg == "link_loss_ok" and isinstance(n.value, ast.Constant)]
    assert users == ["hold_trial"]


# ---- link_loss_hold: does Windows lift a key that is down when the board vanishes?

LOST_MS, RESET_MS = 1400, 2500  # after esptool's start, as in the old resets (spec 2.7)
OS_LIFTS = {Key.ALT: 1450, Key.RIGHT: 1500}


class HoldLink(ProbeLink):
    """A BleLink, a board and the listener for `link_loss_hold`; key events go into the probe's keys.jsonl while it
    runs, as the real listener writes them. The hold: both downs, then play() waits for the second thread's
    `reset()` (the fake of `faults.reset_board`), which plans the ups Windows gives, and returns LINK_LOST. An up is in
    the file only once the fake clock has reached it (`pass_time`, which HoldRig calls after each sleep).

    `trials[i]` changes hold i (the last one counts for all later ones, the default is a Windows that lifts both):
    `ups` = {key: ms after esptool's start, or None: never}; `silent` = no event reaches the listener; `ends` = the hold
    plays to its end before a reset (DONE OK); `no_reset_line` = esptool prints no reset line.
    `release_lifts` / `tap_lifts`: what a repair does; `connect_fails` = the 1-based connects that fail."""

    def __init__(self, clock, keys, trials=(), release_lifts=True, tap_lifts=True, connect_fails=(), **kw):
        super().__init__(clock, keys, **kw)
        self.trials = [{"ups": OS_LIFTS, **t} for t in (trials or [{}])]
        self.release_lifts, self.tap_lifts = release_lifts, tap_lifts
        self.connect_fails = set(connect_fails)
        self.keys_path = None
        self.down = set()
        self.planned = []  # (qpc_ns, key) of the ups still to come
        self.holds = self.connects = 0
        self.launch_ns = 0
        self.was_reset = threading.Event()
        self.reset_ports = []

    def log(self, qpc, key, down):
        repeat = down and key in self.down
        (self.down.add if down else self.down.discard)(key)
        with open(self.keys_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(self._key(qpc, VK_BY_KEY[key], down, repeat)) + "\n")

    def pass_time(self):
        for qpc, key in sorted(p for p in self.planned if p[0] <= self.clock.now):
            self.planned.remove((qpc, key))
            if key in self.down:
                self.log(qpc, key, False)

    def connect(self, timeout_s=30.0):
        self.connects += 1
        if self.connects in self.connect_fails:
            self.events.append("connect failed")
            return Failure("board not found")
        return super().connect(timeout_s)

    def play(self, steps):
        if not self.connected:
            return Failure(InputError.NOT_CONNECTED)
        if tuple(steps) != probe.HOLD_STEPS:
            key = Key(steps[0].mask)
            self.events.append(f"tap {key_name(key)}")
            now = self.clock.clock()
            self.log(now, key, True)
            if self.tap_lifts:
                self.log(now + 100 * MS, key, False)
            self.clock.now += 200 * MS
            return Success(SendReport(seq=1, sent_ns=now, written_ns=now, accepted_ns=now, done_ns=self.clock.clock(),
                                      accepted=Accepted(1, 0),
                                      done=Done(seq=1, status=0, fail_step=None, rc=0, t0_us=0, late_us=())))
        self.events.append("hold")
        trial = self.trials[min(self.holds, len(self.trials) - 1)]
        self.holds += 1
        self.was_reset.clear()
        sent = self.clock.clock()
        if not trial.get("silent"):
            self.log(sent + MS, Key.ALT, True)
            self.log(sent + 2 * MS, Key.RIGHT, True)
        if trial.get("silent") or trial.get("ends"):
            if trial.get("ends"):
                self.log(sent + 3 * MS, Key.RIGHT, False)
                self.log(sent + 4 * MS, Key.ALT, False)
            self.clock.now += 6_000 * MS
            n = self.clock.clock()
            return Success(SendReport(seq=1, sent_ns=sent, written_ns=sent, accepted_ns=sent, done_ns=n,
                                      accepted=Accepted(1, 0),
                                      done=Done(seq=1, status=0, fail_step=None, rc=0, t0_us=0, late_us=())))
        assert self.was_reset.wait(10), "no reset_board() from the second thread"
        self.connected = False
        self.clock.now = max(self.clock.now, self.launch_ns + LOST_MS * MS)
        self.pass_time()
        return Failure(InputError.LINK_LOST)

    def reset(self, stamps=None, *, port=None, on_line=None):
        """`faults.reset_board`, on the probe's second thread while play() waits."""
        self.events.append("reset")
        self.reset_ports.append((threading.current_thread().name, port))
        trial = self.trials[min(self.holds, len(self.trials)) - 1]
        self.launch_ns = stamps.launch_ns = self.clock.clock() + 1_000 * MS
        if not trial.get("no_reset_line"):
            stamps.injected_ns = self.launch_ns + RESET_MS * MS
        self.planned = [(self.launch_ns + ms * MS, key) for key, ms in trial["ups"].items() if ms is not None]
        self.was_reset.set()
        return Failure("no reset line") if trial.get("no_reset_line") else Success(None)

    def release_all(self):
        self.events.append("release_all")
        if not self.connected:
            return Failure(InputError.NOT_CONNECTED)
        if self.release_lifts:
            for key in sorted(self.down):
                self.log(self.clock.clock(), key, False)
        return Success(None)


class HoldRig(Rig):
    def __init__(self, clock, monkeypatch, **link_kw):
        super().__init__(clock, link_kw=link_kw)
        self.lookups = 0
        monkeypatch.setattr(faults, "find_board_port", self._port)
        monkeypatch.setattr(faults, "reset_board", lambda *a, **k: self.links[-1].reset(*a, **k))
        monkeypatch.setattr(probe, "HOLD_POLL_S", 0.002)         # the second thread waits on a real Event
        monkeypatch.setattr(probe, "HOLD_RESET_DELAY_S", 0.002)
        monkeypatch.setattr(probe, "_sleep", self._sleep)

    def _sleep(self, s):
        self.clock.sleep(s)
        self.links[-1].pass_time()

    def _port(self):
        self.lookups += 1
        return Success("COM9")

    def new_link(self):
        self._keys = []
        self.links.append(HoldLink(self.clock, self._keys, **self.link_kw))
        return self.links[-1]

    def start_sink(self, run_dir, block_vks):
        self.links[-1].keys_path = run_dir / "keys.jsonl"
        return super().start_sink(run_dir, block_vks)


def _hold(tmp_path, clock, monkeypatch, **link_kw):
    """(exit code, the link, report lines or [], link_loss.jsonl rows) of one run of the probe."""
    rig = HoldRig(clock, monkeypatch, **link_kw)
    code, _ = _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    run_dir = tmp_path / "run" / "link_loss_hold"
    lines = (run_dir / "report.txt").read_text(encoding="utf-8").splitlines() if (run_dir / "report.txt").exists() else []
    loss = run_dir / "link_loss.jsonl"
    return SimpleNamespace(code=code, rig=rig, link=rig.links[0], lines=lines, loss=_rows(loss) if loss.exists() else [])


def _verdict(lines):
    """The two fixed lines B6b's `focus_check link-loss` reads: the verdict and the line after it."""
    at = [i for i, line in enumerate(lines) if line.startswith("link_loss_hold probe: ")]
    assert len(at) == 1
    return lines[at[0]:at[0] + 2]


def test_link_loss_hold_passes_when_windows_lifts_both_keys_five_times(tmp_path, clock, monkeypatch, capsys):
    r = _hold(tmp_path, clock, monkeypatch)
    assert r.code == probe.EXIT_OK
    assert _verdict(r.lines) == ["link_loss_hold probe: PASS", "slowest up after LINK_LOST: 100 ms"]
    out = capsys.readouterr()
    assert _verdict(out.out.splitlines()) == ["link_loss_hold probe: PASS", "slowest up after LINK_LOST: 100 ms"]
    assert "[review]" not in "\n".join(r.lines) + out.out + out.err
    assert "still down" not in "\n".join(r.lines) + out.out + out.err  # step 7 of the flash session stops on these words
    # one trial: hold, reset, close, connect; nothing connects or releases before Windows had its time
    assert r.link.events == ["connect"] + ["hold", "reset", "close", "connect"] * 5 + ["close"]
    assert r.rig.lookups == 1 and r.link.reset_ports == [("probe-reset", "COM9")] * 5
    assert [row["counted"] for row in r.loss] == [True] * 5 and [row["seq"] for row in r.loss] == list(range(5))
    for row in r.loss:
        assert row["launch_ns"] < row["lost_ns"] < row["injected_ns"] and row["repairs"] == {}


def test_link_loss_hold_swallows_nothing(tmp_path, clock, monkeypatch, capsys):
    r = _hold(tmp_path, clock, monkeypatch)
    assert r.rig.blocked == [frozenset()]  # a swallowed key is never down for Windows, so Windows could not lift it
    assert "This probe blocks no key." in capsys.readouterr().err


def test_link_loss_hold_holds_alt_and_right_for_six_seconds():
    assert [(t, key_name(k), d) for t, k, d in transitions(probe.HOLD_STEPS)] == [
        (0, "ALT", True), (0, "RIGHT", True), (60_000, "RIGHT", False), (60_000, "ALT", False)]
    assert probe.HOLD_RESET_DELAY_S == 1.0 and probe.HOLD_LIFT_WAIT_S == 5.0


@pytest.mark.parametrize("kw, repair, events", [
    ({}, "release_all", ["release_all", "connect", "release_all"]),
    ({"release_lifts": False}, "tap", ["release_all", "connect", "release_all", "tap RIGHT"]),
])
def test_link_loss_hold_a_key_that_stays_down_fails_with_the_repair_that_worked(tmp_path, clock, monkeypatch, capsys,
                                                                                kw, repair, events):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{}, {"ups": {Key.ALT: 1450, Key.RIGHT: None}}, {}], **kw)
    assert r.code == probe.EXIT_OK
    assert _verdict(r.lines) == [
        f"link_loss_hold probe: FAIL (RIGHT stayed down, repair that worked: {repair})",
        "slowest up after LINK_LOST: none"]
    assert f"[review] link_loss_hold: RIGHT stayed down, repair that worked: {repair}" in r.lines
    assert [row["repairs"] for row in r.loss] == [{}, {"RIGHT": repair}, {}, {}, {}]
    second = r.link.events.index("hold", r.link.events.index("hold") + 1)
    assert r.link.events[second:second + 4 + len(events)] == ["hold", "reset", *events, "close", "connect"]
    assert clock.now - r.loss[1]["lost_ns"] > 5_000 * MS
    assert "still down" not in "\n".join(r.lines) + capsys.readouterr().err


def test_link_loss_hold_waits_five_seconds_for_windows_before_it_repairs(tmp_path, clock, monkeypatch):
    seen = []
    lift = probe.lift_held
    monkeypatch.setattr(probe, "lift_held", lambda ctx, down: seen.append(clock.now) or lift(ctx, down))
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}, {}])
    assert 5_000 * MS <= seen[0] - r.loss[0]["lost_ns"] <= 5_100 * MS


def test_link_loss_hold_a_key_nothing_lifts_ends_the_trials_and_says_still_down(tmp_path, clock, monkeypatch, capsys):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}],
              release_lifts=False, tap_lifts=False)
    assert r.code == probe.EXIT_STOP and r.link.holds == 1  # no further reset with a key stuck, no probe after it
    assert _verdict(r.lines)[0].startswith("link_loss_hold probe: FAIL (RIGHT stayed down, repair that worked: none")
    assert _verdict(r.lines)[1] == "slowest up after LINK_LOST: none"
    assert "[review] link_loss_hold: still down: RIGHT" in r.lines
    assert "[review] link_loss_hold: still down: RIGHT" in capsys.readouterr().err.splitlines()
    assert r.link.events.count("tap RIGHT") == 2  # the trial's repair and the clean-up


def test_a_hold_that_ended_before_the_reset_is_not_tested(tmp_path, clock, monkeypatch):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"ends": True}, {}])
    assert _verdict(r.lines)[0] == "link_loss_hold probe: PASS"
    assert [row["counted"] for row in r.loss] == [False] + [True] * 5
    assert r.link.events.count("reset") == 5  # no reset after the hold's end
    assert any("not tested: " in line for line in r.lines)


def test_no_down_seen_is_not_tested(tmp_path, clock, monkeypatch):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"silent": True}])
    assert (tmp_path / "run" / "link_loss_hold" / "keys.jsonl").read_text(encoding="utf-8") == ""
    assert "reset" not in r.link.events
    assert r.link.holds == 4  # the first try and at most 3 repeats
    assert _verdict(r.lines) == ["link_loss_hold probe: FAIL (only 0 of 5 trials tested)",
                                 "slowest up after LINK_LOST: none"]


def test_link_loss_hold_repeats_at_most_three_trials_in_the_whole_probe(tmp_path, clock, monkeypatch):
    bad = {"ends": True}
    r = _hold(tmp_path, clock, monkeypatch, trials=[bad, {}, bad, {}, bad, {}])
    assert _verdict(r.lines)[0] == "link_loss_hold probe: PASS" and r.link.holds == 8
    r = _hold(tmp_path / "2", clock, monkeypatch, trials=[bad, {}, bad, {}, bad, {}, bad, {}])
    assert _verdict(r.lines)[0] == "link_loss_hold probe: FAIL (only 3 of 5 trials tested)" and r.link.holds == 7


def test_a_reset_without_its_line_is_not_tested_and_its_repair_still_fails_the_probe(tmp_path, clock, monkeypatch):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"no_reset_line": True}, {}])
    assert _verdict(r.lines)[0] == "link_loss_hold probe: PASS" and r.loss[0]["reset"] == "no reset line"
    r = _hold(tmp_path / "2", clock, monkeypatch,
              trials=[{"no_reset_line": True, "ups": {Key.ALT: 1450, Key.RIGHT: None}}, {}])
    assert [row["counted"] for row in r.loss] == [False] + [True] * 5
    assert _verdict(r.lines)[0] == ("link_loss_hold probe: FAIL (RIGHT stayed down, repair that worked: release_all, "
                                    "in a try that tested nothing)")


def test_an_up_after_the_reset_line_is_a_fail(tmp_path, clock, monkeypatch):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{}, {"ups": {Key.ALT: 1450, Key.RIGHT: 4000}}, {}])
    assert _verdict(r.lines) == ["link_loss_hold probe: FAIL (RIGHT went up only after the board was back)",
                                 "slowest up after LINK_LOST: 2600 ms"]
    assert [row["repairs"] for row in r.loss] == [{}] * 5


def test_a_probe_that_ends_with_a_key_down_connects_and_repairs(tmp_path, clock, monkeypatch, capsys):
    def boom(*a):
        raise RuntimeError("between the lost link and the repair")
    monkeypatch.setattr(probe, "_hold_not_tested", boom)
    rig = HoldRig(clock, monkeypatch, trials=[{"ups": {Key.ALT: None, Key.RIGHT: None}}])
    with pytest.raises(RuntimeError, match="between the lost link"):
        _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    link = rig.links[0]
    assert link.events[:6] == ["connect", "hold", "reset", "release_all", "connect", "release_all"]
    assert link.down == set() and link.events[-1] == "close" and rig.sinks[0].stopped
    err = capsys.readouterr().err
    assert "ALT was down at the end, repair that worked: release_all" in err and "still down" not in err


def test_a_clean_up_that_cannot_connect_says_which_keys_are_still_down(tmp_path, clock, monkeypatch, capsys):
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"ups": {Key.ALT: None, Key.RIGHT: None}}],
              connect_fails=range(2, 9))
    assert r.code == soak.EXIT_ABORT and r.lines == []  # no report, so no proof
    assert "[review] link_loss_hold: still down: ALT, RIGHT" in capsys.readouterr().err.splitlines()
    assert "board not found" in r.loss[0]["repairs"]["ALT"]


def test_a_connect_that_fails_after_a_trial_ends_the_probe_without_a_report(tmp_path, clock, monkeypatch, capsys):
    r = _hold(tmp_path, clock, monkeypatch, connect_fails=(2,))
    assert r.code == soak.EXIT_ABORT and r.lines == [] and len(r.loss) == 1 and r.link.holds == 1
    assert "board not found" in capsys.readouterr().err


def test_a_reused_run_name_leaves_no_report_of_the_earlier_run(tmp_path, clock, monkeypatch):
    # `focus_check link-loss` takes a PASS of the last hour from report.txt: a repeat that breaks off must not leave one
    assert _verdict(_hold(tmp_path, clock, monkeypatch).lines)[0] == "link_loss_hold probe: PASS"
    r = _hold(tmp_path, clock, monkeypatch, connect_fails=(3,))
    assert r.code == soak.EXIT_ABORT and r.lines == [] and len(r.loss) == 2
    r = _hold(tmp_path, clock, monkeypatch)
    assert _verdict(r.lines)[0] == "link_loss_hold probe: PASS" and len(r.loss) == 5


def test_link_loss_hold_without_a_port_sends_nothing(tmp_path, clock, monkeypatch, capsys):
    rig = HoldRig(clock, monkeypatch)
    monkeypatch.setattr(faults, "find_board_port", lambda: Failure("found 0 ports"))
    code, _ = _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert code == probe.EXIT_BLOCKED and "hold" not in rig.links[0].events
    assert "found 0 ports" in capsys.readouterr().err


def test_ctrl_c_during_a_hold_starts_no_reset(tmp_path, clock, monkeypatch):
    rig = HoldRig(clock, monkeypatch)
    monkeypatch.setattr(probe, "HOLD_RESET_DELAY_S", 30.0)

    def play(steps):
        link = rig.links[0]
        link.log(clock.clock(), Key.ALT, True)
        link.log(clock.clock(), Key.RIGHT, True)
        raise KeyboardInterrupt
    monkeypatch.setattr(HoldLink, "play", lambda self, steps: play(steps))
    code, _ = _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert code == soak.EXIT_INTERRUPTED
    assert "reset" not in rig.links[0].events and rig.links[0].down == set()


# ---- link_loss_hold's report on written-out logs

def _hold_logs(tmp_path, *trials):
    """A closed run folder with one hold per trial: (ups in ms after esptool's start, repairs). The stamps are the old
    resets': LINK_LOST 1.4 s and the reset line 2.5 s after the start."""
    commands, keys, loss = [], [], []
    for i, (ups, repairs) in enumerate(trials):
        t = (i + 1) * 30_000 * MS
        launch = t + 1_500 * MS
        commands.append({"seq": i, "action": "alt_right_hold", "stimulus_ns": t, "status": "LINK_LOST",
                         "error": "LINK_LOST"})
        loss.append({"seq": i, "launch_ns": launch, "injected_ns": launch + RESET_MS * MS,
                     "lost_ns": launch + LOST_MS * MS, "counted": True, "not_tested": None, "reset": "OK",
                     "repairs": repairs})
        for key in (Key.ALT, Key.RIGHT):
            row = {"vk": VK_BY_KEY[key], "injected": False, "tick_ms": 0, "repeat": False}
            keys.append(row | {"qpc_ns": t + 300 * MS, "down": True})
            keys.append(row | {"qpc_ns": t + 900 * MS, "down": True, "repeat": True})
            if ups.get(key) is not None:
                keys.append(row | {"qpc_ns": launch + ups[key] * MS, "down": False})
    run = write_run(tmp_path, commands, keys)
    write_jsonl(run / "link_loss.jsonl", loss)
    return probe.link_loss_hold_report(run)


GOOD = ({Key.ALT: 1450, Key.RIGHT: 1712}, {})


def test_hold_report_passes_when_every_up_came_before_the_reset_line(tmp_path):
    rep = _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, GOOD)
    assert _verdict(rep.lines) == ["link_loss_hold probe: PASS", "slowest up after LINK_LOST: 312 ms"]
    assert rep.review == [] and rep.stop is None


def test_hold_report_counts_an_up_before_link_lost_as_0_ms(tmp_path):
    rep = _hold_logs(tmp_path, *[({Key.ALT: 200, Key.RIGHT: 1300}, {})] * 5)
    assert _verdict(rep.lines) == ["link_loss_hold probe: PASS", "slowest up after LINK_LOST: 0 ms"]


@pytest.mark.parametrize("ms, passes", [(RESET_MS - 1, True), (RESET_MS, False), (RESET_MS + 1, False)])
def test_hold_report_an_up_counts_only_before_the_reset_line(tmp_path, ms, passes):
    rep = _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, ({Key.ALT: ms, Key.RIGHT: 1450}, {}))
    assert (_verdict(rep.lines)[0] == "link_loss_hold probe: PASS") is passes
    if not passes:
        assert _verdict(rep.lines)[0] == "link_loss_hold probe: FAIL (ALT went up only after the board was back)"
        assert rep.review == ["ALT went up only after the board was back"]


def test_hold_report_a_key_that_never_goes_up_fails_without_a_repair_row(tmp_path):
    rep = _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, ({Key.RIGHT: 1450}, {}))
    assert _verdict(rep.lines)[0].startswith("link_loss_hold probe: FAIL (ALT stayed down")
    assert _verdict(rep.lines)[1] == "slowest up after LINK_LOST: none" and "still down: ALT" in rep.review
    assert rep.stop == "still down: ALT"


def test_hold_report_an_up_after_a_repair_is_no_lift_by_windows(tmp_path):
    rep = _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, ({Key.ALT: 8000, Key.RIGHT: 1450}, {"ALT": "tap"}))
    assert _verdict(rep.lines) == ["link_loss_hold probe: FAIL (ALT stayed down, repair that worked: tap)",
                                   "slowest up after LINK_LOST: none"]


def test_hold_report_judges_the_logs_not_the_counted_mark(tmp_path):
    # ALT went up before esptool started: the hold had ended, whatever the row says
    rep = _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, ({Key.ALT: -100, Key.RIGHT: 1450}, {}))
    assert _verdict(rep.lines)[0] == "link_loss_hold probe: FAIL (only 4 of 5 trials tested)"
    assert any("ALT went up before the reset" in line for line in rep.lines)


def test_a_repair_taps_no_key_while_the_test_window_is_not_in_front(tmp_path, clock, monkeypatch, capsys):
    # the tap's down would go to the window in front; a key left down is reported, and README step 7 says what to do
    rig = HoldRig(clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}], release_lifts=False)
    rig.sink_kw = {"away_from_check": 3}  # 1 the start wait, 2 the hold, 3 the repair
    _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert [e for e in rig.links[0].events if e.startswith("tap")] == []
    lines = _report(tmp_path, "link_loss_hold").splitlines()
    assert _verdict(lines)[0].startswith("link_loss_hold probe: FAIL (RIGHT stayed down, repair that worked: none, not tapped")
    assert "[review] link_loss_hold: still down: RIGHT" in capsys.readouterr().err.splitlines()


def test_a_reused_run_name_leaves_no_report_of_a_probe_never_reached(tmp_path, clock, monkeypatch):
    monkeypatch.setitem(probe.PROBES, "one", _dummy("one"))
    assert _verdict(_hold(tmp_path, clock, monkeypatch).lines)[0] == "link_loss_hold probe: PASS"
    rig = HoldRig(clock, monkeypatch, connect_fails=(1,))
    code, _ = _run(tmp_path, clock, probes=("one", "link_loss_hold"), rig=rig)
    assert code == soak.EXIT_ABORT and len(rig.links) == 1  # the second probe was not run
    assert not (tmp_path / "run" / "link_loss_hold" / "report.txt").exists()


def _judge(error="LINK_LOST", alt_down=0, right_down=1, launch=1_000, injected=3_500, ups=()):
    """`_hold_not_tested` on made-up rows (ns)."""
    ev = [{"vk": VK_BY_KEY[k], "down": d, "repeat": False, "qpc_ns": t} for k, t, d in
          [(Key.ALT, alt_down, True), (Key.RIGHT, right_down, True), *((k, t, False) for k, t in ups)]]
    return probe._hold_not_tested({"error": error}, {"launch_ns": launch, "injected_ns": injected}, ev)


def test_xt_what_counts_as_a_tested_hold():
    assert _judge() is None
    assert _judge(right_down=1_000) == "no down of RIGHT before the reset"
    assert _judge(ups=[(Key.ALT, 999)]) == "ALT went up before the reset"
    assert _judge(error="ACK_TIMEOUT") == "the hold ended ACK_TIMEOUT, not LINK_LOST"
    assert _judge(injected=None) == "the board was not reset"


def test_xt_hold_events_leaves_out_a_half_written_line_other_keys_and_repeats(tmp_path):
    alt = {"qpc_ns": 5, "vk": VK_BY_KEY[Key.ALT], "down": True, "repeat": False}
    rows = [alt, alt | {"qpc_ns": 6, "repeat": True}, alt | {"qpc_ns": 7, "vk": VK_BY_KEY[Key.Q]}]
    (tmp_path / "keys.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"qpc_ns": 8, "v', encoding="utf-8")
    assert probe._hold_events(tmp_path) == [alt]
    assert probe._hold_events(tmp_path, 6) == []


def test_xt_the_trial_waits_for_the_end_of_the_reset(tmp_path, clock, monkeypatch):
    # LINK_LOST comes about a second before esptool prints its reset line: the stamp must be there when the row is written
    import time
    rig = HoldRig(clock, monkeypatch)

    def slow(stamps, *, port=None):
        mine = faults.FaultStamps()
        done = rig.links[-1].reset(mine, port=port)
        stamps.launch_ns = mine.launch_ns
        time.sleep(0.05)
        stamps.injected_ns = mine.injected_ns
        return done
    monkeypatch.setattr(faults, "reset_board", slow)
    _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert _verdict(_report(tmp_path, "link_loss_hold").splitlines())[0] == "link_loss_hold probe: PASS"
    assert rig.links[0].holds == 5


def test_xt_a_live_link_is_released_without_a_new_connect(tmp_path, clock, monkeypatch):
    rig = HoldRig(clock, monkeypatch)

    def boom(*a):
        link = rig.links[0]
        link.log(clock.clock(), Key.RIGHT, True)
        raise KeyboardInterrupt
    monkeypatch.setattr(HoldLink, "play", boom)
    _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert rig.links[0].events[:2] == ["connect", "release_all"] and rig.links[0].events.count("connect") == 1


def test_xt_the_repair_gives_windows_a_second_after_each_try(tmp_path, clock, monkeypatch):
    slept = []
    rig = HoldRig(clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}, {}], release_lifts=False)
    real = rig._sleep
    monkeypatch.setattr(probe, "_sleep", lambda s: (slept.append(s), real(s)))
    _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert slept.count(probe.HOLD_REPAIR_WAIT_S) == 2


def test_xt_a_damaged_log_row_does_not_count(tmp_path):
    _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, GOOD)
    loss = next(tmp_path.rglob("link_loss.jsonl"))
    write_jsonl(loss, _rows(loss)[:4])
    rep = probe.link_loss_hold_report(loss.parent)
    assert _verdict(rep.lines)[0] == "link_loss_hold probe: FAIL (only 4 of 5 trials tested)"


def _slow_play(monkeypatch, on, then=None):
    """HoldLink.play with 50 ms of real time in hold number `on` (from 0): time for the second thread to act."""
    import time
    real = HoldLink.play

    def play(self, steps):
        if tuple(steps) != probe.HOLD_STEPS or self.holds != on:
            return real(self, steps)
        if then is None:
            time.sleep(0.05)
            return real(self, steps)
        self.log(self.clock.clock(), Key.ALT, True)
        self.log(self.clock.clock(), Key.RIGHT, True)
        time.sleep(0.05)
        raise then
    monkeypatch.setattr(HoldLink, "play", play)


def test_xt_ctrl_c_while_the_second_thread_waits_to_reset_starts_no_reset(tmp_path, clock, monkeypatch):
    rig = HoldRig(clock, monkeypatch)
    monkeypatch.setattr(probe, "HOLD_RESET_DELAY_S", 30.0)
    _slow_play(monkeypatch, 0, KeyboardInterrupt())
    code, _ = _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    assert code == soak.EXIT_INTERRUPTED and "reset" not in rig.links[0].events


def test_xt_the_downs_of_an_earlier_trial_start_no_reset(tmp_path, clock, monkeypatch):
    _slow_play(monkeypatch, 1)
    r = _hold(tmp_path, clock, monkeypatch, trials=[{}, {"silent": True}, {}])
    assert [row["counted"] for row in r.loss] == [True, False, True, True, True, True]
    assert r.link.events.count("reset") == 5


def test_xt_a_repair_that_breaks_off_still_leaves_the_trials_row(tmp_path, clock, monkeypatch):
    lift, calls = probe.lift_held, []

    def once(ctx, down):
        calls.append(down)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return lift(ctx, down)
    monkeypatch.setattr(probe, "lift_held", once)
    r = _hold(tmp_path, clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}])
    assert r.code == soak.EXIT_INTERRUPTED and len(calls) == 2 and r.link.down == set()
    assert len(r.loss) == 1 and r.loss[0]["counted"] and r.loss[0]["repairs"] == {}


def test_the_repair_gives_release_all_a_second_before_it_taps(tmp_path, clock, monkeypatch):
    def release_all(self):  # a board whose all-up report reaches the listener 0.9 s after the call
        self.events.append("release_all")
        if not self.connected:
            return Failure(InputError.NOT_CONNECTED)
        self.planned += [(self.clock.now + 900 * MS, key) for key in self.down]
        return Success(None)
    monkeypatch.setattr(HoldLink, "release_all", release_all)
    r = _hold(tmp_path, clock, monkeypatch, trials=[{}, {"ups": {Key.ALT: 1450, Key.RIGHT: None}}, {}])
    assert [row["repairs"] for row in r.loss] == [{}, {"RIGHT": "release_all"}, {}, {}, {}]
    assert "tap RIGHT" not in r.link.events


def test_a_trial_whose_repair_breaks_off_still_writes_its_row(tmp_path, clock, monkeypatch):
    def boom(ctx, down):
        raise RuntimeError("in the repair")
    monkeypatch.setattr(probe, "lift_held", boom)
    rig = HoldRig(clock, monkeypatch, trials=[{"ups": {Key.ALT: 1450, Key.RIGHT: None}}])
    with pytest.raises(RuntimeError, match="in the repair"):
        _run(tmp_path, clock, probes=("link_loss_hold",), rig=rig)
    rows = _rows(tmp_path / "run" / "link_loss_hold" / "link_loss.jsonl")
    assert len(rows) == 1 and rows[0]["counted"] is True and rows[0]["repairs"] == {}


def test_hold_report_a_hold_that_did_not_end_link_lost_is_not_tested(tmp_path):
    # the board played the hold to its end (DONE OK) and lifted the keys itself after esptool had started: that says
    # nothing about Windows
    _hold_logs(tmp_path, GOOD, GOOD, GOOD, GOOD, GOOD)
    run = tmp_path / "run"
    rows = _rows(run / "commands.jsonl")
    rows[-1] |= {"status": "OK", "error": None}
    write_jsonl(run / "commands.jsonl", rows)
    rep = probe.link_loss_hold_report(run)
    assert _verdict(rep.lines)[0] == "link_loss_hold probe: FAIL (only 4 of 5 trials tested)"
    assert any("not tested: the hold ended OK, not LINK_LOST" in line for line in rep.lines)


# ---- no report outlives a run that did not write it -------------------------------------------------------------
# `focus_check link-loss` is given a report by its path, runs after every run of the probe, also a failed one, and
# takes a PASS of the last hour (flash session, step 7a)

def _report_files(tmp_path, *names):
    return [tmp_path / "run" / name / "report.txt" for name in names]


def _from_the_earlier_run(reports):
    return [r.parent.name for r in reports if r.exists() and "EARLIER" in r.read_text(encoding="utf-8")]


def _raiser(error):
    def boom(*a, **k):
        raise error
    return boom


def _answer(read):
    return lambda monkeypatch, rig: monkeypatch.setattr(soak, "_read_answer", read)


def _board_list(listed):
    return lambda monkeypatch, rig: monkeypatch.setattr(probe, "_board_list_json", listed)


def _first_probe(commands=None, report=None):
    """Probe "one" with other commands or another report than the earlier run had."""
    def arrange(monkeypatch, rig):
        old = probe.PROBES["one"]
        new = probe.Probe("one", commands or old.commands, report or (lambda d: probe.ProbeReport(["new"])))
        monkeypatch.setitem(probe.PROBES, "one", new)
    return arrange


def _no_connect(monkeypatch, rig):
    make = rig.new_link

    def new_link():
        link = make()
        link.connect = lambda timeout_s=30.0: Failure("board not found")
        return link
    rig.new_link = new_link


EARLY_ENDS = {
    "answer_n": (_answer(lambda: Success("n")), soak.EXIT_REFUSED),
    "no_answer": (_answer(lambda: Failure("none")), soak.EXIT_REFUSED),
    "ctrl_c_at_the_question": (_answer(_raiser(KeyboardInterrupt())), soak.EXIT_INTERRUPTED),
    "no_board_port": (_board_list(lambda cli: Success('{"detected_ports": []}')), probe.EXIT_BLOCKED),
    "ctrl_c_at_the_port_lookup": (_board_list(_raiser(KeyboardInterrupt())), KeyboardInterrupt),
    "no_listener": (lambda mp, rig: setattr(rig, "start_sink", _raiser(OSError("no hook"))), soak.EXIT_ABORT),
    "window_never_in_front": (lambda mp, rig: rig.sink_kw.update(click=False), probe.EXIT_BLOCKED),
    "no_connect": (_no_connect, soak.EXIT_ABORT),
    "focus_lost": (lambda mp, rig: rig.sink_kw.update(away_from_check=3), soak.EXIT_ABORT),
    "link_lost": (lambda mp, rig: rig.link_kw.update(fail_plays={1}), soak.EXIT_ABORT),
    "ctrl_c_in_a_probe": (_first_probe(commands=_raiser(KeyboardInterrupt())), soak.EXIT_INTERRUPTED),
    "error_in_a_probe": (_first_probe(commands=_raiser(RuntimeError("in the probe"))), RuntimeError),
    "error_in_a_report": (_first_probe(report=_raiser(RuntimeError("in the report"))), RuntimeError),
    "a_report_says_stop": (_first_probe(report=lambda d: probe.ProbeReport(["new"], stop="s")), probe.EXIT_STOP),
}


@pytest.mark.parametrize("end", EARLY_ENDS)
def test_a_run_that_ends_early_leaves_no_earlier_report_of_a_probe_asked_for(tmp_path, clock, monkeypatch, end):
    for name in ("one", "two"):
        said = [f"{name} EARLIER"]
        monkeypatch.setitem(probe.PROBES, name, _dummy(name, report=lambda d, said=said: probe.ProbeReport(said)))
    reports = _report_files(tmp_path, "one", "two")
    assert _run(tmp_path, clock, probes=("one", "two"))[0] == probe.EXIT_OK
    assert _from_the_earlier_run(reports) == ["one", "two"]
    arrange, expected = EARLY_ENDS[end]
    rig = Rig(clock)
    arrange(monkeypatch, rig)
    if isinstance(expected, int):
        assert _run(tmp_path, clock, probes=("one", "two"), rig=rig)[0] == expected
    else:
        with pytest.raises(expected):
            _run(tmp_path, clock, probes=("one", "two"), rig=rig)
    assert _from_the_earlier_run(reports) == []


@pytest.mark.parametrize("end", ["no_port_of_its_own", "no_connect_after_a_reset", "a_key_still_down"])
def test_a_link_loss_hold_that_ends_early_leaves_no_earlier_report(tmp_path, clock, monkeypatch, end):
    monkeypatch.setitem(probe.PROBES, "one", _dummy("one", report=lambda d: probe.ProbeReport(["one EARLIER"])))
    reports = _report_files(tmp_path, "link_loss_hold", "one")
    probes = ("link_loss_hold", "one")
    assert _run(tmp_path, clock, probes=probes, rig=HoldRig(clock, monkeypatch))[0] == probe.EXIT_OK
    assert all(r.exists() for r in reports)
    stuck = {"trials": [{"ups": {Key.ALT: 1450, Key.RIGHT: None}}], "release_lifts": False, "tap_lifts": False}
    kw = {"no_port_of_its_own": {}, "no_connect_after_a_reset": {"connect_fails": (2,)}, "a_key_still_down": stuck}[end]
    rig = HoldRig(clock, monkeypatch, **kw)
    if end == "no_port_of_its_own":
        monkeypatch.setattr(faults, "find_board_port", lambda: Failure("found 0 ports"))
    code = _run(tmp_path, clock, probes=probes, rig=rig)[0]
    assert code == {"no_port_of_its_own": probe.EXIT_BLOCKED, "no_connect_after_a_reset": soak.EXIT_ABORT,
                    "a_key_still_down": probe.EXIT_STOP}[end]
    assert len(rig.links) == 1  # "one" was never started
    assert not reports[1].exists()
    if end == "a_key_still_down":  # this run's own report, and it is no PASS
        assert _verdict(reports[0].read_text(encoding="utf-8").splitlines())[0].startswith("link_loss_hold probe: FAIL")
    else:
        assert not reports[0].exists()


def test_the_earlier_report_is_gone_before_the_maplestory_question(tmp_path, clock, two_dummies, monkeypatch):
    # a run killed while the question waits (console closed, a caller's time limit) runs no code after it
    report, = _report_files(tmp_path, "one")
    assert _run(tmp_path, clock, probes=("one",))[0] == probe.EXIT_OK and report.exists()
    seen = []
    monkeypatch.setattr(soak, "_read_answer", lambda: seen.append(report.exists()) or Success("n"))
    _run(tmp_path, clock, probes=("one",))
    assert seen == [False]


def test_a_probe_named_twice_leaves_no_report_of_its_first_pass_when_the_second_breaks_off(tmp_path, clock,
                                                                                           two_dummies):
    rig = Rig(clock)
    make = rig.new_link

    def new_link():
        link = make()
        if len(rig.links) == 2:
            link.connect = lambda timeout_s=30.0: Failure("board not found")
        return link
    assert probe.run_probes(_cfg(tmp_path, ("one", "one")), new_link, rig.start_sink) == soak.EXIT_ABORT
    assert not _report_files(tmp_path, "one")[0].exists()


NOT_ITS_OWN = {"no_session": None, "another_run": '{"run_id": "other/one"}', "half_a_session": '{"run_id": "run',
               "no_run_id": "[1]", "a_folder": '{"run_id": "run/one"}'}


@pytest.mark.parametrize("case", NOT_ITS_OWN)
def test_a_report_the_probe_did_not_write_stays_and_stops_the_run_before_anything(tmp_path, clock, two_dummies,
                                                                                   monkeypatch, capsys, case):
    assert _run(tmp_path, clock, probes=("two",))[0] == probe.EXIT_OK
    one, two = _report_files(tmp_path, "one", "two")
    one.parent.mkdir()
    if NOT_ITS_OWN[case] is not None:
        (one.parent / "session.json").write_text(NOT_ITS_OWN[case], encoding="utf-8")
    if case == "a_folder":
        one.mkdir()
    else:
        one.write_text("by hand\n", encoding="utf-8")
    monkeypatch.setattr(soak, "_read_answer", lambda: pytest.fail("the question was asked"))
    rig = Rig(clock)
    capsys.readouterr()
    assert _run(tmp_path, clock, probes=("one", "two"), rig=rig)[0] == probe.EXIT_BLOCKED
    assert rig.links == [] and sorted(p.name for p in one.parent.iterdir() if p.name != "session.json") == ["report.txt"]
    assert one.is_dir() or one.read_text(encoding="utf-8") == "by hand\n"
    assert not two.exists()  # its own old report is removed all the same
    err = capsys.readouterr().err
    assert f"BLOCKED: {one} was not written by probe.py under the run name 'run'" in err


def test_an_own_report_that_cannot_be_removed_stops_the_run_before_anything(tmp_path, clock, two_dummies, monkeypatch,
                                                                            capsys):
    report, = _report_files(tmp_path, "one")
    assert _run(tmp_path, clock, probes=("one",))[0] == probe.EXIT_OK and report.exists()

    def locked(self, missing_ok=False):
        raise PermissionError("in use")
    monkeypatch.setattr(Path, "unlink", locked)
    rig = Rig(clock)
    capsys.readouterr()
    assert _run(tmp_path, clock, probes=("one",), rig=rig)[0] == probe.EXIT_BLOCKED and rig.links == []
    assert f"BLOCKED: {report} cannot be removed (in use)" in capsys.readouterr().err
