"""BLE link to the board (plan A task P4; contracts C1, C3).

The bleak event loop runs on a daemon thread. Every public method, from any thread, submits a coroutine to that loop
and blocks on its result, so all link state (the seq counter, the pending table keyed by seq, the session, the fault
and PONG logs) is read and written on the loop thread only. Nothing runs at import.
"""
import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakGATTProtocolError
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.protocol import (MAX_STEP_DELTA, MAX_STEPS, MAX_TOTAL_DELTA, VER, Accepted, Done, DoneStatus, Pong,
                                Rejected, RejectReason, Step, decode_notification, encode_ping, encode_play,
                                encode_release_all, play_len)

log = logging.getLogger("src.input.link")

# A tag on some WARNING records, `extra={WARNING_KIND: ...}`, that tells the app's run what to show (H160,
# STATUS261-T2b): REFUSED or MISSED gets a warning beside "Running" (a refused key press; an answer from the board that
# did not come, which for a keepalive soft miss is no key press at all, A-FCdbg-D1); QUIET gets nothing shown
# (STATUS263-R-D1). `RunSession` reads it off the record. The key is no LogRecord attribute, "message", "asctime"
# (`Logger.makeRecord` raises KeyError for those) or "perf_ns" (the soak's filter writes that one). The tag does not
# change a record's text, so the harness tools' log files read as before.
WARNING_KIND = "helix_warning"
REFUSED = "refused"  # the board refused a PLAY or RELEASE_ALL (REJECTED); a refused PING, no key press, has no tag
MISSED = "missed"    # an ACCEPTED, DONE or keepalive PONG did not come (or a DONE came with a status we cannot use)
QUIET = "quiet"      # harmless bookkeeping (the PONG log is full): logged, not shown in the app

# The board's advertised name and its two characteristics (Helix_BLE.ino setName and the *CHARACTERISTIC_UUID defines;
# tests/input/test_firmware_constants.py checks they match).
DEVICE_NAME = "Guiness"
CMD_UUID = "61adcd67-20e9-4c38-b1d0-879445c5b732"
NOTIFY_UUID = "89f7c2ca-89b5-4234-905c-d4a931feaa3b"

SCAN_TIMEOUT_S = 10.0
READY_TIMEOUT_S = 5.0  # a choice, not measured (F5 step 5: Windows subscribes right after it connects)
READY_PING_PERIOD_S = 0.1
MIN_PONG_MTU = play_len(MAX_STEPS) + 3  # 56: longest command 53 bytes + 3 (C1 size limits)
KEEPALIVE_PERIOD_S = 0.25
PING_TIMEOUT_S = 0.5  # write + PONG
KEEPALIVE_SOFT_MISS_LIMIT = 3  # soft keepalive misses in a row that end the session (A-FCdbg-D1)
WRITE_TIMEOUT_S = 0.5
ACCEPT_TIMEOUT_S = 0.3  # after the write completes
DONE_MARGIN_S = 0.3  # PLAY: schedule duration + this; RELEASE_ALL: this, after the write
PONG_BUFFER_MAX = 4096

_PLAY, _RELEASE, _PING = "play", "release_all", "ping"


class InputError(StrEnum):
    """Value = name, so str(), .value and .name all serialize as e.g. "LINK_LOST" (C5 link_faults.jsonl)."""

    NOT_CONNECTED = "NOT_CONNECTED"
    WRITE_FAILED = "WRITE_FAILED"
    REJECTED = "REJECTED"
    NOTIFY_FAILED = "NOTIFY_FAILED"
    ABORTED = "ABORTED"
    ACK_TIMEOUT = "ACK_TIMEOUT"
    LINK_LOST = "LINK_LOST"
    TOO_LONG = "TOO_LONG"


@dataclass(frozen=True)
class SendReport:
    seq: int
    sent_ns: int
    written_ns: int
    accepted_ns: int | None  # None for RELEASE_ALL
    done_ns: int
    accepted: Accepted | None  # None for RELEASE_ALL
    done: Done


@dataclass(frozen=True)
class SessionInfo:
    address: str
    mtu: int
    pong: Pong


@dataclass(eq=False)
class _Pending:
    kind: str
    seq: int
    final: asyncio.Future  # the command's Result, set once by _resolve
    write_started: bool = False
    sent_ns: int = 0
    written_ns: int = 0
    accepted: Accepted | None = None
    accepted_ns: int | None = None
    done: Done | None = None
    done_ns: int = 0
    accepted_evt: asyncio.Event = field(default_factory=asyncio.Event)
    done_evt: asyncio.Event = field(default_factory=asyncio.Event)
    covers: list["_Pending"] = field(default_factory=list)  # RELEASE_ALL: PLAYs written before it ran

    def takes(self, msg) -> bool:
        if self.kind == _PING:
            return isinstance(msg, (Pong, Rejected))
        if self.kind == _PLAY:
            return isinstance(msg, (Accepted, Done, Rejected))
        return isinstance(msg, (Done, Rejected))


@dataclass(eq=False)
class _Session:
    client: object
    mtu: int
    start: float  # loop.time() at connect()'s Success
    keepalive: asyncio.Task | None = None
    tasks: set = field(default_factory=set)
    soft_misses: int = 0  # soft keepalive misses since the last PONG; loop thread only


def _unmet(pong: Pong) -> list[str]:
    unmet = [f"{name}=False" for name in ("bonded", "encrypted", "subscribed") if not getattr(pong, name)]
    if pong.mtu < MIN_PONG_MTU:
        unmet.append(f"mtu={pong.mtu}")
    return unmet


def _wrong_version(board_ver: int) -> str:
    """connect()'s Failure for a board that refuses our wire version (it would refuse every key press too)."""
    if board_ver < VER:
        return (f"The board has older firmware (wire version {board_ver}); this Helix needs version {VER}. "
                "Flash the board: firmware/README.md, 'Flash session'.")
    return f"The board has newer firmware (wire version {board_ver}) than this Helix (version {VER}). Update Helix."


class BleLink:
    def __init__(self, name: str = DEVICE_NAME, client_factory=BleakClient, scanner=BleakScanner) -> None:
        self._name = name
        self._client_factory = client_factory
        self._scanner = scanner
        self._seq = 0
        self._pending: dict[int, _Pending] = {}
        self._session: _Session | None = None
        self._connecting = False
        self._refused_by_version: int | None = None  # the board's wire version, once it refused ours (_ready_wait)
        self._disconnect_task: asyncio.Task | None = None
        self._faults: list[tuple[int, InputError]] = []
        self._pongs: deque[tuple[int, Pong]] = deque()
        self._pong_overflow_warned = False
        self._write_tasks: set[asyncio.Task] = set()  # each write until it ends, also one no command waits for
        self._play_lock = asyncio.Lock()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="BleLink-loop", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ public, blocking bridge

    def _call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def connect(self, timeout_s: float = 30.0) -> Result[SessionInfo, str]:
        return self._call(self._connect(timeout_s))

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
        return self._call(self._play(steps))

    def release_all(self) -> Result[SendReport, InputError]:
        return self._call(self._release_all())

    def ping(self) -> Result[Pong, InputError]:
        return self._call(self._public_ping())

    def faults(self) -> list[tuple[int, InputError]]:
        return self._call(self._read(lambda: list(self._faults)))

    def take_pongs(self) -> list[tuple[int, Pong]]:
        return self._call(self._read(self._drain_pongs))

    def close(self) -> None:
        self._call(self._close())

    async def _read(self, fn):
        return fn()

    # ------------------------------------------------------------ pending table

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFFFF
        return self._seq

    def _register(self, kind: str) -> _Pending:
        seq = self._next_seq()
        entry = _Pending(kind, seq, self._loop.create_future())
        self._pending[seq] = entry
        return entry

    def _resolve(self, entry: _Pending, result) -> None:
        if not entry.final.done():
            entry.final.set_result(result)
        if self._pending.get(entry.seq) is entry:
            del self._pending[entry.seq]

    async def _wait_evt(self, entry: _Pending, evt: asyncio.Event, timeout: float) -> None:
        """Wait for evt, at most timeout; return early if the command is resolved (fault, abort, REJECTED...)."""
        if evt.is_set() or entry.final.done():
            return
        waiter = asyncio.ensure_future(evt.wait())
        await asyncio.wait({waiter, entry.final}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        waiter.cancel()

    async def _before_write(self, seq: int) -> None:
        """Test seam (PA-rev m4): tests replace it on the instance to park a registered PLAY before its write."""

    # ------------------------------------------------------------ notifications and disconnects

    def _on_loop(self) -> bool:
        return threading.current_thread() is self._thread

    def _on_notify(self, _char, data: bytearray) -> None:
        if not self._on_loop():
            self._loop.call_soon_threadsafe(self._on_notify, _char, data)
            return
        now = time.perf_counter_ns()
        raw = bytes(data)
        decoded = decode_notification(raw)
        if not is_successful(decoded):
            log.warning("dropping undecodable notification %s: %s", raw.hex(), decoded.failure())
            return
        msg = decoded.unwrap()
        log.debug("rx %r ns=%d", msg, now)  # every reply as the loop takes it (probe --link-debug, A-M6diag)
        entry = self._pending.get(msg.seq)
        if entry is None or not entry.takes(msg):
            log.debug("dropping %r: no pending command takes it", msg)
            return
        if isinstance(msg, Pong):
            self._log_pong(now, msg)
            if self._session is not None:
                self._session.soft_misses = 0
            self._resolve(entry, Success(msg))
        elif isinstance(msg, Accepted):
            entry.accepted, entry.accepted_ns = msg, now
            entry.accepted_evt.set()
        elif isinstance(msg, Rejected):
            log.warning("seq=%d %s REJECTED reason=%d", msg.seq, entry.kind, msg.reason,
                        extra={WARNING_KIND: REFUSED} if entry.kind != _PING else None)
            if msg.reason == RejectReason.BAD_VERSION:
                self._refused_by_version = msg.board_ver
            self._resolve(entry, Failure(InputError.REJECTED))
        else:
            self._on_done(entry, msg, now)

    def _on_done(self, entry: _Pending, done: Done, now: int) -> None:
        if entry.kind == _RELEASE:
            # The board answers every earlier command before this DONE: PLAYs it covered that are still pending
            # (their DONE status ABORTED was lost) are aborted now. One that already has its DONE OK is left alone.
            for play in entry.covers:
                if play.done is None:
                    self._resolve(play, Failure(InputError.ABORTED))
        if done.status == DoneStatus.OK:
            entry.done, entry.done_ns = done, now
            entry.done_evt.set()
        elif done.status == DoneStatus.NOTIFY_FAILED:
            self._resolve(entry, Failure(InputError.NOTIFY_FAILED))
        elif done.status == DoneStatus.ABORTED and entry.kind == _PLAY:
            self._resolve(entry, Failure(InputError.ABORTED))
        else:
            log.warning("seq=%d %s DONE with unexpected status %d: treated as ACK_TIMEOUT", done.seq, entry.kind,
                        done.status, extra={WARNING_KIND: MISSED})
            self._fault(InputError.ACK_TIMEOUT)
            self._resolve(entry, Failure(InputError.ACK_TIMEOUT))

    def _log_pong(self, ns: int, pong: Pong) -> None:
        self._pongs.append((ns, pong))
        dropped = 0
        while len(self._pongs) > PONG_BUFFER_MAX:
            self._pongs.popleft()
            dropped += 1
        if dropped and not self._pong_overflow_warned:
            self._pong_overflow_warned = True
            log.warning("PONG log full (%d entries): dropping the oldest until take_pongs()", PONG_BUFFER_MAX,
                        extra={WARNING_KIND: QUIET})

    def _drain_pongs(self) -> list[tuple[int, Pong]]:
        out = list(self._pongs)
        self._pongs.clear()
        self._pong_overflow_warned = False
        return out

    def _on_disconnected(self, client) -> None:
        if not self._on_loop():
            self._loop.call_soon_threadsafe(self._on_disconnected, client)
            return
        if self._session is not None and client is self._session.client:
            self._end_session(InputError.LINK_LOST)
        else:
            log.debug("ignoring disconnect of a client that is not the live session's")

    # ------------------------------------------------------------ session

    def _fault(self, error: InputError) -> None:
        """Append to faults(): LINK_LOST (ends the session) or ACK_TIMEOUT (a missed ACCEPTED, DONE or PONG; A-P4-R-D1)."""
        self._faults.append((time.perf_counter_ns(), error))

    def _end_session(self, fault: InputError | None) -> None:
        """LINK_LOST (fault) or close() (None): stop the keepalive, fail every pending command, disconnect."""
        session = self._session
        if session is None:
            return
        self._session = None
        if fault is not None:
            self._fault(fault)
            log.warning("link fault: %s", fault)
        session.keepalive.cancel()
        # Resolving them also ends the wait of a command blocked in its write (P4 :1086; _ping_cmd, _write).
        for entry in list(self._pending.values()):
            self._resolve(entry, Failure(fault or InputError.NOT_CONNECTED))
        self._disconnect_task = self._loop.create_task(self._disconnect(session.client))

    async def _disconnect(self, client) -> None:
        try:
            await client.disconnect()
        except Exception as e:  # noqa: BLE001 - logged and ignored by design (P4 session state)
            log.warning("disconnect failed: %r", e)

    async def _close(self) -> None:
        if self._session is None:
            return
        self._end_session(None)
        await self._disconnect_task

    async def _connect(self, timeout_s: float) -> Result[SessionInfo, str]:
        if self._session is not None:
            return Failure("already connected")
        if self._connecting:
            return Failure("connect already in progress")
        self._connecting = True
        try:
            return await self._connect_once(timeout_s)
        finally:
            self._connecting = False

    async def _connect_once(self, timeout_s: float) -> Result[SessionInfo, str]:
        self._refused_by_version = None  # the board may have been flashed since
        if self._disconnect_task is not None:
            await self._disconnect_task
            self._disconnect_task = None
        loop = self._loop
        deadline = loop.time() + timeout_s

        def remaining() -> float:
            return deadline - loop.time()

        if remaining() <= 0:
            return Failure("timeout in scan")
        try:
            device = await self._scanner.find_device_by_name(self._name, timeout=min(SCAN_TIMEOUT_S, remaining()))
        except Exception as e:  # noqa: BLE001 - reported as the connect Failure
            return Failure(f"scan failed: {e!r}")
        if device is None:
            return Failure(f"device {self._name!r} not found in scan")
        if remaining() <= 0:
            return Failure("timeout in scan")
        try:
            client = self._client_factory(device, disconnected_callback=self._on_disconnected, timeout=remaining(),
                                          winrt={"use_cached_services": False})
        except Exception as e:  # noqa: BLE001 - reported as the connect Failure (A-P4-R m1)
            return Failure(f"client failed: {e!r}")
        opened = await self._open(client, remaining)
        if not is_successful(opened):
            await self._disconnect(client)
            return opened
        pong = opened.unwrap()
        try:
            mtu = client.mtu_size
        except Exception as e:  # noqa: BLE001 - reported as the connect Failure (A-P4-R m1)
            await self._disconnect(client)
            return Failure(f"mtu_size failed: {e!r}")
        session = _Session(client, mtu, loop.time())
        self._session = session
        session.keepalive = loop.create_task(self._keepalive(session))
        return Success(SessionInfo(device.address, session.mtu, pong))

    async def _open(self, client, remaining) -> Result[Pong, str]:
        stages = (("connect", client.connect), ("start_notify", lambda: client.start_notify(NOTIFY_UUID, self._on_notify)))
        for stage, start in stages:
            if remaining() <= 0:
                return Failure(f"timeout in {stage}")
            try:
                await asyncio.wait_for(start(), remaining())
            except TimeoutError:
                return Failure(f"timeout in {stage}")
            except Exception as e:  # noqa: BLE001 - reported as the connect Failure
                return Failure(f"{stage} failed: {e!r}")
        return await self._ready_wait(client, remaining)

    async def _ready_wait(self, client, remaining) -> Result[Pong, str]:
        """PING every 100 ms until a PONG is bonded, encrypted, subscribed and has mtu >= 56 (PA-adj1-D1, PA-adj1c-D1).
        A PING refused for its version ends the wait at once: waiting cannot change the board's firmware."""
        loop = self._loop
        ready_deadline = loop.time() + min(READY_TIMEOUT_S, remaining())
        last: Pong | None = None
        while (left := ready_deadline - loop.time()) > 0:
            tick_end = loop.time() + READY_PING_PERIOD_S
            r, _ = await self._ping_cmd(client, min(PING_TIMEOUT_S, left))
            if self._refused_by_version is not None:
                return Failure(_wrong_version(self._refused_by_version))
            if is_successful(r):
                last = r.unwrap()
                if not _unmet(last):
                    return Success(last)
            await asyncio.sleep(max(0.0, min(tick_end, ready_deadline) - loop.time()))
        return Failure("session not ready: " + ("no PONG" if last is None else " ".join(_unmet(last))))

    async def _keepalive(self, session: _Session) -> None:
        """Tick k fires at session start + k x period by the clock; each tick's PING runs as its own task."""
        loop = self._loop
        k = 0
        while self._session is session:
            k = max(k + 1, int((loop.time() - session.start) / KEEPALIVE_PERIOD_S) + 1)
            await asyncio.sleep(max(0.0, session.start + k * KEEPALIVE_PERIOD_S - loop.time()))
            if self._session is not session:
                return
            task = loop.create_task(self._keepalive_ping(session))
            session.tasks.add(task)
            task.add_done_callback(session.tasks.discard)

    async def _keepalive_ping(self, session: _Session) -> None:
        """A hard miss (the board gave no sign of life) ends the session at once. A soft miss (the board answered the
        write: an ATT error response, or the write completed without a PONG; or it refused the PING) is a WARNING, not
        a fault, unless it is the KEEPALIVE_SOFT_MISS_LIMIT-th in a row; a PONG resets the count (_on_notify)
        (A-FCdbg-D1)."""
        r, answered = await self._ping_cmd(session.client, PING_TIMEOUT_S)
        if is_successful(r) or self._session is not session:
            return
        if not answered:
            self._end_session(InputError.LINK_LOST)
            return
        session.soft_misses += 1
        log.warning("keepalive PING: board answered the write but no PONG (%s): soft miss %d of %d", r.failure(),
                    session.soft_misses, KEEPALIVE_SOFT_MISS_LIMIT, extra={WARNING_KIND: MISSED})
        if session.soft_misses >= KEEPALIVE_SOFT_MISS_LIMIT:
            self._end_session(InputError.LINK_LOST)

    # ------------------------------------------------------------ commands

    def _start_write(self, client, data: bytes) -> asyncio.Task:
        """Start a write with response as its own task. It starts eagerly, so the write has been issued when this
        returns, as an inline await would have it (the release_all() cover rule relies on that order). Callers wait on
        it with a deadline and never await it after giving up: winrt's wrap_async answers a cancel by waiting for
        WinRT to complete the op (winrt/runtime/_internals.py:237-243), and a write in flight to a dead peer is not
        completed until the link goes (A-V2link), so cancelling it cannot end the wait (A-LK). The task is kept, and
        its outcome retrieved, until it ends."""
        task = self._loop.create_task(client.write_gatt_char(CMD_UUID, data, response=True), eager_start=True)
        self._write_tasks.add(task)
        task.add_done_callback(self._write_ended)
        return task

    def _write_ended(self, task: asyncio.Task) -> None:
        self._write_tasks.discard(task)
        if not task.cancelled():
            task.exception()  # retrieved: a write that fails after its command gave up is not "never retrieved"

    async def _ping_cmd(self, client, limit: float) -> tuple[Result[Pong, InputError], bool]:
        """Register, then one limit over write + PONG (PA-rev m11). A PONG or a REJECTED may arrive before the write
        returns and ends the wait; so does the session end. The limit never waits for the write itself (_start_write).
        Also returns whether the board answered the write: it completed, or failed with an ATT error response
        (BleakGATTProtocolError; bleak raises plain BleakError for UNREACHABLE / ACCESS_DENIED), or a REJECTED came,
        which proves the board alive even while the write is still under way."""
        loop = self._loop
        entry = self._register(_PING)
        entry.sent_ns = time.perf_counter_ns()
        deadline = loop.time() + limit
        write = self._start_write(client, encode_ping(entry.seq))
        waiting = {write, entry.final}
        while not entry.final.done() and (left := deadline - loop.time()) > 0:
            done, _ = await asyncio.wait(waiting, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            if write in done:
                waiting.discard(write)
                if write.exception() is not None:  # a failed write is this PING's result
                    log.debug("PING seq=%d write failed: %r", entry.seq, write.exception())
                    self._resolve(entry, Failure(InputError.WRITE_FAILED))
        self._resolve(entry, Failure(InputError.ACK_TIMEOUT))  # no-op if a PONG, the session end or the write did
        result = entry.final.result()
        answered = result == Failure(InputError.REJECTED) or (write.done() and not write.cancelled() and (
            write.exception() is None or isinstance(write.exception(), BleakGATTProtocolError)))
        if not is_successful(result) and not write.done():
            write.cancel()  # not awaited (_start_write)
        return result, answered

    async def _public_ping(self) -> Result[Pong, InputError]:
        """A failure is returned, never ends the session (A-P4-D2); a missed PONG is an ACK_TIMEOUT fault (A-P4-R I1)."""
        session = self._session
        if session is None:
            return Failure(InputError.NOT_CONNECTED)
        r, _ = await self._ping_cmd(session.client, PING_TIMEOUT_S)
        if self._session is session and not is_successful(r) and r.failure() == InputError.ACK_TIMEOUT:
            self._fault(InputError.ACK_TIMEOUT)
        return r

    async def _write(self, entry: _Pending, session: _Session, data: bytes) -> bool:
        """Write with response inside WRITE_TIMEOUT_S, cut short when the session ends (A-P4-R I2). The write is issued
        before this first yields (_start_write), so it has started once write_started is set, and neither the limit nor
        the session end waits for it (A-LK). False if the command is already resolved or the write failed."""
        loop = self._loop
        deadline = loop.time() + WRITE_TIMEOUT_S
        write = self._start_write(session.client, data)
        waiting = {write, entry.final}  # the session end resolves entry.final; an answer alone does not end the wait
        while not write.done() and self._session is session and (left := deadline - loop.time()) > 0:
            await asyncio.wait(waiting, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            if entry.final.done():
                waiting.discard(entry.final)
        if not write.done():  # limit passed or session ended
            write.cancel()  # not awaited (_start_write)
            log.debug("%s seq=%d write did not complete", entry.kind, entry.seq)
            self._resolve(entry, Failure(InputError.WRITE_FAILED))  # no-op if a fault or answer resolved it first
            return False
        if write.exception() is not None:
            log.debug("%s seq=%d write failed: %r", entry.kind, entry.seq, write.exception())
            self._resolve(entry, Failure(InputError.WRITE_FAILED))  # no-op if a fault or answer resolved it first
            return False
        entry.written_ns = time.perf_counter_ns()
        return not entry.final.done()

    async def _await_stage(self, entry: _Pending, evt: asyncio.Event, timeout: float) -> bool:
        """Wait for one answer of a PLAY or RELEASE_ALL (`evt`: its ACCEPTED or DONE). A miss is one tagged WARNING
        record (H160), then an ACK_TIMEOUT fault; a DONE with a status we cannot use has its own record (`_on_done`)
        and resolves the command first, so it returns above without a second one."""
        await self._wait_evt(entry, evt, timeout)
        if entry.final.done():
            return False
        if not evt.is_set():
            log.warning("seq=%d %s: no %s within %.2f s: treated as ACK_TIMEOUT", entry.seq, entry.kind,
                        "ACCEPTED" if evt is entry.accepted_evt else "DONE", timeout, extra={WARNING_KIND: MISSED})
            self._fault(InputError.ACK_TIMEOUT)
            self._resolve(entry, Failure(InputError.ACK_TIMEOUT))
            return False
        return True

    async def _play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
        if self._session is None:
            return Failure(InputError.NOT_CONNECTED)
        async with self._play_lock:
            session = self._session
            if session is None:
                return Failure(InputError.NOT_CONNECTED)
            deltas = [s.delta_100us for s in steps]
            if (len(steps) > MAX_STEPS or sum(deltas) > MAX_TOTAL_DELTA or any(d > MAX_STEP_DELTA for d in deltas)
                    or play_len(len(steps)) > session.mtu - 3):
                return Failure(InputError.TOO_LONG)
            seq = self._next_seq()
            encoded = encode_play(seq, steps)
            if not is_successful(encoded):
                log.error("PLAY not sent, schedule breaks a C1 shape rule: %s", encoded.failure())
                return Failure(InputError.REJECTED)
            entry = _Pending(_PLAY, seq, self._loop.create_future())
            self._pending[seq] = entry
            await self._before_write(seq)
            if entry.final.done():  # aborted by release_all() or failed by close()/LINK_LOST: never written
                self._resolve(entry, entry.final.result())
                return entry.final.result()
            entry.sent_ns = time.perf_counter_ns()
            entry.write_started = True
            if (await self._write(entry, session, encoded.unwrap())
                    and await self._await_stage(entry, entry.accepted_evt, ACCEPT_TIMEOUT_S)
                    and await self._await_stage(entry, entry.done_evt, sum(deltas) / 10_000 + DONE_MARGIN_S)):
                self._resolve(entry, Success(SendReport(seq, entry.sent_ns, entry.written_ns, entry.accepted_ns,
                                                        entry.done_ns, entry.accepted, entry.done)))
            return entry.final.result()

    async def _release_all(self) -> Result[SendReport, InputError]:
        """Pre-empts (PA-adj2-D1): never takes the play lock."""
        session = self._session
        if session is None:
            return Failure(InputError.NOT_CONNECTED)
        entry = self._register(_RELEASE)
        for other in list(self._pending.values()):
            if other.kind != _PLAY:
                continue
            if other.write_started:
                entry.covers.append(other)
            else:  # registered, parked before its write: it is never written
                self._resolve(other, Failure(InputError.ABORTED))
        entry.sent_ns = time.perf_counter_ns()
        entry.write_started = True
        if (await self._write(entry, session, encode_release_all(entry.seq))
                and await self._await_stage(entry, entry.done_evt, DONE_MARGIN_S)):
            self._resolve(entry, Success(SendReport(entry.seq, entry.sent_ns, entry.written_ns, None, entry.done_ns,
                                                    None, entry.done)))
        return entry.final.result()
