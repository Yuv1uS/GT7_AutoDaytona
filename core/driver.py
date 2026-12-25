"""Daytona car-compatible driving engine (launch pass, corner relief with yaw guard, straight nitrous)."""

from __future__ import annotations

from typing import Any

from core.telemetry import TelemetrySample
from core.timing import PhaseTiming


def _clamp_steer(pct: float) -> float:
    return max(-1.0, min(1.0, float(pct) / 100.0))


class DaytonaDriver:
    """Stateless-coordinate physics-driven controller compatible with S660, Beat, and custom setups."""

    def __init__(self, profile: dict[str, Any], is_mid_join: bool = False) -> None:
        self.profile = dict(profile)
        self.is_mid_join = is_mid_join
        self.timing = PhaseTiming()
        self.yaw_ema = 0.0
        self._has_yaw = False
        self.in_corner = False
        self._switch_sec = 0.0
        self._exit_ramp = False
        self.launch_elapsed = 0.0
        self._rolling = False
        self._nos_active = False
        self.phase = "待命"
        self._steer = 0.
        self._corner_delta = 0.
        self._reference = None
        self._batch = []
        self._finished_scan = False
        self._skip_lap = is_mid_join
        self._invalid_lap = False

    def update_profile(self, updates: dict[str, Any]) -> None:
        self.profile.update(updates)
        if updates.keys() & {"corner_entry_ms", "corner_exit_ms"}:
            self.timing.expected = None
            self._switch_sec = 0.
        self._corner_delta = 0.
        self._finished_scan = False
        self._reference = None
        self._batch.clear()
        self._skip_lap = True

    def lap_finished(self, lap, milliseconds, invalid=False):
        """Compare pairs of flying laps, adjusting by less than a stick byte per step."""
        skip = self._skip_lap or self._invalid_lap or invalid
        self._skip_lap = self._invalid_lap = False
        base = self.profile.get("corner_steer_pct", 0)
        if (not self.profile.get("adaptive_corner") or self._finished_scan or
                base < 1 or lap <= 1 or self.profile.get("nitrous_mode") != "关闭"):
            return None
        if skip or not 20000 < milliseconds < 300000:
            self._batch.clear()
            if self._corner_delta < 0:
                self._corner_delta = min(0., self._corner_delta + .5)
                self._finished_scan = True
                return "[Steer] 本圈出现异常，恢复上一组弯道转向"
            return None
        self._batch.append(milliseconds)
        if len(self._batch)<2:
            return None
        score=sum(self._batch)/len(self._batch)
        self._batch.clear()
        if self._reference is not None and score > self._reference-100:
            self._corner_delta += .5
            self._finished_scan=True
            change="未稳定提速，回退"
        else:
            self._reference=score
            if self._corner_delta<=-1 or base+self._corner_delta<1:
                self._finished_scan=True
                change="已保留较快设置"
            else:
                self._corner_delta-=.5
                change="试减右舵"
        return f"[Steer] 两圈平均 {score/1000:.3f} s，{change}，弯道 {base+self._corner_delta:+.1f}%"

    def _smooth(self,target,dt):
        if not self.profile.get("progressive_steer"):
            return target
        # Only accelerate the transition out of a confirmed corner.
        limit = (0.55 if self._exit_ramp else 0.14) * max(dt, 0.0)
        if abs(target - self._steer) <= limit:
            self._steer = target
            self._exit_ramp = False
        else:
            self._steer += limit if target > self._steer else -limit
        return self._steer

    def _want_nitrous(self, allowed: bool, speed: float) -> bool:
        if not allowed or speed < 80.0:
            self._nos_active = False
            return False
        cap = float(self.profile.get("nitrous_max_kmh", 0) or 0)
        if cap <= 0.0:
            self._nos_active = True
            return True
        if self._nos_active:
            self._nos_active = speed < cap
        else:
            self._nos_active = speed < cap - 5.0
        return self._nos_active

    def step(self, sample: TelemetrySample, dt: float) -> tuple[float, float, bool, str]:
        """Compute (throttle, steer, nitrous, phase) for the current telemetry frame."""
        dt = max(0.0, min(0.25, float(dt)))
        raw_yaw = float(getattr(sample, "yaw_rate", 0.0))
        if not self._has_yaw:
            self.yaw_ema = raw_yaw
            self._has_yaw = True
        else:
            self.yaw_ema = 0.25 * raw_yaw + 0.75 * self.yaw_ema

        yaw_abs = abs(self.yaw_ema)
        enter_th = float(self.profile.get("corner_yaw_enter", 0.055))
        exit_th = float(self.profile.get("corner_yaw_exit", 0.035))
        self.timing.observe(sample, yaw_abs, enter_th, exit_th, dt)
        delay_key = "corner_exit_ms" if self.in_corner else "corner_entry_ms"
        fallback = 100 if self.in_corner else 0
        delay_ms = max(-1000, min(1000, int(self.profile.get(delay_key, fallback))))
        crossing = yaw_abs <= exit_th if self.in_corner else yaw_abs >= enter_th
        early = self.timing.predict(sample, self.in_corner, delay_ms, dt)
        if early or (crossing and self.timing.expected is None):
            self._switch_sec += dt
            if early or self._switch_sec * 1000 + 1e-6 >= max(0, delay_ms):
                self.in_corner = not self.in_corner
                self._switch_sec = 0.0
                self._exit_ramp = not self.in_corner
        else:
            self._switch_sec = 0.0

        if sample.current_lap>=1 and (yaw_abs>.38 or sample.speed_kmh<55 and sample.current_lap>1):
            self._invalid_lap=True
        if sample.current_lap == 0:
            # Standing grid behind the timing line can still report zero after GO.
            # 换挡时短暂无挡或断油，保持已经建立的起跑转向和氮气请求。
            self._rolling = bool(self.profile.get("progressive_steer") and sample.speed_kmh>5
                            and (self._rolling or (sample.in_gear and sample.accelerator>=.05)))
            if not self._rolling:
                self._steer = 0.
                self._nos_active = False
                self.phase = "滚动发车"
                return 1.0, 0.0, False, self.phase

        nitrous_mode = str(self.profile.get("nitrous_mode", "直道"))
        speed = float(sample.speed_kmh)

        launch_sec = max(0.0, float(self.profile.get("launch_sec", 3.5)))
        if not self.is_mid_join and sample.current_lap <= 1 and launch_sec > 0.0 and self.launch_elapsed < launch_sec:
            if speed > 5.0:
                self.launch_elapsed += dt
            steer = _clamp_steer(float(self.profile.get("launch_steer_pct", 5.0)))
            if self.profile.get("progressive_steer"):
                steer *= min(1.,max(.15,speed/85.))
            nitrous = self._want_nitrous(
                bool(self.profile.get("launch_nitrous", True)) and nitrous_mode != "关闭",
                speed,
            )
            self._exit_ramp = False
            self.phase = "起跑避让"
            return 1.0, self._smooth(steer,dt), nitrous, self.phase

        corner_pct = float(self.profile.get("corner_steer_pct", -3.0)) + self._corner_delta
        guard = float(self.profile.get("corner_yaw_guard", 0.15))
        # The guard must still work while the entry timer is running.
        if yaw_abs >= guard and (corner_pct < 0 or self.profile.get("progressive_steer")):
            self._steer = 0.0
            self._exit_ramp = False
            self.phase = "弯道护栏回正"
            return 1.0, 0.0, self._want_nitrous(nitrous_mode == "全程", speed), self.phase

        if self.in_corner:
            steer = _clamp_steer(corner_pct)
            self.phase = "弯道减阻"
            nitrous = self._want_nitrous(nitrous_mode == "全程", speed)
            return 1.0, self._smooth(steer,dt), nitrous, self.phase

        steer = _clamp_steer(float(self.profile.get("straight_steer_pct", 0.0)))
        nitrous = self._want_nitrous(nitrous_mode in ("直道", "全程"), speed)
        self.phase = "直道加速"
        return 1.0, self._smooth(steer,dt), nitrous, self.phase
