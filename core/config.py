"""Car-compatible configuration loader and atomic saver for GT7 AutoGrind V7.7."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "version": "7.7.5",
    "car": "Beat",
    "profiles": {
        "S660": {
            "launch_steer_pct": 5.0,
            "launch_sec": 3.5,
            "launch_nitrous": True,
            "straight_steer_pct": 0.0,
            "corner_steer_pct": -3.0,
            "corner_entry_ms": 0,
            "corner_exit_ms": 300,
            "corner_yaw_enter": 0.055,
            "corner_yaw_exit": 0.035,
            "corner_yaw_guard": 0.15,
            "nitrous_mode": "直道",
            "nitrous_max_kmh": 240,
        },
        "Beat": {
            "progressive_steer": True,
            "adaptive_corner": True,
            "launch_steer_pct": 4.0,
            "launch_sec": 3.0,
            "launch_nitrous": True,
            "straight_steer_pct": 4.0,
            "corner_steer_pct": 1.5,
            "corner_entry_ms": 0,
            "corner_exit_ms": 100,
            "corner_yaw_enter": 0.055,
            "corner_yaw_exit": 0.035,
            "corner_yaw_guard": 0.15,
            "nitrous_mode": "直道",
            "nitrous_max_kmh": 320,
        },
    },
    "ps5": {
        "ip": "192.168.1.100",
        "send_port": 33739,
        "listen_port": 33740,
    },
    "stop": {
        "max_races": 0,
        "max_credits": 0,
        "max_minutes": 0,
        "stop_clock": "",
        "dry_run": False,
    },
    "payout": {
        "default_reward_cr": 639000,
    },
    "macro": {
        "start_timeout_sec": 45.0,
        "post_finish_wait_sec": 6.0,
        "settle_cross_count": 6,
        "settle_cross_interval_sec": 1.5,
        "exit_replay_circle_count": 4,
        "exit_replay_interval_sec": 0.6,
        "anchor_right_count": 6,
        "retry_left_steps": 1,
        "dpad_interval_sec": 0.22,
        "confirm_cross_count": 2,
        "confirm_wait_sec": 2.5,
        "restart_wait_track_sec": 45.0,
        "max_restart_rounds": 3,
        "anchor_confirm": False,
        "short_delay_ms": 250,
        "long_delay_ms": 1000,
        "key_hold_ms": 50,
        "result_max_presses": 100,
        "replay_max_rounds": 4,
        "pre_race_max_rounds": 5,
        "post_race_circle_count": 5,
        "pre_race_circle_count": 6,
        "pre_race_left_count": 8,
        "max_recovery_rounds": 2,
        "total_restart_timeout_sec": 90.0,
    },
    "vision": {
        "background_capture": True,
        "process_names": ["veyra_qml_ui.exe", "veyra.exe"],
        "window_keywords": ["veyra"],
        "settlement_timeout_sec": 95.0,
        "highlight_luma_threshold": 148.0,
    },
    "hotkey": {
        "emergency_stop": "f12",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def active_profile(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return the active car profile dict, falling back to S660."""
    car = str(cfg.get("car", "Beat"))
    profiles = cfg.setdefault("profiles", {})
    if car not in profiles or not isinstance(profiles[car], dict):
        profiles[car] = copy.deepcopy(
            DEFAULT_CONFIG["profiles"].get(car, DEFAULT_CONFIG["profiles"]["S660"])
        )
    return profiles[car]


def load_config(path: Path) -> dict[str, Any]:
    """Load config from JSON, filling missing keys from DEFAULT_CONFIG."""
    if not path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return copy.deepcopy(DEFAULT_CONFIG)
        cfg = _deep_merge(DEFAULT_CONFIG, raw)
        cfg["version"] = "7.7.5"
        return cfg
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(path: Path, cfg: dict[str, Any]) -> None:
    """Atomically save config JSON to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _deep_merge(DEFAULT_CONFIG, cfg)
    data["version"] = "7.7.5"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
