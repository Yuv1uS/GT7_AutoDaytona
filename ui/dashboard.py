"""V7.7.0 Dashboard: Strict Mercedes-AMG PETRONAS F1 cockpit with wheel-safe sidebar."""

from __future__ import annotations

from collections import deque
import datetime
import html
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import active_profile, load_config, save_config
from core.loop import GrindLoop, LoopState, run_anchor_retry
from core.pad import VirtualDS4Controller
from core.paths import get_app_dir
from core.recorder import TelemetryRecorder
from core.telemetry import GT7TelemetryClient, scan_lan_for_ps5
from ui.brand import (
    BipolarTrimBar,
    ChamferPanel,
    SegmentedBar,
    StepInput,
    Strip,
    SummaryBand,
)
from ui.cockpit import TelemetryCockpit


NITROUS_MODES = (
    ("Straight", "直道"),
    ("Full", "全程"),
    ("Off", "关闭"),
)

PHASE_EN = {
    "待命": "IDLE",
    "开赛检测": "PRE_RACE",
    "滚动发车": "ROLLING",
    "起步发车": "LAUNCH",
    "起跑避让": "LAUNCH",
    "中途接管": "MID_JOIN",
    "直道加速": "STRAIGHT",
    "直道巡航": "STRAIGHT",
    "直道": "STRAIGHT",
    "弯道减阻": "CORNER",
    "弯道": "CORNER",
    "护栏回正": "GUARD",
    "弯道护栏回正": "GUARD",
    "脱困中": "RECOVER",
    "验证发车": "VERIFYING",
    "菜单唤醒": "WAKING",
    "等待画面": "WAITING",
    "等待发车": "WAIT_LAUNCH",
    "重新核实发车": "REVERIFY",
    "完赛结算": "RESULTS",
    "退出回放": "REPLAY",
    "赛后重试": "POST_RACE",
    "等待换场": "RESTARTING",
    "赛前开赛": "PRE_RACE",
    "核实起步": "WAIT_LAUNCH",
    "异常恢复": "RECOVERY",
    "已暂停": "PAUSED",
    "已停止": "STOPPED",
    "运行中": "RUNNING",
}


def _en_phase(text: str) -> str:
    mapped = PHASE_EN.get(text)
    if mapped is not None:
        return mapped
    if not text:
        return "IDLE"
    return text if text.isascii() else "RUNNING"


def _log_category(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("[restart", "[finish", "[state", "[takeover", "[recovery", "[replay", "[post_race", "[pre_race", "[wait_launch")):
        return "rst"
    if any(k in low for k in ("[payout", "[cash", "[ledger", "[summary", "[settle")):
        return "pay"
    if any(k in low for k in ("[lap", "[timing")):
        return "lap"
    return "sys"


def _format_log_html(ts: str, cat: str, text: str) -> str:
    m = re.match(r"^\[([^\]]+)\]\s*(.*)$", text)
    tag, body = (m.group(1), m.group(2)) if m else ("SYS", text)
    tag_map = {"TELEMETRY": "UDP", "ANCHORTEST": "ANCHOR", "PADTEST": "PAD", "RECOVERY": "RECOVER", "RECORDING": "REC"}
    tag_up = tag_map.get(tag.upper(), tag.upper())[:7]
    color = {"rst": "#00F5D0", "pay": "#29FF54", "lap": "#E6EDF3"}.get(cat, "#FFD700")
    if "error" in tag.lower() or "abort" in body.lower():
        color = "#FF5C5C"
    # Compact display text so lines stay clean inside the 312px sidebar without horizontal scroll
    short = body.replace(" | stage=0.000s | ", " ").replace("reason=", "")
    if len(short) > 34:
        short = short[:33] + "…"
    return (
        f'<span style="color:#666666;">{ts}</span> '
        f'<span style="color:{color};font-weight:bold;">{html.escape(tag_up):<7}</span> '
        f'<span style="color:#C8D1D9;">{html.escape(short)}</span>'
    )


def parse_limit(text: str) -> tuple[str, int]:
    """Parse stop editor for clock (HH:mm), credits (N CR), or both separated by /."""
    clock = ""
    income = None
    for item in text.upper().strip().split("/"):
        item = item.strip()
        if not item and not text.strip():
            break
        if not clock and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", item):
            clock = item
            continue
        match = re.fullmatch(r"([0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})\s*CR", item)
        if income is not None or not match:
            raise ValueError("Use 07:30, 1500000 CR, or 07:30 / 1500000 CR")
        income = int(match[1].replace(",", ""))
    return clock, income or 0


def _lbl(text: str, name: str = "FieldLabel") -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    return w


def _hairline() -> QFrame:
    f = QFrame()
    f.setObjectName("Hairline")
    f.setFixedHeight(1)
    return f


def _sec_head(title: str, hint: str = "") -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(_lbl(title, "SecTitle"))
    row.addStretch()
    if hint:
        row.addWidget(_lbl(hint, "SecHint"))
    return row


def _field_box(label: str, widget: QWidget) -> QVBoxLayout:
    col = QVBoxLayout()
    col.setSpacing(4)
    col.addWidget(_lbl(label, "FieldLabel"))
    col.addWidget(widget)
    return col


def _fmt_dur(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _fmt_lap_ms(ms: int) -> str:
    if ms <= 0:
        return "—"
    sec = ms / 1000.0
    m, s = divmod(sec, 60.0)
    if m >= 1:
        return f"{int(m)}:{s:05.2f}"
    return f"{s:.2f}"


class ScanThread(QThread):
    finished_ip = Signal(str)

    def __init__(self, send_port: int, listen_port: int) -> None:
        super().__init__()
        self.send_port = send_port
        self.listen_port = listen_port

    def run(self) -> None:
        ip = scan_lan_for_ps5(self.send_port, self.listen_port, timeout=2.0)
        self.finished_ip.emit(ip or "")


class PadTestThread(QThread):
    log_signal = Signal(str)
    done_signal = Signal(bool, str)

    def __init__(self, pad: VirtualDS4Controller) -> None:
        super().__init__()
        self.pad = pad

    def run(self) -> None:
        try:
            self.pad.ensure_ready(0.6)
            self.log_signal.emit("[PadTest] Tapping R2 0.35s to verify virtual DS4")
            self.pad.set_driving(1.0, 0.0, False)
            time.sleep(0.35)
            self.pad.release_all()
            self.done_signal.emit(True, "R2 tap test completed")
        except Exception as exc:
            self.done_signal.emit(False, f"Pad test failed: {exc}")
        finally:
            self.pad.release_all()


class AnchorTestThread(QThread):
    log_signal = Signal(str)
    done_signal = Signal(bool, str)

    def __init__(
        self, macro_cfg: dict[str, Any], pad: VirtualDS4Controller, *, confirm: bool = False
    ) -> None:
        super().__init__()
        self.macro_cfg = dict(macro_cfg)
        self.pad = pad
        self.confirm = confirm
        self.stop_event = threading.Event()

    def request_stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        try:
            self.pad.ensure_ready(0.6)
            ok = run_anchor_retry(
                self.pad,
                self.macro_cfg,
                self.stop_event,
                log_fn=self.log_signal.emit,
                confirm=self.confirm,
            )
            msg = "Anchor retry test completed" if ok else "Anchor retry test aborted"
            self.done_signal.emit(ok, msg)
        except Exception as exc:
            self.done_signal.emit(False, f"Anchor test failed: {exc}")
        finally:
            self.pad.release_all()


class GrindThread(QThread):
    log_signal = Signal(str)
    stats_signal = Signal(dict)
    finished_signal = Signal(str)

    def __init__(
        self, cfg: dict[str, Any], telemetry: GT7TelemetryClient, pad: VirtualDS4Controller
    ) -> None:
        super().__init__()
        self.cfg = cfg
        self.telemetry = telemetry
        self.pad = pad
        self.stop_event = threading.Event()
        self.loop: GrindLoop | None = None

    def request_stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        prof = active_profile(self.cfg)
        reason = "stopped"
        try:
            self.pad.ensure_ready(0.6)
            self.loop = GrindLoop(
                self.cfg,
                self.telemetry,
                self.pad,
                self.stop_event,
                log_fn=self.log_signal.emit,
            )
            self.log_signal.emit(
                f"[Start] v7.7.5 AutoDaytona | Car={self.cfg.get('car')} | NOS={prof.get('nitrous_mode')} | Cutoff={prof.get('nitrous_max_kmh', 0)} km/h | Straight={prof.get('straight_steer_pct', 0.0):+.1f}% | Corner={prof.get('corner_steer_pct', -3.0):+.1f}%"
                f" | Entry={prof.get('corner_entry_ms', 0)} ms | Exit={prof.get('corner_exit_ms', 100)} ms"
            )
            last_emit = 0.0
            while self.loop.step():
                now = time.monotonic()
                if now - last_emit >= 0.2:
                    self.stats_signal.emit(self.loop.snapshot_stats())
                    last_emit = now
                time.sleep(0.05)
            self.stats_signal.emit(self.loop.snapshot_stats())
            reason = self.loop.stop_reason or "stopped"
        except Exception as exc:
            reason = f"error: {type(exc).__name__}"
            self.log_signal.emit(f"[Error] Grind thread exception: {type(exc).__name__}")
        finally:
            try:
                if self.loop is not None:
                    self.loop.close()
                else:
                    self.pad.release_all()
            finally:
                self.finished_signal.emit(reason)


class Dashboard(QMainWindow):
    """Strict AMG F1 two-column cockpit + bottom summary band (no car selector)."""

    hotkey_stop_signal = Signal()

    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self.config_path = Path(config_path)
        self.cfg = load_config(self.config_path)
        self.telemetry: GT7TelemetryClient | None = None
        self.recorder = TelemetryRecorder()
        self._real_pad: VirtualDS4Controller | None = None

        self.scan_thread: ScanThread | None = None
        self.pad_thread: PadTestThread | None = None
        self.anchor_thread: AnchorTestThread | None = None
        self.grind_thread: GrindThread | None = None

        self._hotkey_registered = False
        self._loading_profile = False
        self._log_entries: deque[tuple[str, str]] = deque(maxlen=400)
        self._log_filter = "all"

        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowTitle("GT7_AutoDaytona v7.7.5")
        self.setMinimumSize(1020, 660)
        self.resize(1180, 750)

        self.udp_pill = QLabel("● UDP OFFLINE")
        self.udp_pill.setProperty("connected", False)

        self._build_ui()
        self._load_ui_from_cfg()

        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.setInterval(200)
        self.telemetry_timer.timeout.connect(self._poll_telemetry_ui)
        self.telemetry_timer.start()

        self.hotkey_stop_signal.connect(self._emergency_stop)
        if "--smoke" not in sys.argv:
            self._register_hotkey()

    def _acquire_pad(self) -> VirtualDS4Controller:
        if self._real_pad is None or not self._real_pad.available:
            self._real_pad = VirtualDS4Controller(
                dry_run=False, nitrous_button="r3", log_fn=self._append_log
            )
            self._append_log("[Pad] Virtual DS4 attached")
        return self._real_pad

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(Strip(self))

        body = QVBoxLayout()
        body.setContentsMargins(20, 12, 20, 16)
        body.setSpacing(12)
        outer.addLayout(body, 1)

        # Main two-column chamfered stage
        main_row = QHBoxLayout()
        main_row.setSpacing(16)

        # --- Left Control Panel (aside) ---
        left_panel = ChamferPanel(cut=22)
        left_panel.setFixedWidth(348)
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(18, 14, 18, 16)
        left_lay.setSpacing(10)

        # 3 underline tabs: Drive / Limits / Logs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(22)
        self._tab_btns: list[QPushButton] = []
        for idx, name in enumerate(("Drive", "Limits", "Logs")):
            b = QPushButton(name)
            b.setObjectName("SideTab")
            b.setProperty("active", idx == 0)
            b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            self._tab_btns.append(b)
            tab_row.addWidget(b)
        tab_row.addStretch()
        left_lay.addLayout(tab_row)

        tdiv = QFrame()
        tdiv.setObjectName("TabDivider")
        tdiv.setFixedHeight(1)
        left_lay.addWidget(tdiv)

        self.stack = QStackedWidget()
        left_lay.addWidget(self.stack, 1)

        def make_tab_scroll() -> QVBoxLayout:
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            pane = QWidget()
            pane.setStyleSheet("background:transparent;")
            col = QVBoxLayout(pane)
            col.setContentsMargins(0, 4, 2, 8)
            col.setSpacing(10)
            col.setAlignment(Qt.AlignmentFlag.AlignTop)
            sc.setWidget(pane)
            self.stack.addWidget(sc)
            return col

        # === Tab 0: Drive ===
        t_drive = make_tab_scroll()

        t_drive.addLayout(_sec_head("LAUNCH CONTROL", "START AVOID"))
        g_launch = QGridLayout()
        g_launch.setSpacing(8)
        self.launch_steer_spin = StepInput(-100.0, 100.0, 0.5, decimals=1, unit="%")
        self.launch_sec_spin = StepInput(0.0, 10.0, 0.5, decimals=1, unit="s")
        g_launch.addLayout(_field_box("LAUNCH STEER", self.launch_steer_spin), 0, 0)
        g_launch.addLayout(_field_box("LAUNCH SEC", self.launch_sec_spin), 0, 1)
        t_drive.addLayout(g_launch)

        self.launch_nos_chk = QCheckBox("Launch Nitrous (R3)")
        self.launch_nos_chk.setObjectName("ToggleChip")
        t_drive.addWidget(self.launch_nos_chk)
        t_drive.addWidget(_hairline())

        # Steering & Timing (A1 Center-Zero Bipolar Trim Bars)
        t_drive.addLayout(_sec_head("STEERING & TIMING", "LIVE TUNING"))

        def add_trim_bar(
            title: str, key: str, lo: float, hi: float, step: float, decimals: int, unit: str, tip: str = ""
        ) -> BipolarTrimBar:
            bar = BipolarTrimBar(title, lo, hi, step, decimals=decimals, unit=unit)
            if tip:
                bar.setToolTip(tip)
            cast = float if decimals else int
            bar.valueChanged.connect(lambda v: self._live_update({key: cast(v)}))
            t_drive.addWidget(bar)
            return bar

        self.straight_spin = add_trim_bar("Straight Steer", "straight_steer_pct", -100.0, 100.0, 0.5, 1, "%")
        self.corner_spin = add_trim_bar("Corner Steer", "corner_steer_pct", -100.0, 100.0, 0.5, 1, "%")
        self.entry_spin = add_trim_bar(
            "Corner Entry", "corner_entry_ms", -1000, 1000, 10, 0, "ms",
            "Negative = advance into Corner, positive = delay, 0 = real-time.",
        )
        self.exit_spin = add_trim_bar(
            "Corner Exit", "corner_exit_ms", -1000, 1000, 10, 0, "ms",
            "Negative = advance into Straight, positive = delay, 0 = real-time.",
        )
        t_drive.addWidget(_hairline())

        # Guard & Nitrous
        t_drive.addLayout(_sec_head("GUARD & NITROUS", "YAW & R3"))
        self.nos_combo = SegmentedBar(NITROUS_MODES)
        self.nos_combo.currentIndexChanged.connect(
            lambda idx: self._live_update({"nitrous_mode": self.nos_combo.itemData(idx)})
        )
        t_drive.addWidget(self.nos_combo)

        g_nos = QGridLayout()
        g_nos.setSpacing(8)
        self.nos_max_spin = StepInput(0, 500, 5, decimals=0, special_zero="Unlimited")
        self.nos_max_spin.valueChanged.connect(lambda v: self._live_update({"nitrous_max_kmh": int(v)}))
        self.guard_spin = StepInput(0.05, 0.40, 0.01, decimals=2)
        g_nos.addLayout(_field_box("CUTOFF KM/H", self.nos_max_spin), 0, 0)
        g_nos.addLayout(_field_box("YAW GUARD", self.guard_spin), 0, 1)
        t_drive.addLayout(g_nos)
        t_drive.addWidget(_hairline())

        # Collapsible Connection & Calibration accordion
        self.acc_btn = QPushButton("▸  Connection & Calibration")
        self.acc_btn.setObjectName("AccBtn")
        self.acc_btn.clicked.connect(self._toggle_conn_acc)
        t_drive.addWidget(self.acc_btn)

        self.conn_box = QWidget()
        self.conn_box.setStyleSheet("background:transparent;")
        c_lay = QVBoxLayout(self.conn_box)
        c_lay.setContentsMargins(0, 4, 0, 4)
        c_lay.setSpacing(8)
        self.ip_edit = QLineEdit()
        self.ip_edit.setPlaceholderText("192.168.1.100")
        c_lay.addLayout(_field_box("PS5 IP ADDRESS", self.ip_edit))

        net_row = QHBoxLayout()
        net_row.setSpacing(8)
        self.scan_btn = QPushButton("Scan LAN")
        self.scan_btn.clicked.connect(self._on_scan_clicked)
        self.conn_btn = QPushButton("Connect UDP")
        self.conn_btn.clicked.connect(self._on_toggle_telemetry)
        net_row.addWidget(self.scan_btn)
        net_row.addWidget(self.conn_btn)
        c_lay.addLayout(net_row)

        cal_row = QHBoxLayout()
        cal_row.setSpacing(8)
        self.anchor_test_btn = QPushButton("Test Anchor")
        self.anchor_test_btn.clicked.connect(self._on_test_anchor)
        self.pad_test_btn = QPushButton("Test R2 Tap")
        self.pad_test_btn.clicked.connect(self._on_test_pad)
        cal_row.addWidget(self.anchor_test_btn)
        cal_row.addWidget(self.pad_test_btn)
        c_lay.addLayout(cal_row)

        self.conn_box.hide()
        t_drive.addWidget(self.conn_box)

        # === Tab 1: Limits & Restart ===
        t_lim = make_tab_scroll()

        t_lim.addLayout(_sec_head("SESSION TARGETS", "AUTO STOP"))
        g_stop = QGridLayout()
        g_stop.setSpacing(8)
        self.max_races_spin = StepInput(0, 9999, 1, decimals=0, special_zero="Unlimited")
        self.max_minutes_spin = StepInput(0, 14400, 15, decimals=0, unit="m", special_zero="Unlimited")
        g_stop.addLayout(_field_box("MAX RACES", self.max_races_spin), 0, 0)
        g_stop.addLayout(_field_box("MAX MINUTES", self.max_minutes_spin), 0, 1)
        t_lim.addLayout(g_stop)

        self.stop_clock_edit = QLineEdit()
        self.stop_clock_edit.setPlaceholderText("07:30 / 1500000 CR")
        self.stop_clock_edit.setToolTip("Enter 1500000 CR, 07:30, or 07:30 / 1500000 CR. Leave blank to disable.")
        t_lim.addLayout(_field_box("CLOCK / CREDITS TARGET", self.stop_clock_edit))

        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        self._preset_btns: list[QPushButton] = []
        for label, preset in (
            ("Clear", ""),
            ("07:30", "07:30"),
            ("1.5M CR", "1500000 CR"),
            ("07:30 / 5M", "07:30 / 5000000 CR"),
        ):
            cb = QPushButton(label)
            cb.setObjectName("PresetChip")
            cb.clicked.connect(lambda _=False, v=preset: self.stop_clock_edit.setText(v))
            self._preset_btns.append(cb)
            chip_row.addWidget(cb)
        chip_row.addStretch()
        t_lim.addLayout(chip_row)
        t_lim.addWidget(_hairline())

        t_lim.addLayout(_sec_head("UDP RESTART (PS5)", "CLUBMANSHARP"))
        g_mac = QGridLayout()
        g_mac.setSpacing(8)
        self.key_hold_spin = StepInput(40, 120, 5, decimals=0, unit="ms")
        self.short_delay_spin = StepInput(150, 500, 25, decimals=0, unit="ms")
        self.long_delay_spin = StepInput(500, 3000, 100, decimals=0, unit="ms")
        self.total_timeout_spin = StepInput(30, 180, 10, decimals=0, unit="s")
        g_mac.addLayout(_field_box("KEY HOLD", self.key_hold_spin), 0, 0)
        g_mac.addLayout(_field_box("SHORT DELAY", self.short_delay_spin), 0, 1)
        g_mac.addLayout(_field_box("LONG DELAY", self.long_delay_spin), 1, 0)
        g_mac.addLayout(_field_box("TOTAL TIMEOUT", self.total_timeout_spin), 1, 1)
        t_lim.addLayout(g_mac)
        t_lim.addWidget(_hairline())

        self.anc_acc_btn = QPushButton("▸  Manual Anchor Test")
        self.anc_acc_btn.setObjectName("AccBtn")
        self.anc_acc_btn.clicked.connect(self._toggle_anc_acc)
        t_lim.addWidget(self.anc_acc_btn)

        self.anc_box = QWidget()
        self.anc_box.setStyleSheet("background:transparent;")
        anc_lay = QVBoxLayout(self.anc_box)
        anc_lay.setContentsMargins(0, 4, 0, 4)
        anc_lay.setSpacing(8)
        g_anc = QGridLayout()
        g_anc.setSpacing(8)
        self.right_cnt_spin = StepInput(1, 15, 1, decimals=0)
        self.left_steps_spin = StepInput(0, 10, 1, decimals=0)
        self.confirm_cnt_spin = StepInput(1, 5, 1, decimals=0)
        g_anc.addLayout(_field_box("RIGHT STEPS", self.right_cnt_spin), 0, 0)
        g_anc.addLayout(_field_box("LEFT STEPS", self.left_steps_spin), 0, 1)
        g_anc.addLayout(_field_box("CONFIRM CROSS", self.confirm_cnt_spin), 1, 0)
        anc_lay.addLayout(g_anc)

        self.anchor_move_only_chk = QCheckBox("Move Cursor Only (No Cross)")
        self.anchor_move_only_chk.setObjectName("ToggleChip")
        anc_lay.addWidget(self.anchor_move_only_chk)
        self.anc_box.hide()
        t_lim.addWidget(self.anc_box)

        # === Tab 2: Logs ===
        log_pane = QWidget()
        log_pane.setStyleSheet("background:transparent;")
        log_lay = QVBoxLayout(log_pane)
        log_lay.setContentsMargins(0, 4, 0, 0)
        log_lay.setSpacing(8)

        flt_row = QHBoxLayout()
        flt_row.setSpacing(6)
        self._log_filter_btns: list[tuple[str, QPushButton]] = []
        for key, label in (("all", "All"), ("rst", "Restart"), ("pay", "Payout"), ("lap", "Lap")):
            fb = QPushButton(label)
            fb.setObjectName("LogFilter")
            fb.setProperty("active", key == "all")
            fb.setFixedHeight(26)
            fb.clicked.connect(lambda _=False, k=key: self._set_log_filter(k))
            self._log_filter_btns.append((key, fb))
            flt_row.addWidget(fb, 1)
        log_lay.addLayout(flt_row)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(400)
        self.log_box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        log_lay.addWidget(self.log_box, 1)
        self.stack.addWidget(log_pane)

        # Sidebar footer actions
        left_lay.addWidget(_hairline())
        util_row = QHBoxLayout()
        util_row.setSpacing(8)
        self.save_btn = QPushButton("Save Config")
        self.save_btn.clicked.connect(self._on_save_clicked)
        self.after_btn = QPushButton("Stop After Race")
        self.after_btn.setObjectName("SumBtn")
        self.after_btn.setEnabled(False)
        self.after_btn.clicked.connect(self._on_toggle_stop_after)
        util_row.addWidget(self.save_btn)
        util_row.addWidget(self.after_btn)
        left_lay.addLayout(util_row)

        self.cta_btn = QPushButton("Start AutoDaytona (F12)")
        self.cta_btn.setObjectName("go")
        self.cta_btn.setProperty("running", False)
        self.cta_btn.setFixedHeight(44)
        self.cta_btn.clicked.connect(self._on_toggle_grind)
        left_lay.addWidget(self.cta_btn)

        # --- Right Live Telemetry Stage (section) ---
        right_panel = ChamferPanel(cut=22)
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(18, 14, 18, 16)
        right_lay.setSpacing(8)

        self.alert_lbl = QLabel("Zero GT7 throttle reported - retriggering R2 to wake Veyra")
        self.alert_lbl.setStyleSheet(
            "color:#FFD700;background:#161412;border-left:3px solid #FF5C5C;padding:6px 10px;font:bold 9pt 'Chakra Petch';"
        )
        self.alert_lbl.hide()
        right_lay.addWidget(self.alert_lbl)

        self.cockpit = TelemetryCockpit()
        self.track = self.cockpit.track
        right_lay.addWidget(self.cockpit, 1)

        main_row.addWidget(left_panel)
        main_row.addWidget(right_panel, 1)
        body.addLayout(main_row, 1)

        # --- Bottom Summary Band (5 equal-width columns) ---
        summary = SummaryBand()
        sum_lay = QHBoxLayout(summary)
        sum_lay.setContentsMargins(16, 0, 12, 0)
        sum_lay.setSpacing(0)

        self.bottom_status = _lbl("STANDBY", "SumTag")
        self.kpi_cycles = _lbl("0 / ∞", "SumVal")
        self.kpi_earned = _lbl("0 CR", "SumValAccent")
        self.kpi_hourly = _lbl("0 CR/h", "SumValLive")
        self.kpi_total_time = _lbl("00:00:00", "SumVal")

        sum_grid = QGridLayout()
        sum_grid.setContentsMargins(0, 0, 0, 0)
        sum_grid.setHorizontalSpacing(12)

        status_cell = QWidget()
        status_cell.setStyleSheet("background:transparent;")
        st_l = QHBoxLayout(status_cell)
        st_l.setContentsMargins(0, 0, 0, 0)
        st_l.addWidget(self.bottom_status)
        st_l.addStretch()
        sum_grid.addWidget(status_cell, 0, 0)
        sum_grid.setColumnStretch(0, 1)

        for col_idx, (lbl_t, val_w) in enumerate(
            (
                ("RACES", self.kpi_cycles),
                ("EARNED", self.kpi_earned),
                ("RATE", self.kpi_hourly),
                ("SESSION", self.kpi_total_time),
            ),
            start=1,
        ):
            cell = QWidget()
            cell.setStyleSheet("background:transparent;")
            grp = QHBoxLayout(cell)
            grp.setContentsMargins(0, 0, 0, 0)
            grp.setSpacing(6)
            grp.addWidget(_lbl(lbl_t, "SumLabel"))
            grp.addWidget(val_w)
            grp.addStretch()
            sum_grid.addWidget(cell, 0, col_idx)
            sum_grid.setColumnStretch(col_idx, 1)

        sum_lay.addLayout(sum_grid, 1)
        sum_lay.addWidget(QSizeGrip(self))
        body.addWidget(summary)

    def _switch_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_btns):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_conn_acc(self) -> None:
        vis = not self.conn_box.isVisible()
        self.conn_box.setVisible(vis)
        self.acc_btn.setText(("▾  " if vis else "▸  ") + "Connection & Calibration")

    def _toggle_anc_acc(self) -> None:
        vis = not self.anc_box.isVisible()
        self.anc_box.setVisible(vis)
        self.anc_acc_btn.setText(("▾  " if vis else "▸  ") + "Manual Anchor Test")

    def _set_log_filter(self, key: str) -> None:
        self._log_filter = key
        for k, btn in self._log_filter_btns:
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.log_box.clear()
        for cat, html_line in self._log_entries:
            if key == "all" or cat == key:
                self.log_box.appendHtml(html_line)

    def _load_profile_into_ui(self, prof: dict[str, Any]) -> None:
        self._loading_profile = True
        try:
            self.launch_steer_spin.setValue(float(prof.get("launch_steer_pct", 5.0)))
            self.launch_sec_spin.setValue(float(prof.get("launch_sec", 3.5)))
            self.launch_nos_chk.setChecked(bool(prof.get("launch_nitrous", True)))
            self.straight_spin.setValue(float(prof.get("straight_steer_pct", 0.0)))
            self.corner_spin.setValue(float(prof.get("corner_steer_pct", -3.0)))
            self.entry_spin.setValue(int(prof.get("corner_entry_ms", 0)))
            self.exit_spin.setValue(int(prof.get("corner_exit_ms", 100)))
            self.guard_spin.setValue(float(prof.get("corner_yaw_guard", 0.15)))
            raw_nos = str(prof.get("nitrous_mode", "直道"))
            idx = self.nos_combo.findData(raw_nos)
            self.nos_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.nos_max_spin.setValue(int(prof.get("nitrous_max_kmh", 240)))
        finally:
            self._loading_profile = False

    def _load_ui_from_cfg(self) -> None:
        self.ip_edit.setText(str(self.cfg["ps5"]["ip"]))
        self._load_profile_into_ui(active_profile(self.cfg))

        s = self.cfg["stop"]
        self.max_races_spin.setValue(int(s.get("max_races", 0)))
        self.max_minutes_spin.setValue(int(s.get("max_minutes", 0)))
        parts = [str(s.get("stop_clock", ""))]
        if s.get("max_credits"):
            parts.append(f"{s['max_credits']} CR")
        self.stop_clock_edit.setText(" / ".join(filter(None, parts)))
        self._refresh_cycle_kpi(0, int(s.get("max_races", 0)))

        m = self.cfg["macro"]
        self.key_hold_spin.setValue(int(m.get("key_hold_ms", 50)))
        self.short_delay_spin.setValue(int(m.get("short_delay_ms", 250)))
        self.long_delay_spin.setValue(int(m.get("long_delay_ms", 1000)))
        self.total_timeout_spin.setValue(int(round(float(m.get("total_restart_timeout_sec", 90.0)))))
        self.right_cnt_spin.setValue(int(m["anchor_right_count"]))
        self.left_steps_spin.setValue(int(m["retry_left_steps"]))
        self.confirm_cnt_spin.setValue(int(m["confirm_cross_count"]))
        self.anchor_move_only_chk.setChecked(not bool(m.get("anchor_confirm", False)))

    def _save_ui_to_cfg(self) -> dict[str, Any] | None:
        try:
            clock_txt, credit_limit = parse_limit(self.stop_clock_edit.text())
        except ValueError as exc:
            self._append_log(f"[Limit] {exc}")
            self.bottom_status.setText("INVALID LIMIT")
            self._switch_tab(1)
            self.stop_clock_edit.setFocus()
            return None

        self.cfg["ps5"]["ip"] = self.ip_edit.text().strip()
        prof = active_profile(self.cfg)
        prof["launch_steer_pct"] = float(self.launch_steer_spin.value())
        prof["launch_sec"] = float(self.launch_sec_spin.value())
        prof["launch_nitrous"] = bool(self.launch_nos_chk.isChecked())
        prof["straight_steer_pct"] = float(self.straight_spin.value())
        prof["corner_steer_pct"] = float(self.corner_spin.value())
        prof["corner_entry_ms"] = int(self.entry_spin.value())
        prof["corner_exit_ms"] = int(self.exit_spin.value())
        prof["corner_yaw_guard"] = float(self.guard_spin.value())
        prof["nitrous_mode"] = str(self.nos_combo.currentData() or "直道")
        prof["nitrous_max_kmh"] = int(self.nos_max_spin.value())

        s = self.cfg["stop"]
        s["max_races"] = int(self.max_races_spin.value())
        s["max_minutes"] = int(self.max_minutes_spin.value())
        s["stop_clock"] = clock_txt
        s["max_credits"] = credit_limit

        m = self.cfg["macro"]
        m["key_hold_ms"] = int(self.key_hold_spin.value())
        m["short_delay_ms"] = int(self.short_delay_spin.value())
        m["long_delay_ms"] = int(self.long_delay_spin.value())
        m["total_restart_timeout_sec"] = float(self.total_timeout_spin.value())
        m["anchor_right_count"] = int(self.right_cnt_spin.value())
        m["retry_left_steps"] = int(self.left_steps_spin.value())
        m["confirm_cross_count"] = int(self.confirm_cnt_spin.value())
        m["anchor_confirm"] = not bool(self.anchor_move_only_chk.isChecked())

        save_config(self.config_path, self.cfg)
        return self.cfg

    def _live_update(self, updates: dict[str, Any]) -> None:
        if self._loading_profile:
            return
        if self.grind_thread and self.grind_thread.isRunning() and self.grind_thread.loop:
            self.grind_thread.loop.update_live_profile(updates)

    def _refresh_cycle_kpi(self, done: int, limit: int) -> None:
        self.kpi_cycles.setText(f"{done} / {limit}" if limit > 0 else f"{done} / ∞")

    def _on_save_clicked(self) -> None:
        cfg = self._save_ui_to_cfg()
        if cfg is not None:
            self._refresh_cycle_kpi(0, int(cfg["stop"]["max_races"]))
            self.bottom_status.setText("SAVED")
            self._append_log("[Config] Parameters saved")

    def _on_toggle_pause(self) -> None:
        loop = getattr(self.grind_thread, "loop", None)
        if not loop:
            return
        paused = not loop.pause_event.is_set()
        if paused:
            loop.pause_event.set()
            self.hold_btn.setText("恢复输入")
        else:
            loop.pause_event.clear()
            self.hold_btn.setText("暂停输入")
        self.hold_btn.setProperty("active", paused)
        self.hold_btn.style().unpolish(self.hold_btn)
        self.hold_btn.style().polish(self.hold_btn)

    def _on_toggle_stop_after(self) -> None:
        loop = getattr(self.grind_thread, "loop", None)
        if not loop:
            return
        armed = not loop.stop_after_event.is_set()
        if armed:
            loop.stop_after_event.set()
            self.after_btn.setText("Cancel Stop")
        else:
            loop.stop_after_event.clear()
            self.after_btn.setText("Stop After Race")
        self.after_btn.setProperty("active", armed)
        self.after_btn.style().unpolish(self.after_btn)
        self.after_btn.style().polish(self.after_btn)

    def _append_log(self, text: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        cat = _log_category(text)
        html_line = _format_log_html(ts, cat, text)
        self._log_entries.append((cat, html_line))
        if self._log_filter == "all" or cat == self._log_filter:
            self.log_box.appendHtml(html_line)
        try:
            log_path = get_app_dir() / "race.log"
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {text}\n")
        except OSError:
            pass

    def _register_hotkey(self) -> None:
        key = str(self.cfg.get("hotkey", {}).get("emergency_stop", "f12"))
        try:
            import keyboard  # type: ignore

            keyboard.add_hotkey(key, self.hotkey_stop_signal.emit)
            self._hotkey_registered = True
        except Exception as exc:
            self._append_log(f"[Hotkey] Failed to register {key.upper()}: {exc}")

    def _unregister_hotkey(self) -> None:
        if not self._hotkey_registered:
            return
        try:
            import keyboard  # type: ignore

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self._hotkey_registered = False

    def _on_scan_clicked(self) -> None:
        if self.scan_thread and self.scan_thread.isRunning():
            return
        self.scan_btn.setEnabled(False)
        self._append_log("[Network] Scanning LAN for PS5...")
        ps5 = self.cfg["ps5"]
        self.scan_thread = ScanThread(int(ps5["send_port"]), int(ps5["listen_port"]))
        self.scan_thread.finished_ip.connect(self._on_scan_done)
        self.scan_thread.start()

    def _on_scan_done(self, ip: str) -> None:
        self.scan_btn.setEnabled(True)
        if ip:
            self.ip_edit.setText(ip)
            self._save_ui_to_cfg()
            self._append_log(f"[Network] Found PS5: {ip}")
        else:
            self._append_log("[Network] No PS5 found; confirm GT7 is running on track or menu")

    def _set_udp_lamp(self, connected: bool, text: str) -> None:
        self.udp_pill.setText(text)
        self.udp_pill.setProperty("connected", connected)
        self.udp_pill.style().unpolish(self.udp_pill)
        self.udp_pill.style().polish(self.udp_pill)

    def _connect_telemetry(self) -> bool:
        if self.telemetry is not None:
            return True
        cfg = self._save_ui_to_cfg()
        if cfg is None:
            return False
        ps5 = cfg["ps5"]
        ip = str(ps5["ip"]).strip()
        if not ip:
            self._append_log("[Telemetry] Enter PS5 IP address first")
            return False
        client = GT7TelemetryClient(
            ip,
            int(ps5["send_port"]),
            int(ps5["listen_port"]),
            log_fn=self._append_log,
        )
        try:
            client.start()
        except Exception as exc:
            self._append_log(f"[Telemetry] Start failed: {exc}")
            return False
        if self.recorder.is_recording:
            client.set_sample_hook(self.recorder.record)
        self.telemetry = client
        self.conn_btn.setText("Disconnect UDP")
        self._set_udp_lamp(True, "● UDP LISTEN")
        self._append_log(f"[Telemetry] Listening PS5 ({ip}:{ps5['listen_port']})")
        return True

    def _disconnect_telemetry(self) -> None:
        if self.telemetry is not None:
            self.telemetry.set_sample_hook(None)
            self.telemetry.stop()
            self.telemetry = None
        self.conn_btn.setText("Connect UDP")
        self._set_udp_lamp(False, "● UDP OFFLINE")
        self.cockpit.clear_telemetry()

    def _on_toggle_telemetry(self) -> None:
        if self.telemetry is None:
            self._connect_telemetry()
        else:
            if self.grind_thread and self.grind_thread.isRunning():
                self._append_log("[Telemetry] Stop AutoGrind before disconnecting UDP")
                return
            if self.recorder.is_recording:
                self._stop_recording()
            self._disconnect_telemetry()
            self._append_log("[Telemetry] Disconnected")

    def _on_toggle_record(self) -> None:
        if self.recorder.is_recording:
            self._stop_recording()
            return
        if not self._connect_telemetry():
            return
        path = self.recorder.start(get_app_dir())
        assert self.telemetry is not None
        self.telemetry.set_sample_hook(self.recorder.record)
        self.rec_btn.setText("停止录制 (0)")
        self.rec_btn.setProperty("recording", True)
        self.rec_btn.style().unpolish(self.rec_btn)
        self.rec_btn.style().polish(self.rec_btn)
        self._append_log(f"[Recording] 已开始 60Hz UDP 录制 -> {path}")

    def _stop_recording(self) -> None:
        if self.telemetry is not None:
            self.telemetry.set_sample_hook(None)
        summary = self.recorder.stop()
        self.rec_btn.setText("录制 UDP")
        self.rec_btn.setProperty("recording", False)
        self.rec_btn.style().unpolish(self.rec_btn)
        self.rec_btn.style().polish(self.rec_btn)
        if summary["path"]:
            self._append_log(
                f"[Recording] 已停止: 共 {summary['count']} 帧 ({summary['duration_sec']}s, 圈数 {summary['min_lap']}~{summary['max_lap']}) -> {summary['path']}"
            )

    def _poll_telemetry_ui(self) -> None:
        if self.telemetry is None:
            return
        p, age = self.telemetry.get_latest()
        if p is None or age > 1.0:
            self._set_udp_lamp(False, "● UDP WAIT")
            self.cockpit.clear_telemetry()
            return
        self._set_udp_lamp(True, f"● UDP {p.current_lap}/{p.total_laps}")
        self.cockpit.update_sample(p)

    def _set_running_ui(self, running: bool) -> None:
        self.cta_btn.setProperty("running", running)
        self.cta_btn.setText("Stop AutoDaytona (F12)" if running else "Start AutoDaytona (F12)")
        self.cta_btn.style().unpolish(self.cta_btn)
        self.cta_btn.style().polish(self.cta_btn)

        self.after_btn.setEnabled(running)
        if not running:
            self.after_btn.setText("Stop After Race")
            self.after_btn.setProperty("active", False)
            self.after_btn.style().unpolish(self.after_btn)
            self.after_btn.style().polish(self.after_btn)

        for widget in (
            self.ip_edit,
            self.scan_btn,
            self.conn_btn,
            self.launch_steer_spin,
            self.launch_sec_spin,
            self.launch_nos_chk,
            self.guard_spin,
            self.max_races_spin,
            self.max_minutes_spin,
            self.stop_clock_edit,
            *self._preset_btns,
            self.save_btn,
            self.key_hold_spin,
            self.short_delay_spin,
            self.long_delay_spin,
            self.total_timeout_spin,
            self.right_cnt_spin,
            self.left_steps_spin,
            self.confirm_cnt_spin,
            self.anchor_move_only_chk,
            self.anchor_test_btn,
            self.pad_test_btn,
        ):
            widget.setEnabled(not running)

    def _on_toggle_grind(self) -> None:
        if self.grind_thread and self.grind_thread.isRunning():
            self.grind_thread.request_stop()
            self.cta_btn.setEnabled(False)
            self.bottom_status.setText("STOPPING")
            self._append_log("[Control] Stopping and releasing virtual DS4...")
            return

        if any(t and t.isRunning() for t in (self.pad_thread, self.anchor_thread)):
            self._append_log("[Pad] Wait for controller test to finish first")
            return
        cfg = self._save_ui_to_cfg()
        if cfg is None or not self._connect_telemetry():
            return
        try:
            pad = self._acquire_pad()
        except Exception as exc:
            self._append_log(f"[Pad] Init failed: {exc}")
            return

        self.track.clear()
        self.alert_lbl.hide()
        assert self.telemetry is not None
        self.grind_thread = GrindThread(cfg, self.telemetry, pad)
        self.grind_thread.log_signal.connect(self._append_log)
        self.grind_thread.stats_signal.connect(self._on_grind_stats)
        self.grind_thread.finished_signal.connect(self._on_grind_finished)
        self._set_running_ui(True)
        self.bottom_status.setText("RUNNING")
        self.cockpit.fsm_strip.set_stage("PRE_RACE", "PRE_RACE")
        self.grind_thread.start()

    def _on_grind_stats(self, s: dict[str, Any]) -> None:
        state = str(s.get("state", ""))
        rst_state = str(s.get("restart_state", ""))
        phase = "PAUSED" if s.get("paused") else _en_phase(str(s.get("phase", "RUNNING")))

        fsm_key = "RACING"
        if state == LoopState.RESTARTING.value:
            fsm_key = rst_state if rst_state in self.cockpit.fsm_strip.STEPS else "POST_RACE"
        elif state == LoopState.PRE_START.value:
            fsm_key = "PRE_RACE"
        elif state == LoopState.LAUNCH.value:
            fsm_key = "WAIT_LAUNCH"
        self.cockpit.fsm_strip.set_stage(fsm_key, phase)

        self.cockpit.lap_time_val.setText(_fmt_lap_ms(int(s.get("last_lap_ms", -1))))
        steer_out = float(s.get("steer_out", 0.0))
        self.cockpit.steer_val.setText(f"{steer_out:+.0%}")
        self.cockpit.nos_unit.setText("R3 ON" if s.get("nitrous_out") else "R3 OFF")

        r2 = float(s.get("r2_out", 0.0))
        acc = float(s.get("gt7_acc", -1.0))
        acc_txt = f"{acc:.0%}" if acc >= 0 else "—"
        self.cockpit.gas_lbl.setText(f"{r2:.0%} / {acc_txt}")
        self.cockpit.gas_bar.setValue(int(round(max(0.0, min(1.0, acc if acc >= 0 else r2)) * 100)))

        if s.get("no_input"):
            self.alert_lbl.show()
        else:
            self.alert_lbl.hide()

        max_r = int(s.get("max_races", 0))
        done_r = int(s.get("completed_races", 0))
        self._refresh_cycle_kpi(done_r, max_r)
        marker = " ?" if s.get("unknown_count") else ""
        self.kpi_earned.setText(f"{int(s.get('earned', 0)):,} CR{marker}")
        self.kpi_hourly.setText(f"{int(s.get('hourly', 0)):,} CR/h")
        self.kpi_total_time.setText(_fmt_dur(float(s.get("session_elapsed_sec", 0.0))))

    def _on_grind_finished(self, reason: str) -> None:
        self._set_running_ui(False)
        self.cta_btn.setEnabled(True)
        self.alert_lbl.hide()
        self.bottom_status.setText(f"EXIT ({reason})")
        self.cockpit.fsm_strip.set_stage("", "IDLE")
        self._append_log(f"[Session] Exited ({reason})")
        if self.grind_thread and self.grind_thread.loop:
            loop = self.grind_thread.loop
            if loop.completed_races:
                self._append_log(
                    f"[Summary] Races={loop.completed_races} | Earned={loop.earned:,} CR | Unknown={loop.unknown_count}"
                )

    def _on_test_pad(self) -> None:
        if any(t and t.isRunning() for t in (self.pad_thread, self.anchor_thread, self.grind_thread)):
            return
        if self._save_ui_to_cfg() is None:
            return
        try:
            pad = self._acquire_pad()
        except Exception as exc:
            self._append_log(f"[PadTest] Init failed: {exc}")
            return
        self.pad_test_btn.setEnabled(False)
        self.pad_thread = PadTestThread(pad)
        self.pad_thread.log_signal.connect(self._append_log)
        self.pad_thread.done_signal.connect(self._on_pad_test_done)
        self.pad_thread.start()

    def _on_pad_test_done(self, _ok: bool, msg: str) -> None:
        self.pad_test_btn.setEnabled(True)
        self._append_log(f"[PadTest] {msg}")

    def _on_test_anchor(self) -> None:
        if any(t and t.isRunning() for t in (self.pad_thread, self.anchor_thread, self.grind_thread)):
            return
        cfg = self._save_ui_to_cfg()
        if cfg is None:
            return
        try:
            pad = self._acquire_pad()
        except Exception as exc:
            self._append_log(f"[AnchorTest] Init failed: {exc}")
            return
        self.anchor_test_btn.setEnabled(False)
        confirm = not bool(self.anchor_move_only_chk.isChecked())
        self.anchor_thread = AnchorTestThread(cfg["macro"], pad, confirm=confirm)
        self.anchor_thread.log_signal.connect(self._append_log)
        self.anchor_thread.done_signal.connect(self._on_anchor_test_done)
        self.anchor_thread.start()

    def _on_anchor_test_done(self, _ok: bool, msg: str) -> None:
        self.anchor_test_btn.setEnabled(True)
        self._append_log(f"[AnchorTest] {msg}")

    def _emergency_stop(self) -> None:
        if self.grind_thread and self.grind_thread.isRunning():
            self.grind_thread.request_stop()
            self._append_log("[Stop] F12 emergency stop triggered")
        if self.anchor_thread and self.anchor_thread.isRunning():
            self.anchor_thread.request_stop()

    def closeEvent(self, event: Any) -> None:
        self.telemetry_timer.stop()
        if self.recorder.is_recording:
            self._stop_recording()
        if self.grind_thread and self.grind_thread.isRunning():
            self.grind_thread.request_stop()
            if not self.grind_thread.wait(400):
                event.ignore()
                QTimer.singleShot(350, self.close)
                return
        if self.anchor_thread and self.anchor_thread.isRunning():
            self.anchor_thread.request_stop()
            self.anchor_thread.wait(1500)
        if self.pad_thread and self.pad_thread.isRunning():
            self.pad_thread.wait(1000)
        if self.scan_thread and self.scan_thread.isRunning():
            self.scan_thread.wait(1000)
        if any(t and t.isRunning() for t in (self.pad_thread, self.anchor_thread, self.scan_thread)):
            event.ignore()
            QTimer.singleShot(350, self.close)
            return
        self._unregister_hotkey()
        self._disconnect_telemetry()
        if self._real_pad is not None:
            self._real_pad.close()
            self._real_pad = None
        super().closeEvent(event)
