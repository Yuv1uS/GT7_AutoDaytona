"""Pure UDP-driven ClubmanSharp restart state machine for GT7 AutoGrind V7.6.5.

Strict architecture invariants:
1. Sole control inputs: GT7 UDP telemetry, current phase memory, monotonic clock, and user stop/pause signals.
2. Zero vision/OCR coupling: no vision parameters, no visual veto, no visual shortcuts, no wallet waits.
3. PS5 default ClubmanSharp timings: Hold 50ms, ShortDelay 250ms, LongDelay 1000ms.
4. Non-blocking interruptible input scheduler; freezes and drops stale queued keys on UDP loss/pause/loading.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import enum
from typing import Any, Callable

from core.restart import LaunchProof


class RestartState(enum.Enum):
    IDLE = "IDLE"
    RACE_RESULT = "RACE_RESULT"
    REPLAY = "REPLAY"
    POST_RACE = "POST_RACE"
    RESTARTING = "RESTARTING"
    PRE_RACE = "PRE_RACE"
    WAIT_LAUNCH = "WAIT_LAUNCH"
    RECOVERY = "RECOVERY"
    STOPPED = "STOPPED"


@dataclass(frozen=True)
class ScheduledAction:
    button: str  # "cross", "circle", "left", "right", "wait"
    hold_sec: float
    after_delay_sec: float
    reason: str


@dataclass(frozen=True)
class RestartOutcome:
    kind: str  # "continue", "takeover", "abort"
    code: str = ""
    message: str = ""
    sample: Any = None


class InputScheduler:
    """Non-blocking interruptible DS4 button sequence runner."""

    def __init__(self) -> None:
        self._queue: deque[ScheduledAction] = deque()
        self._ready_at: float = 0.0

    def enqueue(self, action: ScheduledAction) -> None:
        self._queue.append(action)

    def extend(self, actions: list[ScheduledAction]) -> None:
        self._queue.extend(actions)

    def clear(self) -> None:
        self._queue.clear()
        self._ready_at = 0.0

    def delay_by(self, delta: float) -> None:
        if self._ready_at > 0.0:
            self._ready_at += delta

    @property
    def pending(self) -> bool:
        return bool(self._queue)

    def tick(
        self,
        now: float,
        pad: Any,
        stop_event: Any,
        pause_event: Any,
        clock_fn: Callable[[], float],
    ) -> ScheduledAction | None:
        if not self._queue or now < self._ready_at:
            return None
        if stop_event.is_set() or pause_event.is_set():
            return None
        action = self._queue.popleft()
        if action.button == "wait":
            self._ready_at = now + max(0.0, action.after_delay_sec)
            return action
        pad.tap_button(action.button, hold_sec=action.hold_sec)
        done_at = clock_fn()
        self._ready_at = done_at + max(0.0, action.after_delay_sec)
        return action


class RestartFSM:
    """Pure UDP-primary post-race restart controller (ClubmanSharp v1.3.2 adapted for Daytona)."""

    def __init__(
        self,
        macro_cfg: dict[str, Any],
        log_fn: Callable[[str], None] = print,
    ) -> None:
        self.cfg = macro_cfg
        self.log_fn = log_fn
        self.state = RestartState.IDLE
        self.scheduler = InputScheduler()
        self.proof: LaunchProof | None = None

        self.finish_at: float = 0.0
        self.state_entered_at: float = 0.0
        self.last_action: str = ""
        self.last_action_at: float = 0.0
        self.transition_reason: str = ""

        self.total_presses: int = 0
        self.result_presses: int = 0
        self.replay_rounds: int = 0
        self.pre_race_rounds: int = 0
        self.recovery_count: int = 0

        self._post_race_registered: bool = False
        self._post_race_queued: bool = False
        self._pre_race_armed: bool = False
        self._first_confirm_logged: bool = False
        self._first_launch_logged: bool = False
        self._menu_settled_since: float | None = None
        self._freeze_reason: str = ""
        self._recovery_target: RestartState = RestartState.POST_RACE
        self._total_laps: int = 0

    # --- PS5 ClubmanSharp v1.3.2 reference timings ---

    @property
    def short_delay(self) -> float:
        return max(0.10, float(self.cfg.get("short_delay_ms", 250)) / 1000.0)

    @property
    def long_delay(self) -> float:
        return max(0.30, float(self.cfg.get("long_delay_ms", 1000)) / 1000.0)

    @property
    def key_hold(self) -> float:
        return max(0.04, min(0.15, float(self.cfg.get("key_hold_ms", 50)) / 1000.0))

    @property
    def result_max_presses(self) -> int:
        return max(10, int(self.cfg.get("result_max_presses", 100)))

    @property
    def replay_max_rounds(self) -> int:
        return max(1, int(self.cfg.get("replay_max_rounds", 4)))

    @property
    def pre_race_max_rounds(self) -> int:
        return max(1, int(self.cfg.get("pre_race_max_rounds", 5)))

    @property
    def post_race_circles(self) -> int:
        return max(1, int(self.cfg.get("post_race_circle_count", 5)))

    @property
    def pre_race_circles(self) -> int:
        return max(1, int(self.cfg.get("pre_race_circle_count", 6)))

    @property
    def pre_race_lefts(self) -> int:
        return max(1, int(self.cfg.get("pre_race_left_count", 8)))

    @property
    def max_recovery_rounds(self) -> int:
        return max(1, int(self.cfg.get("max_recovery_rounds", 2)))

    @property
    def total_timeout_sec(self) -> float:
        return max(30.0, float(self.cfg.get("total_restart_timeout_sec", 90.0)))

    def phase_label(self) -> str:
        return {
            RestartState.IDLE: "IDLE",
            RestartState.RACE_RESULT: "RESULTS",
            RestartState.REPLAY: "REPLAY",
            RestartState.POST_RACE: "POST_RACE",
            RestartState.RESTARTING: "RESTARTING",
            RestartState.PRE_RACE: "PRE_RACE",
            RestartState.WAIT_LAUNCH: "WAIT_LAUNCH",
            RestartState.RECOVERY: "RECOVERY",
            RestartState.STOPPED: "STOPPED",
        }.get(self.state, "RESTARTING")

    def diag_tuple(self, now: float) -> tuple[str, float, str, str, int]:
        elapsed = round(max(0.0, now - self.finish_at), 3) if self.finish_at > 0 else 0.0
        return (
            self.state.value,
            elapsed,
            self.last_action,
            self.transition_reason,
            self.recovery_count,
        )

    def on_pause_resume(self, delay: float) -> None:
        self.finish_at += delay
        self.state_entered_at += delay
        self.scheduler.clear()
        self._menu_settled_since = None
        if self.proof is not None:
            self.proof.clear()

    def abort_and_clear(self) -> None:
        self.scheduler.clear()
        self.state = RestartState.STOPPED

    def _log(self, event: str, now: float, detail: str = "") -> None:
        total = max(0.0, now - self.finish_at) if self.finish_at > 0 else 0.0
        stage = max(0.0, now - self.state_entered_at) if self.state_entered_at > 0 else 0.0
        suffix = f" | {detail}" if detail else ""
        self.log_fn(f"[Restart] {event} | +{total:.3f}s | stage={stage:.3f}s{suffix}")

    def _transition(self, target: RestartState, now: float, reason: str, p: Any = None) -> None:
        prev = self.state
        self.scheduler.clear()
        self.state = target
        self.state_entered_at = now
        self.transition_reason = reason
        self._menu_settled_since = None
        self._freeze_reason = ""
        if target == RestartState.POST_RACE:
            self._post_race_queued = False
        if target == RestartState.PRE_RACE:
            self._pre_race_armed = False
        udp_info = ""
        if p is not None:
            udp_info = (
                f" | udp=lap:{p.current_lap}/{p.total_laps},trk:{int(p.car_on_track)},"
                f"load:{int(p.is_loading)},pause:{int(p.is_paused)},fld:{p.field_size}"
            )
        self._log("Transition", now, f"{prev.value} -> {target.value} | reason={reason}{udp_info}")

    def start_post_finish(
        self,
        now: float,
        total_laps: int,
        car_id: int,
        field_size: int,
    ) -> None:
        self.finish_at = now
        self.state_entered_at = now
        self.state = RestartState.RACE_RESULT
        self.scheduler.clear()
        self.proof = LaunchProof(total_laps, car_id, field_size)
        self._total_laps = total_laps

        self.last_action = ""
        self.last_action_at = 0.0
        self.transition_reason = "finish_detected"
        self.total_presses = 0
        self.result_presses = 0
        self.replay_rounds = 0
        self.pre_race_rounds = 0
        self.recovery_count = 0

        self._post_race_registered = False
        self._post_race_queued = False
        self._pre_race_armed = False
        self._first_confirm_logged = False
        self._first_launch_logged = False
        self._menu_settled_since = None
        self._freeze_reason = ""

        # ClubmanSharp RaceResult starts with ShortDelay (250ms) before first Cross
        self.scheduler.enqueue(
            ScheduledAction("wait", 0.0, self.short_delay, "result_initial_delay")
        )
        self._log("Finish", now, f"total_laps={total_laps} car_id={car_id} field_size={field_size}")

    def _run_scheduled(
        self,
        now: float,
        pad: Any,
        stop_event: Any,
        pause_event: Any,
        clock_fn: Callable[[], float],
    ) -> ScheduledAction | None:
        done = self.scheduler.tick(now, pad, stop_event, pause_event, clock_fn)
        if done is not None and done.button != "wait":
            self.total_presses += 1
            self.last_action = f"{self.state.value}:{done.button}"
            self.last_action_at = clock_fn()
            if self.state == RestartState.RACE_RESULT and not self._first_confirm_logged:
                self._first_confirm_logged = True
                self._log("FirstConfirm", self.last_action_at, f"key={done.button} n={self.total_presses} reason={done.reason}")
            else:
                self._log("Key", self.last_action_at, f"state={self.state.value} key={done.button} n={self.total_presses} reason={done.reason}")
        return done

    @staticmethod
    def _fresh_udp(p: Any, age: float) -> bool:
        return p is not None and 0.0 <= age <= 0.6

    def _freeze_inputs(self, now: float, reason: str) -> None:
        had_pending = self.scheduler.pending
        if had_pending:
            self.scheduler.clear()
        if self._freeze_reason != reason:
            self._freeze_reason = reason
            dropped = " dropped_queue=1" if had_pending else ""
            self._log("Freeze", now, f"state={self.state.value} reason={reason}{dropped}")

    def _enter_recovery(self, now: float, reason: str, p: Any, fresh: bool) -> RestartOutcome:
        if self.recovery_count >= self.max_recovery_rounds:
            self.scheduler.clear()
            self.state = RestartState.STOPPED
            self.transition_reason = f"recovery_exhausted:{reason}"
            self._log(
                "Abort",
                now,
                f"reason=recovery_exhausted detail={reason} presses={self.total_presses} recovery={self.recovery_count}",
            )
            return RestartOutcome(
                "abort",
                code="recovery_exhausted",
                message=f"[Restart] Recovery budget exhausted ({self.recovery_count}/{self.max_recovery_rounds}): {reason}",
            )
        self.recovery_count += 1
        self._transition(RestartState.RECOVERY, now, reason, p if fresh else None)

        # Pure UDP recovery routing (aligned to ClubmanSharp Stuck_Replay / Stuck_PostRace / Stuck_PreRace)
        in_replay = (
            fresh
            and not p.car_on_track
            and not p.is_loading
            and p.field_size >= 0
            and p.total_laps > 0
        )
        in_menu = fresh and not p.car_on_track and not p.is_loading and p.field_size < 0

        if in_replay:
            self._recovery_target = RestartState.POST_RACE
            actions = [
                ScheduledAction("right", self.key_hold, self.short_delay, f"stuck_replay_right_{i+1}")
                for i in range(10)
            ]
            actions.append(ScheduledAction("cross", self.key_hold, self.long_delay, "stuck_replay_exit"))
            self.scheduler.extend(actions)
            self._log("Recovery", now, f"round={self.recovery_count} plan=Stuck_Replay")
        elif in_menu:
            self._recovery_target = RestartState.RESTARTING
            actions = [ScheduledAction("wait", 0.0, self.long_delay, "stuck_post_wait")]
            actions.extend(
                ScheduledAction("circle", self.key_hold, self.short_delay, f"stuck_post_circle_{i+1}")
                for i in range(self.post_race_circles)
            )
            actions.append(ScheduledAction("left", self.key_hold, self.short_delay, "stuck_post_left"))
            actions.append(ScheduledAction("cross", self.key_hold, self.long_delay, "stuck_post_retry"))
            self.scheduler.extend(actions)
            self._log("Recovery", now, f"round={self.recovery_count} plan=Stuck_PostRace")
        else:
            self._recovery_target = RestartState.WAIT_LAUNCH
            actions = [ScheduledAction("wait", 0.0, self.long_delay, "stuck_pre_wait")]
            actions.extend(
                ScheduledAction("circle", self.key_hold, self.short_delay, f"stuck_pre_circle_{i+1}")
                for i in range(self.pre_race_circles)
            )
            actions.extend(
                ScheduledAction("left", self.key_hold, self.short_delay, f"stuck_pre_left_{i+1}")
                for i in range(self.pre_race_lefts)
            )
            actions.append(ScheduledAction("right", self.key_hold, self.short_delay, "stuck_pre_right"))
            actions.append(ScheduledAction("cross", self.key_hold, self.long_delay, "stuck_pre_start"))
            self.scheduler.extend(actions)
            self._log("Recovery", now, f"round={self.recovery_count} plan=Stuck_PreRace")

        return RestartOutcome("continue")

    def step(
        self,
        p: Any,
        age: float,
        now: float,
        pad: Any,
        stop_event: Any,
        pause_event: Any,
        clock_fn: Callable[[], float],
        on_post_race_fn: Callable[[], bool],
    ) -> RestartOutcome:
        """Advance pure-UDP restart state machine by one non-blocking tick.

        on_post_race_fn() registers the completed race once (non-blocking, never waits for OCR/wallet)
        and returns True if allowed to continue to next race, or False if a stop condition was hit.
        """
        if self.state in (RestartState.IDLE, RestartState.STOPPED):
            return RestartOutcome("continue")

        # 1. Global restart total timeout guard
        if self.finish_at > 0 and (now - self.finish_at) > self.total_timeout_sec:
            self.scheduler.clear()
            self.state = RestartState.STOPPED
            self.transition_reason = "total_restart_timeout"
            self._log(
                "Abort",
                now,
                f"reason=total_restart_timeout presses={self.total_presses} recovery={self.recovery_count}",
            )
            return RestartOutcome(
                "abort",
                code="restart_timeout",
                message=f"[Restart] Total restart timeout ({self.total_timeout_sec:.0f}s) exceeded",
            )

        fresh = self._fresh_udp(p, age)

        # 2. Fast UDP launch takeover check in RESTARTING / PRE_RACE / WAIT_LAUNCH
        # Never triggers in RACE_RESULT (still reporting finished lap on track) or REPLAY.
        if self.state in (RestartState.RESTARTING, RestartState.PRE_RACE, RestartState.WAIT_LAUNCH):
            if self.proof is not None and self.proof.action and fresh:
                ready = self.proof.feed(p, age, now)
                if self.proof.samples and not self._first_launch_logged:
                    self._first_launch_logged = True
                    self._log(
                        "FirstPacket",
                        now,
                        f"lap={p.current_lap}/{p.total_laps} kmh={p.speed_kmh:.1f} fld={p.field_size}",
                    )
                if ready:
                    self.scheduler.clear()
                    self._log(
                        "Takeover",
                        now,
                        f"source=UDP lap={p.current_lap}/{p.total_laps} kmh={p.speed_kmh:.1f} "
                        f"presses={self.total_presses} pre_rounds={self.pre_race_rounds} recovery={self.recovery_count}",
                    )
                    self.state = RestartState.IDLE
                    return RestartOutcome("takeover", sample=p)

        # 3. Freeze inputs on UDP loss/stale, pause, or loading (never replay backlog after resume)
        if not fresh:
            self._menu_settled_since = None
            self._freeze_inputs(now, "udp_stale_or_lost")
            return RestartOutcome("continue")
        if p.is_paused:
            self._menu_settled_since = None
            self._freeze_inputs(now, "udp_paused")
            return RestartOutcome("continue")
        if p.is_loading:
            self._menu_settled_since = None
            self._freeze_inputs(now, "udp_loading")
            if self.state == RestartState.PRE_RACE:
                self._transition(RestartState.WAIT_LAUNCH, now, "udp_loading_from_pre_race", p)
            return RestartOutcome("continue")
        self._freeze_reason = ""

        # 4. State-specific pure-UDP transitions & fixed sequences
        if self.state == RestartState.RACE_RESULT:
            if not p.car_on_track:
                if p.field_size < 0 and p.current_lap == -1:
                    # GT7 emits a 1-2 frame (lap=-1, field_size=-1) transition glitch before Replay starts
                    return RestartOutcome("continue")
                if p.field_size < 0:
                    self._transition(RestartState.POST_RACE, now, "udp_off_track_menu", p)
                else:
                    self._transition(RestartState.REPLAY, now, "udp_off_track_replay", p)
                return RestartOutcome("continue")

            if not self.scheduler.pending:
                if self.result_presses >= self.result_max_presses:
                    return self._enter_recovery(now, "result_press_budget_exhausted", p, fresh)
                self.result_presses += 1
                self.scheduler.enqueue(
                    ScheduledAction(
                        "cross",
                        self.key_hold,
                        self.short_delay,
                        f"result_continue_{self.result_presses}",
                    )
                )
            self._run_scheduled(now, pad, stop_event, pause_event, clock_fn)
            return RestartOutcome("continue")

        if self.state == RestartState.REPLAY:
            if p.field_size < 0:
                self._transition(RestartState.POST_RACE, now, "udp_field_size_negative", p)
                return RestartOutcome("continue")

            if not self.scheduler.pending:
                if self.replay_rounds >= self.replay_max_rounds:
                    return self._enter_recovery(now, "replay_exit_exhausted", p, fresh)
                self.replay_rounds += 1
                self.scheduler.extend(
                    [
                        ScheduledAction("wait", 0.0, self.long_delay, f"replay_wait_in_{self.replay_rounds}"),
                        ScheduledAction("cross", self.key_hold, self.short_delay, f"replay_hud_{self.replay_rounds}"),
                        ScheduledAction("cross", self.key_hold, self.long_delay, f"replay_exit_{self.replay_rounds}"),
                    ]
                )
            self._run_scheduled(now, pad, stop_event, pause_event, clock_fn)
            return RestartOutcome("continue")

        if self.state == RestartState.POST_RACE:
            if not p.car_on_track and p.field_size >= 0 and p.total_laps > 0:
                self._transition(RestartState.REPLAY, now, "udp_still_in_replay", p)
                return RestartOutcome("continue")
            if not self._post_race_registered:
                self._post_race_registered = True
                if not on_post_race_fn():
                    self.scheduler.clear()
                    self.state = RestartState.STOPPED
                    self.transition_reason = "stop_condition_met"
                    return RestartOutcome("continue")

            if not self._post_race_queued:
                self._post_race_queued = True
                actions = [ScheduledAction("wait", 0.0, self.long_delay, "post_race_long_delay")]
                actions.extend(
                    ScheduledAction("circle", self.key_hold, self.short_delay, f"post_circle_{i+1}")
                    for i in range(self.post_race_circles)
                )
                actions.append(ScheduledAction("left", self.key_hold, self.short_delay, "post_left_to_retry"))
                actions.append(ScheduledAction("cross", self.key_hold, self.short_delay, "post_click_retry"))
                self.scheduler.extend(actions)

            done = self._run_scheduled(now, pad, stop_event, pause_event, clock_fn)
            if done is not None and done.reason == "post_click_retry":
                if self.proof is not None:
                    self.proof.arm("retry", p)
                self._first_launch_logged = False
                self._transition(RestartState.RESTARTING, now, "retry_sent", p)
            elif not self.scheduler.pending and self._post_race_queued:
                # Re-arm if queue was dropped by transient UDP freeze before Retry Cross fired
                self._post_race_queued = False
            return RestartOutcome("continue")

        if self.state == RestartState.RESTARTING:
            if p.car_on_track and p.current_lap in (0, 1):
                self._transition(RestartState.WAIT_LAUNCH, now, "udp_car_on_track", p)
                return RestartOutcome("continue")

            if not p.car_on_track and p.field_size < 0:
                if self._menu_settled_since is None:
                    self._menu_settled_since = now
                elif (now - self._menu_settled_since) >= 0.8:
                    self._transition(RestartState.PRE_RACE, now, "udp_menu_settled_after_retry", p)
                    return RestartOutcome("continue")
            else:
                self._menu_settled_since = None

            if (now - self.state_entered_at) >= 15.0:
                return self._enter_recovery(now, "restarting_timeout", p, fresh)
            return RestartOutcome("continue")

        if self.state == RestartState.PRE_RACE:
            if p.car_on_track and p.current_lap in (0, 1):
                if self.proof is not None and not self.proof.action:
                    self.proof.arm("start", p)
                self._transition(RestartState.WAIT_LAUNCH, now, "udp_entered_track", p)
                return RestartOutcome("continue")

            if not self.scheduler.pending:
                if self._pre_race_armed:
                    self._pre_race_armed = False
                    self._transition(RestartState.WAIT_LAUNCH, now, "pre_race_start_sent", p)
                    return RestartOutcome("continue")
                if self.pre_race_rounds >= self.pre_race_max_rounds:
                    return self._enter_recovery(now, "pre_race_retries_exhausted", p, fresh)
                self.pre_race_rounds += 1
                actions = [ScheduledAction("wait", 0.0, self.long_delay, f"pre_wait_in_{self.pre_race_rounds}")]
                actions.extend(
                    ScheduledAction("circle", self.key_hold, self.short_delay, f"pre_circle_{i+1}")
                    for i in range(self.pre_race_circles)
                )
                actions.extend(
                    ScheduledAction("left", self.key_hold, self.short_delay, f"pre_left_{i+1}")
                    for i in range(self.pre_race_lefts)
                )
                actions.append(ScheduledAction("right", self.key_hold, self.short_delay, "pre_right_to_start"))
                actions.append(ScheduledAction("cross", self.key_hold, self.short_delay, "pre_click_start"))
                actions.append(ScheduledAction("wait", 0.0, self.long_delay, f"pre_wait_out_{self.pre_race_rounds}"))
                self.scheduler.extend(actions)

            done = self._run_scheduled(now, pad, stop_event, pause_event, clock_fn)
            if done is not None and done.reason == "pre_click_start":
                if self.proof is not None:
                    self.proof.arm("start", p)
                self._first_launch_logged = False
                self._pre_race_armed = True
            return RestartOutcome("continue")

        if self.state == RestartState.WAIT_LAUNCH:
            elapsed = now - self.state_entered_at
            wait_limit = float(self.cfg.get("restart_wait_track_sec", 45.0))

            if not p.car_on_track and p.field_size < 0:
                if self._menu_settled_since is None:
                    self._menu_settled_since = now
                elif (now - self._menu_settled_since) >= 1.2:
                    if self.pre_race_rounds < self.pre_race_max_rounds:
                        self._transition(RestartState.PRE_RACE, now, "wait_launch_menu_settled", p)
                        return RestartOutcome("continue")
                    return self._enter_recovery(now, "wait_launch_stuck_in_menu", p, fresh)
            else:
                self._menu_settled_since = None

            if elapsed >= wait_limit:
                return self._enter_recovery(now, "wait_launch_timeout", p, fresh)
            return RestartOutcome("continue")

        if self.state == RestartState.RECOVERY:
            if p.car_on_track and p.current_lap in (0, 1):
                if self.proof is not None:
                    self.proof.arm("start", None)
                self._transition(RestartState.WAIT_LAUNCH, now, "recovery_detected_track", p)
                return RestartOutcome("continue")

            self._run_scheduled(now, pad, stop_event, pause_event, clock_fn)
            if not self.scheduler.pending:
                target = self._recovery_target
                if target in (RestartState.RESTARTING, RestartState.WAIT_LAUNCH) and self.proof is not None:
                    self.proof.arm("start", p)
                self._transition(target, now, f"recovery_done_to_{target.value}", p)
            return RestartOutcome("continue")

        return RestartOutcome("continue")
