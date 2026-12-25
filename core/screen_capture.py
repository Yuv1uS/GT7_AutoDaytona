"""Win32 window discovery, zero-conflict screen capture, and QImage luminance helpers."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


PW_RENDERFULLCONTENT = 2
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
BI_RGB = 0
DIB_RGB_COLORS = 0
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9


@dataclass(frozen=True)
class WindowInfo:
    """Metadata for a discovered capture-client window."""

    hwnd: int
    title: str
    process_name: str
    left: int
    top: int
    width: int
    height: int


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wt.DWORD * 3),
    ]


_user32 = ctypes.WinDLL("user32")
_gdi32 = ctypes.WinDLL("gdi32")
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# These handles are pointer-sized. Unspecified ctypes return values truncate them on x64.
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.OpenProcess.argtypes = [wt.DWORD,wt.BOOL,wt.DWORD]
_kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE,wt.DWORD,wt.LPWSTR,ctypes.POINTER(wt.DWORD)]
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_user32.GetDC.restype = wt.HDC
_user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
_user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
_gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
_gdi32.CreateCompatibleDC.restype = wt.HDC
_gdi32.CreateDIBSection.argtypes = [wt.HDC,ctypes.POINTER(_BITMAPINFO),wt.UINT,
                                     ctypes.POINTER(ctypes.c_void_p),wt.HANDLE,wt.DWORD]
_gdi32.CreateDIBSection.restype = wt.HBITMAP
_gdi32.SelectObject.argtypes = [wt.HDC,wt.HANDLE]
_gdi32.SelectObject.restype = wt.HANDLE
_gdi32.DeleteObject.argtypes = [wt.HANDLE]
_gdi32.DeleteDC.argtypes = [wt.HDC]
_gdi32.BitBlt.argtypes = [wt.HDC,wt.INT,wt.INT,wt.INT,wt.INT,wt.HDC,wt.INT,wt.INT,wt.DWORD]


def _get_process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wt.DWORD(len(buf))
        ok = _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        if not ok:
            return ""
        return Path(buf.value).name.lower()
    except Exception:
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    if not _user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect)):
        return 0, 0, 0, 0
    return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)


def find_target_window(
    keywords: Sequence[str] = ("veyra",),
    process_names: Sequence[str] = ("veyra_qml_ui.exe", "veyra.exe"),
) -> WindowInfo | None:
    """Find the largest visible non-minimized target window by process name or title keyword."""
    norm_procs = {p.strip().lower() for p in process_names if p and p.strip()}
    norm_kws = [k.strip().lower() for k in keywords if k and k.strip()]

    candidates: list[tuple[int, int, WindowInfo]] = []
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not _user32.IsWindowVisible(wt.HWND(hwnd)):
            return True
        if _user32.IsIconic(wt.HWND(hwnd)):
            return True

        left, top, width, height = _get_window_rect(hwnd)
        if width < 200 or height < 150:
            return True

        title_len = _user32.GetWindowTextLengthW(wt.HWND(hwnd))
        title_buf = ctypes.create_unicode_buffer(max(1, title_len + 1))
        if title_len > 0:
            _user32.GetWindowTextW(wt.HWND(hwnd), title_buf, title_len + 1)
        title = title_buf.value.strip()

        if "GT7 AUTOPILOT" in title.upper():
            return True

        pid = wt.DWORD(0)
        _user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        proc_name = _get_process_name(int(pid.value))

        proc_hit = proc_name in norm_procs if proc_name else False
        kw_hit = any(kw in title.lower() for kw in norm_kws) if title else False
        if not proc_hit and not (not proc_name and kw_hit and title.lower().startswith('veyra ')):
            return True

        priority = 2 if proc_hit else 1
        info = WindowInfo(
            hwnd=int(hwnd),
            title=title or proc_name or f"HWND:{hwnd}",
            process_name=proc_name,
            left=left,
            top=top,
            width=width,
            height=height,
        )
        candidates.append((priority, width * height, info))
        return True

    _user32.EnumWindows(enum_proc_type(_callback), 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def focus_hwnd(hwnd: int) -> bool:
    """Bring a target HWND to foreground best-effort."""
    if hwnd <= 0:
        return False
    try:
        target = wt.HWND(hwnd)
        if _user32.IsIconic(target):
            _user32.ShowWindow(target, SW_RESTORE)
        _user32.SetForegroundWindow(target)
        return True
    except Exception:
        return False


def compute_qimage_luma(
    img: QImage,
    x: int,
    y: int,
    w: int,
    h: int,
    grid: int = 8,
) -> float:
    """Compute average Rec.601 luminance (0..255) over a sampled grid inside a rectangle."""
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        return 0.0

    x0 = max(0, min(img.width() - 1, int(x)))
    y0 = max(0, min(img.height() - 1, int(y)))
    x1 = max(x0 + 1, min(img.width(), int(x + max(1, w))))
    y1 = max(y0 + 1, min(img.height(), int(y + max(1, h))))

    steps = max(2, int(grid))
    rw = x1 - x0
    rh = y1 - y0
    total = 0.0
    count = 0

    for gy in range(steps):
        py = min(y1 - 1, y0 + int((gy + 0.5) * rh / steps))
        for gx in range(steps):
            px = min(x1 - 1, x0 + int((gx + 0.5) * rw / steps))
            rgb = img.pixel(px, py)
            r = (rgb >> 16) & 0xFF
            g = (rgb >> 8) & 0xFF
            b = rgb & 0xFF
            total += 0.299 * r + 0.587 * g + 0.114 * b
            count += 1

    return total / count if count > 0 else 0.0


def _capture_with_dib(width: int, height: int, draw_fn) -> QImage | None:
    if width <= 0 or height <= 0:
        return None

    screen_dc = _user32.GetDC(None)
    if not screen_dc:
        return None
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    if not mem_dc:
        _user32.ReleaseDC(None, screen_dc)
        return None

    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits_ptr = ctypes.c_void_p()
    hbitmap = _gdi32.CreateDIBSection(
        mem_dc,
        ctypes.byref(bmi),
        DIB_RGB_COLORS,
        ctypes.byref(bits_ptr),
        None,
        0,
    )
    if not hbitmap or not bits_ptr.value:
        if hbitmap:
            _gdi32.DeleteObject(hbitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(None, screen_dc)
        return None

    old_obj = _gdi32.SelectObject(mem_dc, hbitmap)
    try:
        ok = draw_fn(screen_dc, mem_dc)
        if not ok:
            return None
        _gdi32.GdiFlush()
        buf = ctypes.string_at(bits_ptr.value, width * height * 4)
        # BI_RGB stores BGRX. The unused byte is not transparency.
        img = QImage(buf, width, height, width * 4, QImage.Format.Format_RGB32).copy()
        return img if not img.isNull() else None
    finally:
        if old_obj:
            _gdi32.SelectObject(mem_dc, old_obj)
        _gdi32.DeleteObject(hbitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(None, screen_dc)


def capture_window_qimage(hwnd: int, *, desktop=True) -> tuple[QImage | None, str]:
    """Capture target window using PrintWindow first, then desktop BitBlt fallback."""
    if hwnd <= 0 or not _user32.IsWindow(wt.HWND(hwnd)):
        return None, "目标窗口句柄无效"
    if _user32.IsIconic(wt.HWND(hwnd)):
        return None, "Veyra 窗口已最小化，请还原后再识别"

    left, top, width, height = _get_window_rect(hwnd)
    if width <= 0 or height <= 0:
        return None, "Veyra 窗口尺寸无效"

    img_pw = _capture_with_dib(
        width,
        height,
        lambda _src_dc, dst_dc: bool(
            _user32.PrintWindow(wt.HWND(hwnd), dst_dc, PW_RENDERFULLCONTENT)
        ),
    )
    if img_pw is not None and compute_qimage_luma(img_pw, 0, 0, width, height, grid=10) >= 4.0:
        return img_pw, "PrintWindow"

    if not desktop:
        return None, "无法获取独立窗口画面"
    img_bitblt = _capture_with_dib(
        width,
        height,
        lambda src_dc, dst_dc: bool(
            _gdi32.BitBlt(
                dst_dc,
                0,
                0,
                width,
                height,
                src_dc,
                left,
                top,
                SRCCOPY | CAPTUREBLT,
            )
        ),
    )
    if (
        img_bitblt is not None
        and compute_qimage_luma(img_bitblt, 0, 0, width, height, grid=10) >= 4.0
    ):
        return img_bitblt, "ScreenRegion"

    return None, "未捕获到有效画面（请确认 Veyra 未最小化且正在显示游戏画面）"


def prepare_ocr_png(img: QImage, out_path: Path, target_width: int = 1600) -> tuple[int, int]:
    """Smoothly upscale a screenshot if needed and save it as PNG for OCR."""
    if img.isNull():
        raise ValueError("无法保存空图像到 OCR 文件")
    work = img
    if target_width > 0 and img.width() < target_width:
        work = img.scaledToWidth(int(target_width), Qt.TransformationMode.SmoothTransformation)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not work.save(str(out_path), "PNG"):
        raise RuntimeError(f"无法写入临时 OCR 截图: {out_path}")
    return work.width(), work.height()
