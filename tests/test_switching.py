"""Steering range, handoff timing and live settings."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

from PySide6.QtWidgets import QApplication
from core.config import DEFAULT_CONFIG, load_config
from core.driver import DaytonaDriver
from test_baseline import make_sample
from ui.dashboard import Dashboard


def driver(**params):
    return DaytonaDriver(dict(DEFAULT_CONFIG["profiles"]["Beat"], **params))


def tick(d, yaw):
    # Isolate the timers from the smoothing of raw telemetry.
    d._has_yaw = False
    return d.step(make_sample(lap=2, yaw_rate=yaw), .05)


class SwitchTests(TestCase):
    def test_full_range(self):
        for sign in (-1, 1):
            d = driver(launch_steer_pct=100*sign, straight_steer_pct=-100*sign,
                       corner_steer_pct=100*sign, progressive_steer=False)
            self.assertEqual(d.step(make_sample(lap=1), .05)[1], sign)
            self.assertEqual(tick(d, 0)[1], -sign)
            self.assertEqual(tick(d, .1)[1], sign)

    def test_independent_delays_and_interruption(self):
        d = driver(corner_entry_ms=150, corner_exit_ms=100)
        for y in (.1, .1, .04, .1, .1):
            tick(d, y)
            self.assertFalse(d.in_corner)
        tick(d, .1)
        self.assertTrue(d.in_corner)
        for y in (0, .04, 0):
            tick(d, y)
            self.assertTrue(d.in_corner)
        tick(d, 0)
        self.assertFalse(d.in_corner)

    def test_live_switch_and_guard(self):
        d = driver(corner_entry_ms=1000, corner_exit_ms=1000)
        self.assertEqual(tick(d, .21)[3], "弯道护栏回正")
        self.assertFalse(d.in_corner)
        d.update_profile({"corner_entry_ms": 0})
        tick(d, .08)
        self.assertTrue(d.in_corner)
        d.update_profile({"corner_exit_ms": 0})
        tick(d, 0)
        self.assertFalse(d.in_corner)

    def test_exit_ramp_does_not_leak(self):
        d = driver(straight_steer_pct=25.5, corner_steer_pct=2.8)
        for _ in range(10):
            tick(d, .1)
        self.assertAlmostEqual(tick(d, 0)[1], .028)
        self.assertAlmostEqual(tick(d, 0)[1], .0555)
        for _ in range(8):
            out = tick(d, 0)
        self.assertAlmostEqual(out[1], .255)
        self.assertAlmostEqual(tick(d, .09)[1], .248)

    def test_gui_live_and_separate_profiles(self):
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp, patch.object(Dashboard, "_register_hotkey"), \
                patch("ui.dashboard.get_app_dir", return_value=Path(tmp)):
            cfg = Path(tmp) / "config.json"
            w = Dashboard(cfg)
            try:
                w._set_running_ui(True)
                fake = Mock()
                w.grind_thread = fake
                for widget in (w.entry_spin, w.exit_spin, w.straight_spin, w.corner_spin):
                    self.assertTrue(widget.isEnabled())
                w.entry_spin.setValue(-250)
                fake.loop.update_live_profile.assert_called_with({"corner_entry_ms": -250})
                w.exit_spin.setValue(50)
                fake.loop.update_live_profile.assert_called_with({"corner_exit_ms": 50})
                w.corner_spin.setValue(100.0)
                w.straight_spin.setValue(-100.0)
                self.assertEqual(w.corner_spin.value(), 100.0)
                self.assertEqual(w.straight_spin.value(), -100.0)
                w.grind_thread = None
                w._set_running_ui(False)
                self.assertEqual(w.entry_spin.value(), -250)
                w._on_save_clicked()
                p = load_config(cfg)["profiles"]["Beat"]
                self.assertEqual((p["corner_entry_ms"], p["corner_exit_ms"]), (-250, 50))
            finally:
                w.grind_thread = None
                w.close()
                app.processEvents()
