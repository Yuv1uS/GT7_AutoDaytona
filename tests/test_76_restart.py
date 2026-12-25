"""Deterministic offline tests for GT7 AutoGrind V7.6.5 pure-UDP ClubmanSharp restart."""

from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase

from core.config import load_config
from core.drive_trace import DriveTrace
from core.ledger import Cash
from core.loop import GrindLoop, LoopState
from core.restart_fsm import RestartState
from core.telemetry import decrypt_gt7_packet, encrypt_gt7_packet_for_test, parse_gt7_packet
from test_baseline import FakeClock, FakePad, FakeTelemetry, make_sample


def pkt(pkg: int, lap: int = 0, x: float = 0.0, **kwargs):
    defaults = dict(
        car_on_track=True,
        is_paused=False,
        is_loading=False,
        in_gear=True,
        car_id=137,
        field_size=20,
        gas_level=100.0,
        gas_capacity=100.0,
        time_of_day_ms=43200000,
        pre_race_start_pos=20,
    )
    if "on_track" in kwargs:
        kwargs["car_on_track"] = kwargs.pop("on_track")
    if "loading" in kwargs:
        kwargs["is_loading"] = kwargs.pop("loading")
    if "paused" in kwargs:
        kwargs["is_paused"] = kwargs.pop("paused")
    defaults.update(kwargs)
    return replace(make_sample(pkg=pkg, lap=lap), x=x, **defaults)


class FakePayoutObserver:
    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.queue: list[Cash] = []

    def push(self, cash: Cash) -> None:
        self.queue.append(cash)

    def drain_cash(self, receipt) -> bool:
        if self.mode == "crash":
            raise RuntimeError("OCR service hung / offline")
        if self.mode == "blocked_menu":
            # Simulates previous V7.6 bug where vision returned BlockedMenu during PRE_RACE
            return False
        if not self.queue or receipt is None:
            return False
        for c in self.queue:
            receipt.observe(c)
        self.queue.clear()
        return True

    def close(self) -> None:
        pass


class TelemetryV765Tests(TestCase):
    def test_parses_clubman_fields(self):
        plain = bytearray(296)
        struct.pack_into("<I", plain, 0x00, 0x47375330)
        struct.pack_into("<f", plain, 0x44, 34.5)
        struct.pack_into("<f", plain, 0x48, 35.0)
        struct.pack_into("<i", plain, 0x70, 999)
        struct.pack_into("<h", plain, 0x74, 31)
        struct.pack_into("<h", plain, 0x76, 30)
        struct.pack_into("<i", plain, 0x80, 50400000)
        struct.pack_into("<h", plain, 0x84, 20)
        struct.pack_into("<h", plain, 0x86, -1)
        struct.pack_into("<H", plain, 0x8E, 0x01)
        struct.pack_into("<i", plain, 0x124, 137)
        sample = parse_gt7_packet(decrypt_gt7_packet(encrypt_gt7_packet_for_test(bytes(plain))), now=1.0)
        assert sample is not None
        self.assertAlmostEqual(sample.gas_level, 34.5, places=3)
        self.assertAlmostEqual(sample.gas_capacity, 35.0, places=3)
        self.assertEqual(sample.field_size, -1)
        self.assertEqual(sample.car_id, 137)

    def test_drive_trace_header_has_v76_columns(self):
        for col in (
            "field_size",
            "car_id",
            "gas_level",
            "gas_capacity",
            "time_of_day_ms",
            "restart_state",
            "restart_elapsed",
            "last_menu_action",
            "transition_reason",
            "recovery_count",
        ):
            self.assertIn(col, DriveTrace.HEADER)


class PureUdpRestartTests(TestCase):
    def _make_loop(self, observer=None, stop_cfg_override=None):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = load_config(Path(tmp.name) / "cfg.json")
        if stop_cfg_override:
            cfg["stop"].update(stop_cfg_override)
        clock = FakeClock()
        tel = FakeTelemetry()
        pad = FakePad()
        stop = Event()
        logs: list[str] = []
        db_path = Path(tmp.name) / "sessions.db"
        loop = GrindLoop(
            cfg,
            tel,
            pad,
            stop,
            clock_fn=clock,
            log_fn=logs.append,
            db_path=db_path,
            observer=observer,
        )
        self.addCleanup(loop.close)
        loop._enter_racing(pkt(1, lap=30))
        loop.before.value = 1000000
        tel.sample = pkt(2, lap=31)
        loop.step()
        return loop, clock, tel, pad, stop, logs, db_path

    def _run_reference_script(self, observer):
        """Run identical UDP + clock timeline and capture exact (time, state) and (time, key) trace."""
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=observer)
        seq = 2
        key_timeline: list[tuple[float, str]] = []
        state_timeline: list[tuple[float, str]] = []
        last_state = loop._restart_fsm.state.value
        prev_taps = 0

        def step(dt: float, lap: int, **kw):
            nonlocal seq, last_state, prev_taps
            seq += 1
            clock.sleep(dt)
            tel.sample = pkt(seq, lap=lap, **kw)
            loop.step()
            cur_taps = [e[1] for e in pad.events if e[0] == "tap"]
            if len(cur_taps) > prev_taps:
                for k in cur_taps[prev_taps:]:
                    key_timeline.append((round(clock(), 3), k))
                prev_taps = len(cur_taps)
            cur_state = loop._restart_fsm.state.value if loop.state == LoopState.RESTARTING else loop.state.value
            if cur_state != last_state:
                state_timeline.append((round(clock(), 3), cur_state))
                last_state = cur_state

        # 1. RACE_RESULT: 2.0s on track -> presses Cross on 250ms cadence
        for _ in range(40):
            step(0.05, lap=31, on_track=True, field_size=20)
        # 2. Drop off track into REPLAY (field_size=20)
        for _ in range(32):
            step(0.05, lap=0, on_track=False, field_size=20)
        # 3. Exit REPLAY -> field_size=-1 -> POST_RACE
        if isinstance(observer, FakePayoutObserver) and observer.mode == "normal":
            observer.push(Cash(wallet=1426000))
            observer.push(Cash(wallet=1426000))
        for _ in range(60):
            step(0.05, lap=0, on_track=False, field_size=-1)
            if loop._restart_fsm.state == RestartState.RESTARTING:
                break
        # 4. Daytona brief 0.5s loading -> returns to PreRace menu (load=0, field=-1)
        for _ in range(10):
            step(0.05, lap=0, on_track=False, loading=True, field_size=-1)
        for _ in range(24):
            step(0.05, lap=0, on_track=False, loading=False, field_size=-1)
            if loop._restart_fsm.state == RestartState.PRE_RACE:
                break
        # 5. PRE_RACE runs ClubmanSharp Circle x6 -> Left x8 -> Right x1 -> Cross x1 -> WAIT_LAUNCH
        for _ in range(150):
            step(0.05, lap=0, on_track=False, loading=False, field_size=-1)
            if loop._restart_fsm.state == RestartState.WAIT_LAUNCH:
                break
        # 6. New race loading then 3 moving packets -> UDP Takeover into LAUNCH
        step(0.05, lap=0, on_track=False, loading=True, field_size=20)
        for i in range(4):
            step(0.05, lap=0, x=i * 2.0, on_track=True, loading=False, field_size=20)

        self.assertEqual(loop.state, LoopState.LAUNCH)
        return state_timeline, key_timeline

    def test_e2_identical_timeline_across_all_vision_modes(self):
        """E2 core criterion: vision off / OCR crash / BlockedMenu / normal produce identical timelines."""
        s_none, k_none = self._run_reference_script(observer=None)
        s_crash, k_crash = self._run_reference_script(observer=FakePayoutObserver("crash"))
        s_blocked, k_blocked = self._run_reference_script(observer=FakePayoutObserver("blocked_menu"))
        s_norm, k_norm = self._run_reference_script(observer=FakePayoutObserver("normal"))

        self.assertEqual(s_none, s_crash)
        self.assertEqual(s_none, s_blocked)
        self.assertEqual(s_none, s_norm)
        self.assertEqual(k_none, k_crash)
        self.assertEqual(k_none, k_blocked)
        self.assertEqual(k_none, k_norm)

    def test_skip_replay_and_direct_launch_after_retry(self):
        """RACE_RESULT -> POST_RACE (skip replay when field_size < 0) -> RESTARTING -> direct LAUNCH."""
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=None)
        seq = 2
        # car_on_track drops with field_size=-1 directly -> skips REPLAY
        seq += 1
        clock.sleep(0.05)
        tel.sample = pkt(seq, lap=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop._restart_fsm.state, RestartState.POST_RACE)
        self.assertEqual(loop.completed_races, 0)

        # POST_RACE registers race immediately (non-blocking) and runs Circle x5 -> Left -> Cross -> RESTARTING
        for _ in range(70):
            seq += 1
            clock.sleep(0.05)
            tel.sample = pkt(seq, lap=0, on_track=False, field_size=-1)
            loop.step()
            if loop._restart_fsm.state == RestartState.RESTARTING:
                break
        self.assertEqual(loop._restart_fsm.state, RestartState.RESTARTING)
        self.assertEqual(loop.completed_races, 1)

        # Retry launches directly (loading -> moving on track) without visiting PRE_RACE
        seq += 1
        clock.sleep(0.05)
        tel.sample = pkt(seq, lap=0, on_track=False, loading=True, field_size=20)
        loop.step()
        for i in range(4):
            seq += 1
            clock.sleep(0.05)
            tel.sample = pkt(seq, lap=0, x=i * 2.0, on_track=True, loading=False, field_size=20)
            loop.step()
        self.assertEqual(loop.state, LoopState.LAUNCH)
        self.assertEqual(loop._restart_fsm.pre_race_rounds, 0)

    def test_udp_freeze_drops_queue_and_ignores_stale_defaults(self):
        """Stale/lost/paused/loading UDP freezes keys and drops queued backlog."""
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=None)
        # Enter POST_RACE
        clock.sleep(0.05)
        tel.sample = pkt(3, lap=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop._restart_fsm.state, RestartState.POST_RACE)
        # Queue PostRace sequence
        clock.sleep(0.05)
        tel.sample = pkt(4, lap=0, on_track=False, field_size=-1)
        loop.step()
        self.assertTrue(loop._restart_fsm.scheduler.pending)

        # Simulate UDP stale (age > 0.6) -> freezes and drops pending queue
        tel.age = 1.2
        clock.sleep(1.5)
        loop.step()
        self.assertFalse(loop._restart_fsm.scheduler.pending)
        self.assertEqual([e for e in pad.events if e[0] == "tap"], [])

        # Simulate paused -> still frozen, no backlog burst
        tel.age = 0.0
        tel.sample = pkt(5, lap=0, on_track=False, paused=True, field_size=-1)
        clock.sleep(0.5)
        loop.step()
        self.assertEqual([e for e in pad.events if e[0] == "tap"], [])

    def test_stop_after_race_halts_at_post_race_with_zero_retry_keys(self):
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=None)
        loop.stop_after_event.set()
        clock.sleep(0.05)
        tel.sample = pkt(3, lap=0, on_track=False, field_size=-1)
        loop.step()
        clock.sleep(0.05)
        tel.sample = pkt(4, lap=0, on_track=False, field_size=-1)
        ok = loop.step()
        self.assertFalse(ok)
        self.assertEqual(loop.state, LoopState.STOPPED)
        self.assertEqual(loop.stop_reason, "safe_stop")
        self.assertEqual(loop.completed_races, 1)
        self.assertEqual([e for e in pad.events if e[0] == "tap"], [])

    def test_late_payout_backfill_without_blocking_restart(self):
        """Race settles immediately as Unknown at POST_RACE, then backfills when OCR arrives later."""
        obs = FakePayoutObserver("normal")
        loop, clock, tel, pad, _, _, db_path = self._make_loop(observer=obs)
        # Jump directly to POST_RACE with no OCR data yet -> settles immediately as Unknown, never blocks
        clock.sleep(0.05)
        tel.sample = pkt(3, lap=0, on_track=False, field_size=-1)
        loop.step()
        clock.sleep(0.05)
        tel.sample = pkt(4, lap=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop.completed_races, 1)
        self.assertEqual(loop.earned, 0)
        self.assertEqual(loop.unknown_count, 1)

        # Late wallet arrival during POST_RACE / RESTARTING -> backfills race #1 cleanly
        obs.push(Cash(wallet=1639000, clean_bonus=True))
        obs.push(Cash(wallet=1639000, clean_bonus=True))
        clock.sleep(0.05)
        tel.sample = pkt(5, lap=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop.earned, 639000)
        self.assertEqual(loop.unknown_count, 0)
        with closing(sqlite3.connect(db_path)) as db:
            rows = db.execute("SELECT number, earned, crb, source FROM races").fetchall()
        self.assertEqual(rows, [(1, 639000, 1, "wallet")])

    def test_recovery_and_total_timeout_abort_safely(self):
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=None)
        loop.cfg["macro"]["result_max_presses"] = 10
        loop.cfg["macro"]["max_recovery_rounds"] = 1
        loop.cfg["macro"]["total_restart_timeout_sec"] = 30.0
        loop._restart_fsm.start_post_finish(clock(), 30, 137, 20)
        seq = 10
        running = True
        for _ in range(400):
            seq += 1
            clock.sleep(0.10)
            tel.sample = pkt(seq, lap=31, on_track=True, field_size=20)
            running = loop.step()
            if not running:
                break
        self.assertFalse(running)
        self.assertEqual(loop.state, LoopState.STOPPED)
        self.assertIn(loop.stop_reason, ("recovery_exhausted", "restart_timeout"))

    def test_transient_lap_minus_one_glitch_enters_replay_not_post_race(self):
        """V7.7.1: 2-frame (lap=-1, field_size=-1) transition glitch must not skip REPLAY."""
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=None)
        # 2 transient glitch frames before Replay starts
        for seq in (3, 4):
            clock.sleep(0.02)
            tel.sample = pkt(seq, lap=-1, total_laps=-1, on_track=False, field_size=-1)
            loop.step()
            self.assertEqual(loop._restart_fsm.state, RestartState.RACE_RESULT)
        # Real Replay telemetry arrives 50ms later
        clock.sleep(0.03)
        tel.sample = pkt(5, lap=0, total_laps=30, on_track=False, field_size=20)
        loop.step()
        self.assertEqual(loop._restart_fsm.state, RestartState.REPLAY)
        # Even if POST_RACE is entered while still in Replay, it redirects to REPLAY before sending Circle
        loop._restart_fsm.state = RestartState.POST_RACE
        clock.sleep(0.05)
        tel.sample = pkt(6, lap=1, total_laps=30, on_track=False, field_size=20)
        loop.step()
        self.assertEqual(loop._restart_fsm.state, RestartState.REPLAY)
        self.assertEqual([e for e in pad.events if e[0] == "tap" and e[1] == "circle"], [])

    def test_mid_join_seeds_wallet_baseline_for_next_race(self):
        """V7.7.1: Mid-join Race 1 (before=None) seeds before.value from post-race wallet for Race 2."""
        from core.ledger import Receipt
        obs = FakePayoutObserver("normal")
        loop, clock, tel, pad, _, _, _ = self._make_loop(observer=obs)
        loop.before.value = None
        loop.pending = Receipt(None)
        loop.is_mid_join = True
        # Enter POST_RACE -> Race 1 settles as Unknown
        clock.sleep(0.05)
        tel.sample = pkt(3, lap=0, total_laps=0, on_track=False, field_size=-1)
        loop.step()
        clock.sleep(0.05)
        tel.sample = pkt(4, lap=0, total_laps=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop.completed_races, 1)
        self.assertEqual(loop.unknown_count, 1)
        # Post-race wallet arrives during backfill (earned still None because before was None)
        obs.push(Cash(wallet=5000000))
        obs.push(Cash(wallet=5000000))
        clock.sleep(0.05)
        tel.sample = pkt(5, lap=0, total_laps=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop.before.value, 5000000)

    def test_a1_fixed_reward_and_full_cycle_hourly_rate(self):
        """V7.7.2: Default 639,000 CR settles immediately without OCR; hourly includes restart time."""
        from core.ledger import Receipt
        loop, clock, tel, pad, _, _, db_path = self._make_loop(observer=None)
        loop.is_mid_join = True
        clock.sleep(1200.0)
        # Race 1 (mid-join): credits added to EARNED, excluded from full-cycle RATE
        tel.sample = pkt(3, lap=0, total_laps=0, on_track=False, field_size=-1)
        loop.step()
        clock.sleep(0.05)
        tel.sample = pkt(4, lap=0, total_laps=0, on_track=False, field_size=-1)
        loop.step()
        self.assertEqual(loop.completed_races, 1)
        self.assertEqual(loop.earned, 639000)
        self.assertEqual(loop.unknown_count, 0)
        self.assertEqual(loop.hourly, 0)
        self.assertIsNone(loop._observer)

        # Race 2 full cycle: 22.5s restart + 1595.0s race = 1617.5s total cycle
        clock.sleep(22.5)
        loop.is_mid_join = False
        clock.sleep(1595.0)
        loop.pending = Receipt(None)
        loop._settle()
        self.assertEqual(loop.completed_races, 2)
        self.assertEqual(loop.earned, 1278000)
        self.assertAlmostEqual(loop.full_seconds, 1617.55, places=2)
        self.assertEqual(loop.hourly, round(3600 * 639000 / 1617.55))
        with closing(sqlite3.connect(db_path)) as db:
            rows = db.execute("SELECT number, earned, crb, source FROM races ORDER BY number").fetchall()
        self.assertEqual(rows, [(1, 639000, 1, "fixed"), (2, 639000, 1, "fixed")])


class UserProfileInheritanceTests(TestCase):
    def test_v775_config_loads_beat_profile(self):
        root = Path(__file__).resolve().parents[1]
        cfg = load_config(root / "config.json")
        self.assertEqual(cfg["version"], "7.7.5")
        self.assertEqual(cfg["car"], "Beat")
