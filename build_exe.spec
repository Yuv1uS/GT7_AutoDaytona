# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

binaries = []
datas = [("assets/yuvius_petronas_icon_512.png", "assets"), ("assets/fonts/*", "assets/fonts")]
binaries += collect_dynamic_libs("vgamepad")
datas += collect_data_files("vgamepad")
datas += [("core/vision_worker.py", "core")]

a = Analysis(
    ["gui_app.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "vgamepad",
        "Crypto.Cipher.Salsa20",
        "keyboard",
        "gui_app",
        "core.telemetry",
        "core.pad",
        "core.config",
        "core.driver",
        "core.start_guard",
        "core.loop",
        "core.restart",
        "core.restart_fsm",
        "core.vision_observer",
        "core.finish_menu",
        "core.recorder",
        "core.paths",
        "core.screen_capture",
        "core.ocr_engine",
        "ui.brand",
        "ui.cockpit",
        "ui.dashboard",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "cv2",
        "numpy",
        "PIL",
        "winrt",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtMultimedia",
        "PySide6.QtSql",
        "PySide6.QtPdf",
        "PySide6.QtCharts",
        "PySide6.QtDesigner",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GT7_AutoDaytona",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    version="assets/VersionInfo.txt",
    icon="assets/yuvius_petronas.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="GT7_AutoDaytona",
)
