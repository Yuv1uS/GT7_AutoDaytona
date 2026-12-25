"""Virtual DualShock 4 gamepad wrapper built on vgamepad + ViGEmBus."""

from __future__ import annotations

import time
from typing import Any, Callable


class VirtualDS4Controller:
    """Controls a virtual Sony DualShock 4 controller (or logs in dry-run mode)."""

    def __init__(
        self,
        dry_run: bool = False,
        nitrous_button: str = "r3",
        log_fn: Callable[[str], None] = print,
    ) -> None:
        self.dry_run = dry_run
        self.nitrous_button = nitrous_button.strip().lower() or "r3"
        self.log_fn = log_fn
        self._vg: Any = None
        self._gamepad: Any = None
        self._nitrous_btn_enum: Any = None
        self._last_drive_sig: tuple[float, float, bool] | None = None
        self._created_at = time.monotonic()

        if not dry_run:
            try:
                import vgamepad as vg  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    f"Missing vgamepad ({exc}); run pip install -r requirements.txt."
                ) from exc
            try:
                self._gamepad = vg.VDS4Gamepad()
            except Exception as exc:
                raise RuntimeError(
                    f"Failed to create virtual DS4 ({exc}); verify ViGEmBus driver."
                ) from exc
            self._vg = vg
            btn_map = {
                "r3": vg.DS4_BUTTONS.DS4_BUTTON_THUMB_RIGHT,
                "r1": vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_RIGHT,
                "l1": vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_LEFT,
            }
            self._nitrous_btn_enum = btn_map.get(
                self.nitrous_button, vg.DS4_BUTTONS.DS4_BUTTON_THUMB_RIGHT
            )

    def set_driving(self, throttle: float, steer_right: float, use_nitrous: bool) -> None:
        throttle = max(0.0, min(1.0, float(throttle)))
        steer_right = max(-1.0, min(1.0, float(steer_right)))
        sig = (round(throttle, 3), round(steer_right, 3), bool(use_nitrous))

        if self.dry_run:
            if sig != self._last_drive_sig:
                self.log_fn(
                    f"[DRY-RUN][PAD] Drive: R2={sig[0]:.2f} X={sig[1]:+.2f} {self.nitrous_button.upper()}={sig[2]}"
                )
                self._last_drive_sig = sig
            return

        assert self._gamepad is not None and self._nitrous_btn_enum is not None
        self._gamepad.right_trigger_float(value_float=throttle)
        r2=self._vg.DS4_BUTTONS.DS4_BUTTON_TRIGGER_RIGHT
        if throttle>0:self._gamepad.press_button(button=r2)
        else:self._gamepad.release_button(button=r2)
        self._gamepad.left_joystick_float(x_value_float=steer_right, y_value_float=0.0)
        if use_nitrous:
            self._gamepad.press_button(button=self._nitrous_btn_enum)
        else:
            self._gamepad.release_button(button=self._nitrous_btn_enum)
        self._gamepad.update()
        self._last_drive_sig = sig

    def release_all(self) -> None:
        self._last_drive_sig = None
        if self.dry_run:
            self.log_fn("[DRY-RUN][PAD] Release all inputs")
            return
        if self._gamepad is not None:
            self._gamepad.reset()
            self._gamepad.update()

    def ensure_ready(self, wait_sec: float = 0.6) -> None:
        if self.dry_run:
            return
        rem = wait_sec - (time.monotonic() - self._created_at)
        if rem > 0:
            time.sleep(rem)

    def retrigger_r2(
        self,
        throttle: float,
        steer_right: float,
        use_nitrous: bool,
        pause_sec: float = 0.08,
    ) -> None:
        if self.dry_run:
            self.log_fn("[DRY-RUN][PAD] Retrigger R2 rising edge")
            return
        if self._gamepad is not None and self._vg is not None:
            self._gamepad.right_trigger_float(value_float=0.0)
            self._gamepad.release_button(button=self._vg.DS4_BUTTONS.DS4_BUTTON_TRIGGER_RIGHT)
            self._gamepad.update()
            time.sleep(max(0.02, pause_sec))
        self.set_driving(throttle, steer_right, use_nitrous)

    def close(self) -> None:
        self.release_all()
        self._gamepad = None

    def tap_button(self, name: str, hold_sec: float = 0.12) -> None:
        key = name.strip().lower()
        labels = {
            "cross": "Cross (×)",
            "circle": "Circle (○)",
            "square": "Square (□)",
            "triangle": "Triangle (△)",
            "options": "Options",
            "share": "Share",
            "l1": "L1",
            "r1": "R1",
            "l3": "L3",
            "r3": "R3",
            "l2": "L2",
            "r2": "R2",
            "up": "D-Pad Up",
            "down": "D-Pad Down",
            "left": "D-Pad Left",
            "right": "D-Pad Right",
        }
        if key not in labels:
            raise ValueError(f"Unsupported DS4 button: {name}")

        if self.dry_run:
            self.log_fn(f"[DRY-RUN][PAD] Tap {labels[key]}")
            return

        assert self._gamepad is not None and self._vg is not None
        vg = self._vg
        dpad_map = {
            "up": vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NORTH,
            "down": vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_SOUTH,
            "left": vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_WEST,
            "right": vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_EAST,
        }
        if key in dpad_map:
            self._gamepad.directional_pad(direction=dpad_map[key])
            self._gamepad.update()
            time.sleep(hold_sec)
            self._gamepad.directional_pad(
                direction=vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NONE
            )
            self._gamepad.update()
            return

        if key == "l2":
            self._gamepad.left_trigger_float(value_float=1.0)
            self._gamepad.update()
            time.sleep(hold_sec)
            self._gamepad.left_trigger_float(value_float=0.0)
            self._gamepad.update()
            return

        if key == "r2":
            self._gamepad.right_trigger_float(value_float=1.0)
            self._gamepad.update()
            time.sleep(hold_sec)
            self._gamepad.right_trigger_float(value_float=0.0)
            self._gamepad.update()
            return

        btn_map = {
            "cross": vg.DS4_BUTTONS.DS4_BUTTON_CROSS,
            "circle": vg.DS4_BUTTONS.DS4_BUTTON_CIRCLE,
            "square": vg.DS4_BUTTONS.DS4_BUTTON_SQUARE,
            "triangle": vg.DS4_BUTTONS.DS4_BUTTON_TRIANGLE,
            "options": vg.DS4_BUTTONS.DS4_BUTTON_OPTIONS,
            "share": vg.DS4_BUTTONS.DS4_BUTTON_SHARE,
            "l1": vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_LEFT,
            "r1": vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_RIGHT,
            "l3": vg.DS4_BUTTONS.DS4_BUTTON_THUMB_LEFT,
            "r3": vg.DS4_BUTTONS.DS4_BUTTON_THUMB_RIGHT,
        }
        btn = btn_map[key]
        self._gamepad.press_button(button=btn)
        self._gamepad.update()
        time.sleep(hold_sec)
        self._gamepad.release_button(button=btn)
        self._gamepad.update()

    def hold_dpad(self, direction: str, duration_sec: float = 1.2) -> None:
        key = direction.strip().lower()
        labels = {"up": "Up", "down": "Down", "left": "Left", "right": "Right"}
        if key not in labels:
            raise ValueError(f"Unsupported D-Pad direction: {direction}")
        if self.dry_run:
            self.log_fn(f"[DRY-RUN][PAD] Hold D-Pad {labels[key]} ({duration_sec:.2f}s)")
            return
        self.tap_button(key, hold_sec=max(0.05, float(duration_sec)))

    def tap_cross(self, hold_sec: float = 0.12) -> None:
        self.tap_button("cross", hold_sec=hold_sec)

    def tap_circle(self, hold_sec: float = 0.12) -> None:
        self.tap_button("circle", hold_sec=hold_sec)

    def tap_square(self, hold_sec: float = 0.12) -> None:
        self.tap_button("square", hold_sec=hold_sec)

    def tap_triangle(self, hold_sec: float = 0.12) -> None:
        self.tap_button("triangle", hold_sec=hold_sec)

    def tap_l1(self, hold_sec: float = 0.12) -> None:
        self.tap_button("l1", hold_sec=hold_sec)

    def tap_r1(self, hold_sec: float = 0.12) -> None:
        self.tap_button("r1", hold_sec=hold_sec)

    def tap_options(self, hold_sec: float = 0.12) -> None:
        self.tap_button("options", hold_sec=hold_sec)

    def tap_dpad_up(self, hold_sec: float = 0.10) -> None:
        self.tap_button("up", hold_sec=hold_sec)

    def tap_dpad_down(self, hold_sec: float = 0.10) -> None:
        self.tap_button("down", hold_sec=hold_sec)

    def tap_dpad_right(self, hold_sec: float = 0.10) -> None:
        self.tap_button("right", hold_sec=hold_sec)

    def tap_dpad_left(self, hold_sec: float = 0.10) -> None:
        self.tap_button("left", hold_sec=hold_sec)

    def reconnect(self, stop_event) -> bool:
        """Replace only this instance's virtual DS4. Do not touch physical pads."""
        if self.dry_run or self._vg is None or stop_event.is_set():
            return False
        try:
            self.release_all()
        except Exception:
            pass
        self._gamepad = None
        if stop_event.wait(.35):
            return False
        self._gamepad = self._vg.VDS4Gamepad()
        self._created_at = time.monotonic()
        self.release_all()
        return not stop_event.wait(.7)

    @property
    def available(self) -> bool:
        return self.dry_run or self._gamepad is not None

