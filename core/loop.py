"""Main grind state machine for GT7 AutoGrind V7.6 (ClubmanSharp UDP Restart Architecture)."""

from __future__ import annotations

import datetime
import enum
import re
import sqlite3
import threading
import time
from typing import Any, Callable
import uuid

from core.config import active_profile
from core.drive_trace import DriveTrace
from core.driver import DaytonaDriver
from core.ledger import Receipt, StableValue, backfill_race, save_race
from core.paths import get_app_dir
from core.restart_fsm import RestartFSM, RestartState
from core.start_guard import Frame, VeyraReader
from core.vision_observer import PayoutObserver


class LoopState(enum.Enum):
    PRE_START = "PRE_START"
    LAUNCH = "LAUNCH"
    RACING = "RACING"
    RESTARTING = "RESTARTING"
    STOPPED = "STOPPED"


def _en_timing_msg(msg: str) -> str:
    """Format frozen timing.py log lines into concise English without modifying timing.py."""
    m = re.search(r"第\s*(\d+)\s*圈参考已更新，(\d+)\s*个", msg)
    if m:
        return f"[Timing] Lap {int(m.group(1)):02d} ref ({m.group(2)} pts)"
    m = re.search(r"(直道|弯道)提前接管，预计提前\s*(\d+)\s*ms", msg)
    if m:
        seg = "Straight" if m.group(1) == "直道" else "Corner"
        return f"[Timing] {seg} lead -{m.group(2)}ms"
    return msg


def _wait_interruptible(
    seconds: float,
    stop_event: threading.Event,
    sleep_fn: Callable[[float], None],
    check_fn: Callable[[], bool] | None = None,
    step_sec: float = 0.2,
) -> str:
    """Wait up to `seconds`, returning 'ok', 'stopped', or 'matched'."""
    remaining = max(0.0, float(seconds))
    while remaining > 0.0:
        if stop_event.is_set():
            return "stopped"
        if check_fn is not None and check_fn():
            return "matched"
        dt = min(step_sec, remaining)
        sleep_fn(dt)
        remaining -= dt
    if stop_event.is_set():
        return "stopped"
    if check_fn is not None and check_fn():
        return "matched"
    return "ok"


def run_anchor_retry(
    pad: Any,
    macro_cfg: dict[str, Any],
    stop_event: threading.Event,
    sleep_fn: Callable[[float], None] = time.sleep,
    log_fn: Callable[[str], None] = print,
    check_fn: Callable[[], bool] | None = None,
    confirm: bool = True,
) -> bool:
    """Manual anchor calibration helper: Circle/Right anchor -> Left to Retry -> optional Cross."""
    right_count = max(0, int(macro_cfg.get("anchor_right_count", 6)))
    left_steps = max(0, int(macro_cfg.get("retry_left_steps", 1)))
    dpad_interval = max(0.05, float(macro_cfg.get("dpad_interval_sec", 0.22)))
    confirm_count = max(1, int(macro_cfg.get("confirm_cross_count", 2)))
    confirm_wait = max(0.2, float(macro_cfg.get("confirm_wait_sec", 2.5)))

    mode_lbl = "Anchor+Confirm" if confirm else "Anchor cursor-only"
    conf_lbl = f" -> Cross x{confirm_count}" if confirm else ""
    log_fn(f"[Anchor] {mode_lbl}: Right x{right_count} -> Left x{left_steps}{conf_lbl}")

    for _ in range(right_count):
        if stop_event.is_set():
            return False
        if check_fn is not None and check_fn():
            return True
        pad.tap_button("right")
        if _wait_interruptible(dpad_interval, stop_event, sleep_fn, check_fn) == "stopped":
            return False

    for _ in range(left_steps):
        if stop_event.is_set():
            return False
        if check_fn is not None and check_fn():
            return True
        pad.tap_button("left")
        if _wait_interruptible(dpad_interval, stop_event, sleep_fn, check_fn) == "stopped":
            return False

    if not confirm:
        return not stop_event.is_set()

    for idx in range(confirm_count):
        if stop_event.is_set():
            return False
        if check_fn is not None and check_fn():
            return True
        pad.tap_button("cross")
        res = _wait_interruptible(confirm_wait, stop_event, sleep_fn, check_fn)
        if res == "stopped":
            return False
        if res == "matched":
            return True
        if idx + 1 < confirm_count:
            log_fn("[Anchor] Extra Cross tap to confirm start")

    return not stop_event.is_set()


class GrindLoop:
    """Single controller owner. UDP drives racing & post-race restart; vision is auxiliary."""

    def __init__(
        self,
        cfg: dict[str, Any],
        telemetry: Any,
        pad: Any,
        stop_event: threading.Event,
        *,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        log_fn: Callable[[str], None] = print,
        reader: Any = None,
        db_path: Any = None,
        observer: Any = None,
    ) -> None:
        self.cfg, self.telemetry, self.pad = cfg, telemetry, pad
        self.stop_event = stop_event
        self.clock_fn, self.sleep_fn, self.log_fn = clock_fn, sleep_fn, log_fn
        self.reader = reader
        self._observer = observer
        self._restart_fsm = RestartFSM(cfg["macro"], log_fn=log_fn)

        self._reset_at: float | None = None
        self._reset_packet: int | None = None
        self._car_id = 0
        self._field_size = 0
        self.db_path = db_path or get_app_dir() / "database" / "sessions.db"
        self.session = uuid.uuid4().hex
        self.state = LoopState.PRE_START
        now = self.clock_fn()
        self.state_entered_at = self.session_started_at = self.race_started_at = now
        self.stop_reason: str | None = None
        self.completed_races = self.earned = self.unknown_count = 0
        self.full_earned = self.full_seconds = 0.0
        self.cycle_start = now
        self.is_mid_join = False
        self.total_laps_seen = self.max_lap_seen = 0
        self.pause_event = threading.Event()
        self.stop_after_event = threading.Event()
        self._pause_start: float | None = None
        self._last_step_at: float | None = None
        self._telemetry_lost_since: float | None = None
        self._off_track_since: float | None = None
        self._stuck_since: float | None = None
        self._recover_until: float | None = None
        self._recover_count = 0
        self._reset_recovery()

        self.driver = DaytonaDriver(active_profile(cfg))
        self._last_r2 = self._last_steer = self._last_speed = 0.0
        self._last_nitrous = False
        self._last_gt7_acc = -1.0
        self._last_lap = self._last_total_laps = 0
        self._last_lap_ms = -1
        self._last_phase = "开赛检测"
        self.before = StableValue()
        self.pending: Receipt | None = None
        self._backfill: tuple[int, Receipt, bool] | None = None
        self.trace: DriveTrace | None = None
        self._vision = "none"
        self._backend = ""
        self._menu_action = ""
        self._menu_action_until = 0.0
        self._feedback_ok = False
        self._reset_pre_start(now)
        self._next_scan = now + 0.55

        self._deadline_ts: float | None = None
        clock = str(self._stop_cfg().get("stop_clock", "")).strip()
        if clock:
            hh, mm = map(int, clock.split(":"))
            current = datetime.datetime.now()
            deadline = current.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if deadline <= current:
                deadline += datetime.timedelta(days=1)
            self._deadline_ts = deadline.timestamp()

        if hasattr(telemetry, "trace_hook"):
            self.trace = DriveTrace(
                self.db_path.parent.parent / "traces"
                if db_path is None
                else self.db_path.parent / "traces"
            )
            telemetry.trace_hook = self.trace.record
            self.log_fn("[Trace] UDP packet trace enabled")

    def _publish(self) -> None:
        if self.trace:
            now = self.clock_fn()
            action = self._menu_action if now < self._menu_action_until else ""
            self.trace.output = (
                self.state.value,
                self._last_phase,
                self._vision,
                action,
                round(self._last_r2, 3),
                round(self._last_steer, 4),
                int(self._last_nitrous),
            )
            if self.state == LoopState.RESTARTING:
                self.trace.restart_diag = self._restart_fsm.diag_tuple(now)
            else:
                self.trace.restart_diag = ("", 0.0, "", "", self._restart_fsm.recovery_count)

    def _reset_pre_start(self, now: float) -> None:
        self._next_scan = now
        self._last_view: Any = None
        self._stable = 0
        self._moves = 0
        self._wakes = 0
        self._confirm_count = 0
        self._capture_errors = 0
        self._sent_at: float | None = None
        self._sent_packet: int | None = None
        self._first_sent_at: float | None = None
        self._last_hud_packet: Any = None
        self._hud_missed = False
        self._focus_sync = False
        self._menu_remounted = False
        self._zero_reported = False
        self._udp_warned = False
        self._vision = "none"

    def _reset_recovery(self) -> None:
        self._no_input_since: float | None = None
        self._last_retrigger_at = -1e9
        self._pad_attempts = 0
        self.no_input = False

    def _stop_cfg(self) -> dict[str, Any]:
        return self.cfg["stop"]

    def _macro_cfg(self) -> dict[str, Any]:
        return self.cfg["macro"]

    def _default_reward_cr(self) -> int:
        return max(0, int(self.cfg.get("payout", {}).get("default_reward_cr", 639000)))

    @staticmethod
    def _on_track(p: Any, age: float) -> bool:
        return (
            p is not None
            and age <= 0.6
            and p.car_on_track
            and not p.is_loading
            and 0 <= p.current_lap <= p.total_laps
            and p.total_laps > 0
        )

    def _neutral(self) -> None:
        self.pad.release_all()
        self._last_r2 = self._last_steer = 0.0
        self._last_nitrous = False
        self._reset_recovery()

    def _abort(self, reason: str, code: str) -> bool:
        self._restart_fsm.abort_and_clear()
        self._neutral()
        self.state = LoopState.STOPPED
        self.stop_reason = code
        self._last_phase = "已停止"
        self.log_fn(reason)
        return False

    def _begin_observer(self) -> None:
        if self._observer is not None or self._default_reward_cr() > 0:
            return
        try:
            if self.reader is None:
                self.reader = VeyraReader(self.cfg)
            if isinstance(self.reader, VeyraReader):
                self._observer = PayoutObserver(self.reader, interval_sec=0.55)
                self.reader = None
        except Exception as exc:
            self._observer = None
            self.log_fn(f"[Payout] Observer unavailable ({type(exc).__name__}); UDP restart continues unaffected")

    def _end_observer(self) -> None:
        if self._observer is not None:
            try:
                self._observer.close()
            except Exception:
                pass
            self._observer = None

    def _enter_racing(self, p: Any, from_restart: bool = False) -> None:
        now = self.clock_fn()
        self.state = LoopState.LAUNCH if p.current_lap == 0 else LoopState.RACING
        self._feedback_ok = False
        self._car_id, self._field_size = p.car_id, p.field_size
        self._reset_at = self._reset_packet = None
        if from_restart:
            self._drain_payout()
            if self._backfill is not None and self._backfill[1].after.value is not None:
                self.before.value = self._backfill[1].after.value
            self._backfill = None
            self._end_observer()
        self._launch_post = from_restart
        self._launch_packet = p.package_id
        self._launch_locked = False
        self.state_entered_at = self.race_started_at = self._last_step_at = now
        self._telemetry_lost_since = self._off_track_since = None
        self._stuck_since = self._recover_until = None
        self._recover_count = 0
        self._reset_recovery()
        self.total_laps_seen = p.total_laps
        self.max_lap_seen = p.current_lap
        self.is_mid_join = (
            not from_restart
            and self._sent_at is None
            and (p.current_lap > 1 or (p.current_lap == 1 and p.speed_kmh > 1))
        )
        self.driver = DaytonaDriver(active_profile(self.cfg), is_mid_join=self.is_mid_join)
        self._last_lap_ms = -1
        self._last_phase = "中途接管" if self.is_mid_join else "起步发车"
        if self.state == LoopState.LAUNCH:
            self._last_phase = "滚动发车"
            src = "UDP" if from_restart else "HUD"
            self.log_fn(f"[Launch] {src} ok; waiting Lap 1/{p.total_laps}")
        else:
            lbl = "Mid-join" if self.is_mid_join else "Launch"
            self.log_fn(f"[Race] {lbl} Lap {p.current_lap}/{p.total_laps}")
        self._next_scan = now + 1.8

    def _finish_race(self) -> bool:
        self._neutral()
        now = self.clock_fn()
        self.state = LoopState.RESTARTING
        self.state_entered_at = now
        self._last_phase = "完赛结算"
        self.pending = Receipt(self.before.value)
        self._backfill = None
        self.before = StableValue()
        self._begin_observer()
        self._restart_fsm.start_post_finish(
            now,
            total_laps=self.total_laps_seen,
            car_id=self._car_id,
            field_size=self._field_size,
        )
        self.log_fn("[Finish] Released controls; entering pure-UDP ClubmanSharp restart")
        return True

    def _limit(self) -> str | None:
        stop = self._stop_cfg()
        if self.stop_after_event.is_set():
            return "safe_stop"
        if stop["max_races"] and self.completed_races >= stop["max_races"]:
            return "max_races_reached"
        if stop.get("max_credits") and self.earned >= stop["max_credits"]:
            return "income_target"
        if stop["max_minutes"] and self.clock_fn() - self.session_started_at >= 60 * stop["max_minutes"]:
            return "time_target"
        if self._deadline_ts and time.time() >= self._deadline_ts:
            return "clock_target"
        return None

    def _drain_payout(self) -> None:
        """Drain asynchronous payout OCR samples without ever affecting restart control."""
        if self._observer is None:
            return
        try:
            target = self.pending if self.pending is not None else (
                self._backfill[1] if self._backfill is not None else None
            )
            if target is None:
                return
            if hasattr(self._observer, "drain_cash"):
                self._observer.drain_cash(target)
        except Exception:
            return
        if self._backfill is not None:
            race_no, receipt, partial = self._backfill
            if receipt.after.value is not None:
                self.before.value = receipt.after.value
            earned, source = receipt.resolve()
            if earned is not None:
                wallet = receipt.after.value
                try:
                    updated = backfill_race(
                        self.db_path,
                        session=self.session,
                        number=race_no,
                        earned=earned,
                        wallet=wallet,
                        bonus=receipt.bonus,
                        source=source,
                    )
                except (OSError, sqlite3.Error):
                    updated = False
                if updated:
                    self.unknown_count = max(0, self.unknown_count - 1)
                    self.earned += earned
                    if wallet is not None:
                        self.before.value = wallet
                    if not partial:
                        self.full_earned += earned
                    bonus = "CRB" if receipt.bonus else "no-CRB"
                    self.log_fn(
                        f"[Payout] Backfill | race={race_no} | earned={earned:,} CR ({source}, {bonus}) | "
                        f"total={self.earned:,} CR | rate={self.hourly:,} CR/h"
                    )
                    self._backfill = None

    def _settle(self) -> bool:
        if self.pending is not None:
            self._drain_payout()
            receipt = self.pending
            earned, source = receipt.resolve()
            wallet = receipt.after.value
            if earned is None and self._observer is None and self._default_reward_cr() > 0:
                earned = self._default_reward_cr()
                source = "fixed"
                receipt.bonus = True
            seconds = self.clock_fn() - self.cycle_start
            number = self.completed_races + 1
            try:
                inserted = save_race(
                    self.db_path,
                    session=self.session,
                    number=number,
                    car=self.cfg["car"],
                    laps=self.total_laps_seen,
                    seconds=seconds,
                    earned=earned,
                    wallet=wallet,
                    bonus=receipt.bonus,
                    source=source,
                    partial=self.is_mid_join,
                )
            except (OSError, sqlite3.Error):
                return self._abort("[Payout] Failed to save race ledger; stopping", "ledger_error")
            if not inserted:
                return self._abort("[Payout] Duplicate race settlement detected; stopping", "duplicate")
            self.completed_races = number
            self.unknown_count += int(earned is None)
            self.earned += earned or 0
            if wallet is not None:
                self.before.value = wallet
            if not self.is_mid_join:
                self.full_seconds += seconds
                self.full_earned += earned or 0
            value = f"{earned:,}" if earned is not None else "Unknown"
            bonus = "CRB" if receipt.bonus else "no-CRB"
            self.log_fn(
                f"[Payout] Race {number} | earned={value} CR ({source}, {bonus}) | "
                f"total={self.earned:,} CR | rate={self.hourly:,} CR/h"
            )
            self.pending = None
            self._backfill = (number, receipt, self.is_mid_join) if earned is None else None
            self.cycle_start = self.clock_fn()
        code = self._limit()
        if code:
            return self._abort(f"[Stop] Stop condition met ({code})", code)
        return True

    def _settle_nonblocking(self) -> bool:
        """Register race immediately at POST_RACE without ever blocking for OCR/wallet."""
        return self._settle()

    @property
    def hourly(self) -> int:
        return round(3600 * self.full_earned / self.full_seconds) if self.full_seconds > 0 else 0

    def _tap_pre_start(self, action: str, state: str, delay: float) -> None:
        if self.stop_event.is_set() or self.pause_event.is_set():
            return
        self._menu_action = action
        self._menu_action_until = self.clock_fn() + 0.18
        self._publish()
        self.pad.tap_button(action)
        sent = self.clock_fn()
        self._next_scan = sent + delay
        self._last_view = None
        self._stable = 0
        self.log_fn(f"[Menu] {state} -> {action}")

    def _step_restart(self, p: Any, age: float, now: float) -> bool:
        self._drain_payout()
        # Independent stop check in case late payout backfill hit max_credits target
        if self.pending is None:
            code = self._limit()
            if code:
                return self._abort(f"[Stop] Stop condition met ({code})", code)

        self._vision = "udp"
        outcome = self._restart_fsm.step(
            p=p,
            age=age,
            now=now,
            pad=self.pad,
            stop_event=self.stop_event,
            pause_event=self.pause_event,
            clock_fn=self.clock_fn,
            on_post_race_fn=self._settle_nonblocking,
        )
        self._last_phase = self._restart_fsm.phase_label()
        if self._restart_fsm.last_action and now - self._restart_fsm.last_action_at < 0.25:
            self._menu_action = self._restart_fsm.last_action.split(":")[-1]
            self._menu_action_until = self._restart_fsm.last_action_at + 0.25

        if self.state == LoopState.STOPPED:
            return False
        if outcome.kind == "takeover":
            if self.stop_event.is_set() or self.pause_event.is_set():
                return True
            self._vision = "udp"
            self._enter_racing(outcome.sample, from_restart=True)
            return self._step_racing(outcome.sample, age, now)
        if outcome.kind == "abort":
            if self.pending is not None:
                self._settle()
            if self.state != LoopState.STOPPED:
                return self._abort(outcome.message, outcome.code)
            return False
        return True

    def _step_pre_start(self, p: Any, age: float, now: float) -> bool:
        """Initial launch from pre-race menu or mid-race takeover."""
        macro = self._macro_cfg()
        if self._on_track(p, age) and p.current_lap == 0 and not self._zero_reported:
            self.log_fn(f"[Start] Lap 0/{p.total_laps} standby")
            self._zero_reported = True
        if self._sent_at is not None:
            if now - self._first_sent_at > float(macro["restart_wait_track_sec"]):
                return self._abort("[Start] Launch unverified; stopped", "start_timeout")
            if p is not None and age < 0.6 and p.is_loading:
                self._last_hud_packet = None
                return True
        elif now - self.state_entered_at > float(macro["start_timeout_sec"]):
            return self._abort("[Menu] No actionable pre-race menu; stopped", "menu_timeout")

        if now < self._next_scan:
            return True
        if self.reader is None:
            self.reader = VeyraReader(self.cfg)
        try:
            frame = self.reader.read(False)
        except Exception as exc:
            frame = Frame("capture_error", detail=f"OCR error {type(exc).__name__}")
        now = self.clock_fn()
        self._next_scan = now + 0.20

        if self.stop_event.is_set() or self.pause_event.is_set():
            return True
        current, latest_age = self.telemetry.get_latest()
        self._vision = frame.state
        backend = getattr(self.reader, "backend", "")
        if backend in ("PrintWindow", "WGC") and backend != self._backend:
            self._backend = backend
            self.log_fn(f"[Vision] Backend: {backend}")

        if frame.state == "hud":
            if current is None or latest_age > 0.6:
                if self._last_view != ("no_udp",):
                    self.log_fn("[Telemetry] HUD visible but no UDP")
                self._last_view = ("no_udp",)
                self._stable = 0
                self._last_hud_packet = None
                return True
            if (
                not self._on_track(current, latest_age)
                or current.is_paused
                or (
                    self._sent_at is not None
                    and (current.current_lap > 1 or current.package_id == self._sent_packet)
                )
            ):
                self._last_hud_packet = None
                self._stable = 0
                return True
            if current.current_lap == 0:
                self._hud_missed = False
                prev = self._last_hud_packet
                self._last_hud_packet = (current.package_id, current.total_laps, now)
                if (
                    prev is None
                    or prev[0] == current.package_id
                    or prev[1] != current.total_laps
                    or now - prev[2] > 3.0
                ):
                    self._stable = 0
                    self._last_phase = "验证发车"
                    return True
            self._focus_sync = self._sent_at is None
            self._enter_racing(current, from_restart=False)
            return self._step_racing(current, latest_age, now)

        if (
            frame.state != "unknown"
            or self._sent_at is None
            or not self._on_track(current, latest_age)
            or current.is_paused
            or current.current_lap != 0
            or self._hud_missed
        ):
            self._last_hud_packet = None
        self._hud_missed = True

        if frame.state == "capture_error":
            self._capture_errors += 1
            self._stable = 0
            self._next_scan = now + 0.6
            self.log_fn(f"[Vision] {frame.detail} ({self._capture_errors}/4)")
            if self._capture_errors >= 4:
                return self._abort("[Vision] Keep Veyra visible and unminimized", "capture_error")
            return True
        self._capture_errors = 0

        if frame.state in ("blocked", "other"):
            return self._abort("[Menu] Blocked or unexpected menu; stopped", "menu_blocked")
        if self._sent_at is not None and frame.state not in ("start", "wake", "animation"):
            if self._last_view is None or self._last_view[0] != frame.state:
                self.log_fn(f"[Vision] {frame.state} | verifying")
            self._last_view = (frame.state,)
            self._stable = 0
            return True

        self.before.push(frame.cash.wallet)
        state = frame.state
        self._last_phase = {"start": "开赛检测", "wake": "菜单唤醒"}.get(state, "等待画面")
        sig = (state, frame.action, frame.cash.paid, frame.cash.wallet, frame.pp)
        if self._last_view != sig:
            if not self._last_view or self._last_view[0] != state:
                self.log_fn(f"[Vision] {state}" + (f" / {frame.detail}" if frame.detail else ""))
            self._last_view = sig
            self._stable = 1
        else:
            self._stable += 1

        if state == "unknown" or self._stable < 2:
            return True
        if state in ("wake", "animation"):
            if self._sent_at is not None and (now - self._sent_at < 4.0 or self._on_track(current, latest_age)):
                return True
            if self._wakes < 2:
                self._wakes += 1
                self._tap_pre_start("r1", state, 1.2)
            return True
        if state != "start":
            return True
        if self.cfg["car"] == "Beat" and frame.pp is not None and frame.pp <= 300:
            return self._abort("[Setup] Low PP detected; switch to G491 first", "low_pp")
        if self._sent_at is not None and now - self._sent_at < 3.0:
            return True
        if frame.action == "cross":
            if current is None:
                if not self._udp_warned:
                    self.log_fn("[Telemetry] Waiting PS5 UDP before start")
                    self._udp_warned = True
                if now - self.state_entered_at > 12:
                    return self._abort("[Telemetry] No valid UDP received; staying in menu", "no_telemetry")
                return True
            if self._confirm_count >= 2 and not self._menu_remounted and self._sent_at is not None and now - self._sent_at >= 3:
                self._menu_remounted = True
                self.log_fn("[Pad] Menu stuck; reconnecting DS4")
                if not self.pad.reconnect(self.stop_event):
                    return self._abort("[Pad] Virtual DS4 reconnect failed", "pad_error")
                self._stable = 0
                return True
            if self._confirm_count >= max(2, int(macro["max_restart_rounds"]) + 1):
                return self._abort("[Menu] Pre-race confirm limit reached", "restart_timeout")
            self._confirm_count += 1
            if self._first_sent_at is None:
                self._first_sent_at = now
            self._sent_at = now
            self._sent_packet = current.package_id if current is not None else None
            self._tap_pre_start("cross", state, 0.42)
            self._last_phase = "等待发车"
            return True
        if self._moves >= 10:
            return self._abort("[Menu] Highlight unverified; stopped", "focus_missing")
        move = frame.action
        if not move:
            move = "left" if self._moves < 6 else "right"
        if move:
            self._moves += 1
            self._tap_pre_start(move, state, 0.30)
        return True

    def _leave_launch(self, now: float, reason: str) -> bool:
        self._neutral()
        self._launch_locked = False
        if self._launch_post:
            self.state = LoopState.RESTARTING
            self._begin_observer()
            self._restart_fsm._transition(RestartState.WAIT_LAUNCH, now, f"leave_launch:{reason}")
        else:
            self.state = LoopState.PRE_START
            self._last_hud_packet = self._last_view = None
            self._stable = 0
            self._next_scan = now + 0.1
        self._last_phase = "重新核实发车"
        self.log_fn(f"[Launch] Re-verifying ({reason})")
        return True

    def _valid_launch(self, p: Any, age: float) -> bool:
        return (
            self._on_track(p, age)
            and not p.is_paused
            and p.current_lap in (0, 1)
            and p.total_laps == self.total_laps_seen
        )

    def _lock_launch(self, p: Any) -> bool:
        if (
            not self._launch_locked
            and p.package_id != self._launch_packet
            and self._last_r2 > 0.95
            and p.in_gear
            and p.speed_kmh > 5
            and p.accelerator >= 0.05
        ):
            self._launch_locked = True
            self._vision = "udp"
            self.log_fn(f"[Launch] Rolling start {p.speed_kmh:.0f} km/h")
        return self._launch_locked

    def _step_launch(self, p: Any, age: float, now: float) -> bool:
        if now - self.race_started_at > float(self._macro_cfg()["start_timeout_sec"]):
            return self._abort("[Launch] Lap 0 did not advance; stopped", "start_timeout")
        if not self._valid_launch(p, age):
            return self._leave_launch(now, "telemetry left launch state")
        if p.current_lap == 1:
            self.state = LoopState.RACING
            return self._step_racing(p, age, now)
        if not self._lock_launch(p) and now >= self._next_scan:
            if self._launch_post:
                return self._leave_launch(now, "no launch throttle feedback")
            try:
                frame = self.reader.read(False)
            except Exception:
                frame = Frame("capture_error")
            now = self.clock_fn()
            self._next_scan = now + 1.8
            self._vision = frame.state
            p, age = self.telemetry.get_latest()
            if self.stop_event.is_set() or self.pause_event.is_set():
                self._neutral()
                return True
            if not self._valid_launch(p, age):
                return self._leave_launch(now, "UDP changed during check")
            if frame.state not in ("hud", "unknown", "wake", "animation"):
                return self._leave_launch(now, f"screen={frame.state}")
            if p.current_lap == 1:
                self.state = LoopState.RACING
            else:
                self._lock_launch(p)
        return self._step_racing(p, age, now)

    def _sync_input(self) -> None:
        if self.stop_event.is_set() or self.pause_event.is_set():
            return
        self._menu_action = "sync"
        self._menu_action_until = self.clock_fn() + 0.4
        self._publish()
        for button in ("right", "left"):
            if self.stop_event.is_set() or self.pause_event.is_set():
                return
            self.pad.tap_button(button, 0.085)
            self.sleep_fn(0.065)
        self.log_fn("[Pad] Woke input via D-pad")

    def _step_racing(self, p: Any, age: float, now: float) -> bool:
        if p is None or age > 0.6:
            self._neutral()
            if self._telemetry_lost_since is None:
                self._telemetry_lost_since = now
            elif now - self._telemetry_lost_since > 5.0:
                return self._abort("[Telemetry] UDP lost >5s; stopped", "telemetry_timeout")
            return True
        self._telemetry_lost_since = None

        if p.is_paused and p.car_on_track and not p.is_loading:
            self._neutral()
            self._reset_at = self._off_track_since = None
            return True

        if self.total_laps_seen > 0 and p.current_lap > self.total_laps_seen:
            if (
                p.current_lap == self.total_laps_seen + 1
                and p.total_laps == self.total_laps_seen
                and self.max_lap_seen == self.total_laps_seen
            ):
                return self._finish_race()
            return self._abort("[Race] Unexpected lap count; stopped", "session_changed")
        if self.max_lap_seen >= self.total_laps_seen > 1 and p.current_lap in (-1, 0, 1):
            self._neutral()
            if self._reset_at is None:
                self._reset_at, self._reset_packet = now, p.package_id
            elif now - self._reset_at >= 0.30 and p.package_id != self._reset_packet:
                return self._finish_race()
            return True
        self._reset_at = None

        if not p.car_on_track or p.is_loading:
            self._neutral()
            if self._off_track_since is None:
                self._off_track_since = now
            off_elapsed = now - self._off_track_since
            if self.total_laps_seen > 0 and self.max_lap_seen >= self.total_laps_seen:
                if off_elapsed >= 1.0:
                    return self._finish_race()
            elif self.max_lap_seen == 0:
                start_timeout = float(self._macro_cfg().get("start_timeout_sec", 45.0))
                if off_elapsed >= start_timeout:
                    return self._abort("[Start] Lap 0 transition timeout", "start_timeout")
            elif off_elapsed >= 3.0:
                return self._abort("[Stop] Left track before finish; stopped", "early_exit")
            return True
        self._off_track_since = None

        if p.total_laps > 0 and p.total_laps != self.total_laps_seen:
            return self._abort("[Race] Total laps changed; stopped", "session_changed")
        if p.current_lap < 0 or (self.max_lap_seen > 0 and p.current_lap < self.max_lap_seen):
            return self._abort("[Race] Lap regressed; stopped", "session_changed")

        raw_last_ms = getattr(p, "last_ms", -1)
        if 20000 < raw_last_ms < 300000:
            self._last_lap_ms = raw_last_ms
        prev_max_lap = self.max_lap_seen
        if p.current_lap > prev_max_lap and prev_max_lap >= 1:
            if 20000 < raw_last_ms < 300000:
                self.log_fn(f"[Lap] Lap {prev_max_lap:02d} | {raw_last_ms/1000:.3f}s")
            if self._recover_count or self.no_input:
                self.driver.timing.invalidate()
            msg = self.driver.lap_finished(prev_max_lap, p.last_ms, self._recover_count > 0 or self.no_input)
            if msg:
                self.log_fn(_en_timing_msg(msg))
        self.max_lap_seen = max(self.max_lap_seen, p.current_lap)
        if prev_max_lap == 0 and self.max_lap_seen >= 1:
            self.log_fn(f"[FSM] Started Lap {p.current_lap}/{self.total_laps_seen}")

        dt = min(0.25, max(0.0, now - self._last_step_at)) if self._last_step_at is not None else 0.0
        self._last_step_at = now

        if self._recover_until is not None:
            if now < self._recover_until:
                if self._recover_until - now > 1.0:
                    self._neutral()
                else:
                    self.pad.set_driving(0.6, -0.15, False)
                    self._last_r2 = 0.6
                    self._last_steer = -0.15
                    self._last_nitrous = False
                self._last_phase = "脱困中"
                return True
            self._recover_until = None
            self._stuck_since = None

        if p.current_lap >= 1 and p.speed_kmh < 15.0 and not self.no_input:
            if self._stuck_since is None:
                self._stuck_since = now
            elif now - self._stuck_since >= 8.0:
                self._recover_count += 1
                if self._recover_count > 3:
                    return self._abort("[Recovery] Wall stuck >3x; stopped", "stuck_limit")
                self._recover_until = now + 1.2
                self._neutral()
                self._last_phase = "脱困中"
                self.log_fn(f"[Recovery] Wall escape {self._recover_count}/3")
                return True
        else:
            self._stuck_since = None

        if self._focus_sync:
            self._focus_sync = False
            if not getattr(self.pad, "dry_run", False) and p.accelerator < 0.05 and (
                p.speed_kmh < 30 or self._pad_attempts >= 2
            ):
                self._sync_input()
                return True

        throttle, steer, boost, phase = self.driver.step(p, dt)
        if self.driver.timing.message:
            self.log_fn(_en_timing_msg(self.driver.timing.message))
        if self.stop_event.is_set() or self.pause_event.is_set():
            self._neutral()
            return True
        try:
            self.pad.set_driving(throttle, steer, boost)
        except Exception:
            if self._pad_attempts >= 2:
                return self._abort("[Pad] Controller write failed", "pad_error")
            return self._remount()
        self._last_r2, self._last_steer, self._last_nitrous, self._last_phase = (
            throttle,
            steer,
            boost,
            phase,
        )
        if getattr(self.pad, "dry_run", False):
            return True
        if p.accelerator >= 0.05:
            if not self._feedback_ok and now - self.race_started_at >= 0.15:
                self._feedback_ok = True
                self.log_fn(f"[Drive] Lap {p.current_lap} | Gas {p.accelerator:.0%} | {p.speed_kmh:.0f} km/h")
            if self.no_input:
                self.log_fn("[Pad] UDP throttle restored")
            self._reset_recovery()
        elif (
            self.state == LoopState.LAUNCH
            and not self._launch_locked
            and not p.in_gear
            and now - self.race_started_at < 8.0
        ):
            self._no_input_since = None
        elif throttle > 0.95 and p.accelerator >= 0:
            if self._no_input_since is None:
                self._no_input_since = now
            if now - self._no_input_since >= 1.5 and now - self._last_retrigger_at >= 3.0:
                self.no_input = True
                self._last_retrigger_at = now
                if self._pad_attempts == 0:
                    self._pad_attempts = 1
                    self.log_fn("[Pad] Zero throttle; retrigger R2")
                    if p.speed_kmh < 30 or self.is_mid_join:
                        self._sync_input()
                    if not self.stop_event.is_set() and not self.pause_event.is_set():
                        self.pad.retrigger_r2(throttle, steer, boost)
                elif self._pad_attempts == 1:
                    return self._remount()
                else:
                    return self._abort("[Pad] No throttle after reconnect; stopped", "pad_unresponsive")
        return True

    def _remount(self) -> bool:
        self._pad_attempts = 2
        self._last_retrigger_at = self.clock_fn()
        self._last_r2 = self._last_steer = 0.0
        self._last_nitrous = False
        self._focus_sync = True
        self.log_fn("[Pad] Reconnecting virtual DS4")
        if not self.pad.reconnect(self.stop_event):
            return self._abort(
                "[Pad] Cancelled or failed to attach DS4",
                "external_stop" if self.stop_event.is_set() else "pad_error",
            )
        return True

    def update_live_profile(self, updates: dict[str, Any]) -> None:
        active_profile(self.cfg).update(updates)
        self.driver.update_profile(updates)

    def step(self) -> bool:
        try:
            return self._step()
        finally:
            self._publish()

    def _step(self) -> bool:
        if self.state == LoopState.STOPPED:
            return False
        if self.stop_event.is_set():
            return self._abort("[Stop] Controls released", "external_stop")
        now = self.clock_fn()
        if self.pause_event.is_set():
            if self._pause_start is None:
                self._pause_start = now
                self._neutral()
            return True
        if self._pause_start is not None:
            delay = now - self._pause_start
            self.state_entered_at += delay
            if self.state == LoopState.RESTARTING:
                self._restart_fsm.on_pause_resume(delay)
            if self._sent_at is not None:
                self._sent_at += delay
                self._first_sent_at += delay
            self.race_started_at += delay
            self._pause_start = self._stuck_since = self._recover_until = None
            self._stable = 0

        p, age = self.telemetry.get_latest()
        if p is not None and age <= 0.6:
            self._last_gt7_acc = p.accelerator
            self._last_lap = p.current_lap
            self._last_total_laps = p.total_laps
            self._last_speed = p.speed_kmh
        else:
            self._last_gt7_acc = -1.0

        if self.state == LoopState.LAUNCH:
            return self._step_launch(p, age, now)
        if self.state == LoopState.RACING:
            return self._step_racing(p, age, now)
        if self.state == LoopState.RESTARTING:
            return self._step_restart(p, age, now)
        return self._step_pre_start(p, age, now)

    def close(self) -> None:
        try:
            self._neutral()
        finally:
            if self.trace:
                self.telemetry.trace_hook = None
                self.trace.close()
                if self.trace.failed or self.trace.dropped:
                    self.log_fn(f"[Trace] err={int(self.trace.failed)} drop={self.trace.dropped}")
                self.trace = None
            self._end_observer()
            if self.reader is not None:
                self.reader.close()
                self.reader = None

    def run(self) -> None:
        try:
            while self.step():
                self.sleep_fn(0.05)
        finally:
            self.close()

    def snapshot_stats(self) -> dict[str, Any]:
        now = self.clock_fn()
        return {
            "state": self.state.value,
            "restart_state": self._restart_fsm.state.value if self.state == LoopState.RESTARTING else "",
            "phase": self._last_phase,
            "earned": self.earned,
            "hourly": self.hourly,
            "unknown_count": self.unknown_count,
            "completed_races": self.completed_races,
            "max_races": int(self._stop_cfg().get("max_races", 0)),
            "r2_out": self._last_r2,
            "gt7_acc": self._last_gt7_acc,
            "no_input": self.no_input,
            "dry_run": bool(getattr(self.pad, "dry_run", False)),
            "steer_out": self._last_steer,
            "nitrous_out": self._last_nitrous,
            "current_lap": self._last_lap,
            "total_laps": self._last_total_laps,
            "speed_kmh": self._last_speed,
            "race_elapsed_sec": max(0.0, now - self.race_started_at),
            "session_elapsed_sec": max(0.0, now - self.session_started_at),
            "paused": self.pause_event.is_set(),
            "stop_after": self.stop_after_event.is_set(),
            "last_lap_ms": self._last_lap_ms,
        }
