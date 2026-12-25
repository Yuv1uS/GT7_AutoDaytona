"""Unit tests for GT7 AutoGrind V7.5."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import threading
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from core.config import active_profile, load_config, save_config
from core.driver import DaytonaDriver
from core.loop import GrindLoop, LoopState, run_anchor_retry
from core.pad import VirtualDS4Controller
from core.recorder import TelemetryRecorder
from core.start_guard import classify, Frame
from core.telemetry import (
    TelemetrySample,
    decrypt_gt7_packet,
    encrypt_gt7_packet_for_test,
    parse_gt7_packet,
)
from ui.dashboard import Dashboard


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += max(0.0, float(dt))


class FakeTelemetry:
    def __init__(self) -> None:
        self.sample: TelemetrySample | None = None
        self.age: float = 0.0

    def get_latest(self) -> tuple[TelemetrySample | None, float]:
        return self.sample, self.age


class FakePad:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.events: list[tuple[object, ...]] = []
        self.drives: list[tuple[float, float, bool]] = []
        self.retriggers: list[tuple[float, float, bool]] = []
        self.released = 0

    def ensure_ready(self, wait_sec: float = 0.6) -> None:
        pass

    def tap_button(self, name: str, hold_sec: float = 0.12) -> None:
        self.events.append(("tap", name))

    def set_driving(self, throttle: float, steer_right: float, use_nitrous: bool) -> None:
        sig = (round(throttle, 3), round(steer_right, 3), bool(use_nitrous))
        self.drives.append(sig)
        self.events.append(("drive", *sig))

    def retrigger_r2(self, throttle: float, steer_right: float, use_nitrous: bool) -> None:
        self.retriggers.append((throttle, steer_right, use_nitrous))

    def release_all(self) -> None:
        self.released += 1
        self.events.append(("release",))


@dataclass
class MockBox:
    text: str
    nx: float
    ny: float
    nw: float = 0.10
    nh: float = 0.04
    is_selected: bool = False


def make_sample(
    *,
    pkg: int = 1,
    lap: int = 1,
    total_laps: int = 30,
    speed_kmh: float = 120.0,
    yaw_rate: float = 0.0,
    car_on_track: bool = True,
    is_paused: bool = False,
    is_loading: bool = False,
    accelerator: float = 1.0,
) -> TelemetrySample:
    return TelemetrySample(
        timestamp=0.0,
        package_id=pkg,
        speed_kmh=speed_kmh,
        rpm=6000.0,
        gear=4,
        current_lap=lap,
        total_laps=total_laps,
        car_on_track=car_on_track,
        is_paused=is_paused,
        is_loading=is_loading,
        in_gear=True,
        yaw_rate=yaw_rate,
        accelerator=accelerator,
    )


class TestBaseline(unittest.TestCase):
    def test_config_dual_car_profiles_and_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text('{"car": "Beat", "ps5": {"ip": "192.168.7.99"}}', encoding="utf-8")
            loaded = load_config(cfg_path)
            self.assertEqual(loaded["version"], "7.7.5")
            self.assertEqual(loaded["car"], "Beat")
            self.assertEqual(active_profile(loaded)["nitrous_mode"], "直道")
            self.assertEqual(loaded["profiles"]["S660"]["nitrous_mode"], "直道")
            self.assertEqual(loaded["profiles"]["S660"]["nitrous_max_kmh"], 240)
            self.assertFalse(loaded["macro"]["anchor_confirm"])
            loaded["profiles"]["S660"]["corner_steer_pct"] = -4.0
            save_config(cfg_path, loaded)
            reloaded = load_config(cfg_path)
            self.assertEqual(reloaded["profiles"]["S660"]["corner_steer_pct"], -4.0)

    def test_telemetry_roundtrip_and_accelerator(self) -> None:
        plain = bytearray(296)
        struct.pack_into("<f", plain, 0x3C, 7200.0)
        struct.pack_into("<f", plain, 0x4C, 50.0)
        struct.pack_into("<h", plain, 0x74, 3)
        struct.pack_into("<h", plain, 0x76, 30)
        struct.pack_into("<H", plain, 0x8E, 1)
        plain[0x91] = 204
        plain[0x92] = 0
        enc = encrypt_gt7_packet_for_test(bytes(plain))
        dec = decrypt_gt7_packet(enc)
        sample = parse_gt7_packet(dec, now=1.0)
        self.assertIsNotNone(sample)
        assert sample is not None
        self.assertEqual(sample.current_lap, 3)
        self.assertAlmostEqual(sample.speed_kmh, 180.0, places=1)
        self.assertAlmostEqual(sample.accelerator, 204 / 255.0, places=3)

    def test_driver_launch_corner_guard_and_straight_nitrous(self) -> None:
        cfg = load_config(Path("nonexistent_v7_cfg.json"))
        cfg["car"]="S660"
        drv = DaytonaDriver(active_profile(cfg), is_mid_join=False)

        # Lap 0 rolling start
        t, s, n, ph = drv.step(make_sample(lap=0, speed_kmh=100.0, yaw_rate=0.0), 0.05)
        self.assertEqual((t, s, n, ph), (1.0, 0.0, False, "滚动发车"))

        # Lap 1 launch pass: right steer +5%, nitrous allowed >= 80 km/h
        t, s, n, ph = drv.step(make_sample(lap=1, speed_kmh=180.0, yaw_rate=0.01), 0.1)
        self.assertEqual((t, round(s, 3), n, ph), (1.0, 0.05, True, "起跑避让"))

        # Advance past launch_sec=3.5s
        for _ in range(40):
            drv.step(make_sample(lap=1, speed_kmh=210.0, yaw_rate=0.005), 0.1)

        # Straight: steer 0%, nitrous ON
        t, s, n, ph = drv.step(make_sample(lap=1, speed_kmh=230.0, yaw_rate=0.002), 0.05)
        self.assertEqual((t, round(s, 3), n, ph), (1.0, 0.0, True, "直道加速"))

        # Enter corner: yaw >= 0.055 -> gentle left -3%, nitrous OFF
        for _ in range(8):
            t, s, n, ph = drv.step(make_sample(lap=1, speed_kmh=160.0, yaw_rate=0.09), 0.05)
        self.assertEqual((t, round(s, 3), n, ph), (1.0, -0.03, False, "弯道减阻"))

        # Corner yaw guard: yaw >= 0.15 -> pull steer back to 0%
        for _ in range(10):
            t, s, n, ph = drv.step(make_sample(lap=1, speed_kmh=150.0, yaw_rate=0.22), 0.05)
        self.assertEqual((t, round(s, 3), n, ph), (1.0, 0.0, False, "弯道护栏回正"))

        # Exit corner: |yaw| <= 0.035 for >= 0.3s -> back to straight nitrous ON
        for _ in range(20):
            t, s, n, ph = drv.step(make_sample(lap=1, speed_kmh=185.0, yaw_rate=0.002), 0.05)
        self.assertEqual((t, round(s, 3), n, ph), (1.0, 0.0, True, "直道加速"))

    def test_driver_nitrous_speed_cap_hysteresis(self) -> None:
        cfg = load_config(Path("nonexistent_v7_cfg.json"))
        cfg["car"]="S660"
        prof = active_profile(cfg)
        prof["nitrous_max_kmh"] = 240
        drv = DaytonaDriver(prof, is_mid_join=True)

        # Below 235 -> ON
        _, _, n1, _ = drv.step(make_sample(lap=2, speed_kmh=230.0, yaw_rate=0.0), 0.05)
        self.assertTrue(n1)
        # Reaches 241 -> OFF
        _, _, n2, _ = drv.step(make_sample(lap=2, speed_kmh=241.0, yaw_rate=0.0), 0.05)
        self.assertFalse(n2)
        # Drops to 238 (still >= 235) -> stays OFF
        _, _, n3, _ = drv.step(make_sample(lap=2, speed_kmh=238.0, yaw_rate=0.0), 0.05)
        self.assertFalse(n3)
        # Drops to 234 (< 235) -> back ON
        _, _, n4, _ = drv.step(make_sample(lap=2, speed_kmh=234.0, yaw_rate=0.0), 0.05)
        self.assertTrue(n4)

    def test_anchor_retry_move_only_skips_cross(self) -> None:
        pad = FakePad()
        stop = threading.Event()
        ok = run_anchor_retry(
            pad,
            {"anchor_right_count": 3, "retry_left_steps": 1, "dpad_interval_sec": 0.05},
            stop,
            sleep_fn=lambda _s: None,
            confirm=False,
        )
        self.assertTrue(ok)
        self.assertEqual([e[1] for e in pad.events if e[0] == "tap"], ["right", "right", "right", "left"])

    def test_low_speed_stuck_recovery_and_limit(self) -> None:
        clock = FakeClock()
        tel = FakeTelemetry()
        tel.sample = make_sample(lap=2, total_laps=30, speed_kmh=10.0, accelerator=1.0, car_on_track=True)
        pad = FakePad()
        stop = threading.Event()
        cfg = load_config(Path("nonexistent_v7_cfg.json"))
        loop = GrindLoop(cfg, tel, pad, stop, clock_fn=clock, sleep_fn=clock.sleep,
                         reader=SimpleNamespace(read=lambda _:Frame("hud")))
        clock.sleep(1)
        loop.step()  # enter RACING

        # 3 rounds of 8s stuck + 1.2s recovery -> 4th stuck aborts with stuck_limit
        for round_idx in range(4):
            for _ in range(42):  # 8.4s at 0.2s steps
                clock.sleep(0.2)
                alive = loop.step()
                if not alive:
                    self.assertEqual(round_idx, 3)
                    self.assertEqual(loop.stop_reason, "stuck_limit")
                    return
            # Finish 1.2s recovery
            for _ in range(7):
                clock.sleep(0.2)
                self.assertTrue(loop.step())
        self.fail("Expected stuck_limit abort")

    def test_driver_on_real_recorded_lap2_if_present(self) -> None:
        rec_path = Path(
            Path(__file__).resolve().parents[2] / "GT7_AutoGrind_V5/release52/GT7_AutoGrind_V5/recordings/udp_20261214_154908.jsonl"
        )
        if not rec_path.exists():
            self.skipTest("real recording file not present")
        cfg = load_config(Path("nonexistent_v7_cfg.json"))
        drv = DaytonaDriver(active_profile(cfg), is_mid_join=True)
        phases: dict[str, int] = {}
        prev_t: float | None = None
        for line in rec_path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["lap"] != 2:
                continue
            dt = 0.016 if prev_t is None else max(0.0, row["t"] - prev_t)
            prev_t = row["t"]
            sample = make_sample(
                lap=2,
                speed_kmh=row["spd"],
                yaw_rate=row["yaw"],
                accelerator=row["acc"],
            )
            _, _, _, ph = drv.step(sample, dt)
            phases[ph] = phases.get(ph, 0) + 1
        total = sum(phases.values())
        self.assertGreater(total, 4000)
        straight_ratio = phases.get("直道加速", 0) / total
        corner_ratio = (phases.get("弯道减阻", 0) + phases.get("弯道护栏回正", 0)) / total
        self.assertTrue(0.25 <= straight_ratio <= 0.60, f"straight_ratio={straight_ratio}")
        self.assertTrue(0.35 <= corner_ratio <= 0.75, f"corner_ratio={corner_ratio}")

    def test_start_focus(self):
        start = MockBox("开始",0.2,.85)
        selected = MockBox("开始",.2,.85,is_selected=True)
        peer = MockBox("车辆设置",.4,.85,is_selected=True)
        self.assertEqual(classify([selected]).action,"cross")
        self.assertEqual(classify([start,peer]).action,"left")
        self.assertFalse(classify([selected,peer]).action)
        self.assertFalse(classify([MockBox("世界地图",.5,.5,is_selected=True)]).action)

    def test_loop_pre_start_mid_join_lap0_retrigger_and_restart(self):
        clock, tel, pad = FakeClock(), FakeTelemetry(), FakePad()
        tel.sample = make_sample(lap=0,total_laps=0,car_on_track=False)
        cfg=load_config(Path("nonexistent_v7_cfg.json"))
        cfg["macro"]["post_finish_wait_sec"]=0
        frames = iter([Frame("start","cross")]*2+[Frame("hud")]*3+[Frame("retry","cross")]*2+[Frame("hud")])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        loop=GrindLoop(cfg,tel,pad,threading.Event(),clock_fn=clock,
            reader=SimpleNamespace(read=lambda post: next(frames)),db_path=Path(folder.name)/"races.db")
        for i in range(2):
            clock.sleep(1)
            self.assertTrue(loop.step())
        self.assertEqual(pad.events,[("tap","cross")])
        # Enter lap 0 then loading for 4s (must NOT abort as early_exit)
        tel.sample = make_sample(pkg=2,lap=0, total_laps=30, speed_kmh=0.0, car_on_track=True)
        clock.sleep(.6)
        self.assertTrue(loop.step())
        tel.sample = make_sample(pkg=3,lap=0)
        clock.sleep(.6)
        self.assertTrue(loop.step())
        self.assertEqual(loop.state, LoopState.LAUNCH)
        tel.sample = make_sample(lap=0, total_laps=30, car_on_track=False, is_loading=True)
        for _ in range(20):
            clock.sleep(0.2)
            self.assertTrue(loop.step())
        self.assertEqual(loop.state, LoopState.PRE_START)

        # Official Lap 1 with zero accelerator -> triggers retrigger_r2 after 1.5s
        tel.sample = make_sample(pkg=4,lap=1, total_laps=30, speed_kmh=140.0, accelerator=0.0, car_on_track=True)
        for _ in range(10):
            clock.sleep(0.2)
            self.assertTrue(loop.step())
        self.assertTrue(loop.no_input)
        self.assertEqual(len(pad.retriggers), 1)

        # Finish at lap 30 -> UDP-primary restart state machine -> Lap 1
        tel.sample = make_sample(lap=30, total_laps=30, speed_kmh=210.0, accelerator=1.0, car_on_track=True)
        self.assertTrue(loop.step())
        tel.sample = make_sample(lap=31, total_laps=30, speed_kmh=210.0, car_on_track=True)
        self.assertTrue(loop.step())
        self.assertEqual(loop.state, LoopState.RESTARTING)
        self.assertEqual(loop.completed_races, 0)
        pad.events.clear()
        from dataclasses import replace as _replace
        tel.sample = _replace(make_sample(pkg=50, lap=0, total_laps=30, speed_kmh=0.0, car_on_track=False), field_size=-1)
        for _ in range(30):
            clock.sleep(0.1)
            self.assertTrue(loop.step())
            if loop.completed_races == 1:
                break
        self.assertEqual(loop.completed_races, 1)

    def test_pad_r2_sync_retrigger_and_close(self) -> None:
        calls: list[tuple[str, object]] = []

        class MockGamepad:
            def right_trigger_float(self, value_float: float) -> None:
                calls.append(("r2_float", value_float))

            def press_button(self, button: object) -> None:
                calls.append(("press", button))

            def release_button(self, button: object) -> None:
                calls.append(("release", button))

            def left_joystick_float(self, x_value_float: float, y_value_float: float) -> None:
                calls.append(("stick", x_value_float))

            def update(self) -> None:
                calls.append(("update", None))

            def reset(self) -> None:
                calls.append(("reset", None))

        fake_vg = SimpleNamespace(
            VDS4Gamepad=MockGamepad,
            DS4_BUTTONS=SimpleNamespace(
                DS4_BUTTON_TRIGGER_RIGHT="R2_BTN",
                DS4_BUTTON_THUMB_RIGHT="R3_BTN",
                DS4_BUTTON_SHOULDER_RIGHT="R1_BTN",
                DS4_BUTTON_SHOULDER_LEFT="L1_BTN",
            ),
        )
        with patch.dict(sys.modules, {"vgamepad": fake_vg}):
            pad = VirtualDS4Controller(dry_run=False, nitrous_button="r3")
            pad.retrigger_r2(1.0, 0.02, True, pause_sec=0.01)
            self.assertEqual(calls[0], ("r2_float", 0.0))
            self.assertIn(("r2_float", 1.0), calls)
            self.assertIn(("press", "R2_BTN"), calls)
            pad.close()
            self.assertIsNone(pad._gamepad)

    def test_recorder_deduplicates_and_writes_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = TelemetryRecorder()
            path = rec.start(Path(tmp))
            rec.record(make_sample(pkg=10, lap=1, speed_kmh=100.0))
            rec.record(make_sample(pkg=10, lap=1, speed_kmh=100.0))
            rec.record(make_sample(pkg=11, lap=2, speed_kmh=185.5))
            summary = rec.stop()
            self.assertEqual(summary["count"], 2)
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 2)

    def test_headless_dashboard_cars_track_and_5_nav(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            logs=patch("ui.dashboard.get_app_dir",return_value=Path(tmp))
            logs.start()
            self.addCleanup(logs.stop)
            with patch.object(Dashboard,"_register_hotkey"):
                win = Dashboard(cfg_path)
            win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            self.assertEqual(win.stack.count(), 3)
            self.assertFalse(hasattr(win, "car"))
            self.assertFalse(hasattr(win, "dry_run_chk"))
            self.assertFalse(hasattr(win, "rec_pill"))
            self.assertFalse(hasattr(win, "pad_pill"))
            self.assertTrue(win.anchor_move_only_chk.isChecked())
            self.assertEqual(win.cfg["car"], "Beat")
            self.assertEqual(win.nos_combo.currentText(), "Straight")
            self.assertEqual(win.nos_max_spin.value(), 320)
            from PySide6.QtWidgets import QLabel
            self.assertIsNone(win.findChild(QLabel, "BrandTrackPill"))
            from ui.dashboard import _en_phase
            for cn in ("起跑避让", "弯道护栏回正", "验证发车", "菜单唤醒", "等待画面", "等待发车", "重新核实发车", "未知中文"):
                self.assertTrue(_en_phase(cn).isascii(), cn)
            app.processEvents()
            win.close()


if __name__ == "__main__":
    unittest.main()
