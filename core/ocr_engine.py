"""Persistent offline Windows Media OCR worker (zh-Hans-CN) with button luma scoring."""

from __future__ import annotations

import atexit
import json
import subprocess
import tempfile
import threading
import uuid
import queue
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtGui import QImage

from core.screen_capture import compute_qimage_luma, prepare_ocr_png


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PS_OCR_WORKER = r"""
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$engine = $null
try {
    $lang = [Windows.Globalization.Language]::new('zh-Hans-CN')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
} catch {}
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $engine) {
    [Console]::Out.WriteLine('{"error":"no_ocr_engine"}')
    exit 1
}

[Console]::Out.WriteLine('READY')
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $path = $line.Trim()
    if ($path -eq 'EXIT') { break }
    if (-not $path) { continue }

    $stream = $null
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

        $wImg = [int]$decoder.PixelWidth
        $hImg = [int]$decoder.PixelHeight
        $items = @()
        foreach ($ocrLine in @($res.Lines)) {
            $words = @($ocrLine.Words)
            if ($words.Count -eq 0) { continue }
            $minX = [double]::PositiveInfinity
            $minY = [double]::PositiveInfinity
            $maxX = 0.0
            $maxY = 0.0
            foreach ($wd in $words) {
                $r = $wd.BoundingRect
                if ($r.X -lt $minX) { $minX = $r.X }
                if ($r.Y -lt $minY) { $minY = $r.Y }
                if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
            }
            $txt = ($ocrLine.Text -replace '\s+', '')
            if (-not $txt) { continue }
            $items += @{
                text = $txt
                x = [int][Math]::Round($minX)
                y = [int][Math]::Round($minY)
                w = [int][Math]::Max(1, [Math]::Round($maxX - $minX))
                h = [int][Math]::Max(1, [Math]::Round($maxY - $minY))
            }
        }
        $payload = @{ width = $wImg; height = $hImg; lines = $items }
        [Console]::Out.WriteLine(($payload | ConvertTo-Json -Compress -Depth 4))
    } catch {
        $err = $_.Exception.Message -replace '[\r\n]+', ' '
        $payload = @{ error = $err; lines = @() }
        [Console]::Out.WriteLine(($payload | ConvertTo-Json -Compress -Depth 3))
    } finally {
        if ($null -ne $stream) {
            try { $stream.Dispose() } catch {}
        }
        [Console]::Out.Flush()
    }
}
"""


@dataclass(frozen=True)
class OcrBox:
    """Single OCR line normalized to [0..1] coordinates with sampled background luminance."""

    text: str
    nx: float
    ny: float
    nw: float
    nh: float
    luma: float
    is_selected: bool


class WindowsOcrEngine:
    """Thread-safe persistent PowerShell Windows.Media.Ocr wrapper."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        atexit.register(self.close)

    @staticmethod
    def _line(proc: subprocess.Popen[str], deadline: float = 5.0) -> str:
        assert proc.stdout is not None
        out = queue.Queue(maxsize=1)
        def read():
            try:
                out.put(proc.stdout.readline())
            except (OSError,ValueError):
                out.put("")
        threading.Thread(target=read, daemon=True).start()
        try:
            return out.get(timeout=deadline)
        except queue.Empty as exc:
            raise RuntimeError("OCR 响应超时") from exc

    def _ensure_worker_locked(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc

        self._kill_proc_locked()
        proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                _PS_OCR_WORKER,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        assert proc.stdout is not None
        self._proc = proc
        ready = self._line(proc,8.0).strip()
        if ready != "READY":
            stderr_txt = "请检查 Windows OCR 语言包"
            try:
                proc.kill()
            except Exception:
                pass
            raise RuntimeError(f"Windows OCR 初始化失败: {ready or stderr_txt or '未知错误'}")

        self._proc = proc
        return proc

    def _query_raw(self, image_path: Path) -> dict[str, Any]:
        resolved = str(image_path.resolve())
        with self._lock:
            last_exc: Exception | None = None
            for _attempt in range(2):
                try:
                    proc = self._ensure_worker_locked()
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(resolved + "\n")
                    proc.stdin.flush()
                    line = self._line(proc)
                    if not line:
                        raise RuntimeError("Windows OCR 进程意外退出")
                    data = json.loads(line)
                    if not isinstance(data, dict):
                        raise RuntimeError("Windows OCR 返回格式无效")
                    return data
                except Exception as exc:
                    last_exc = exc
                    self._kill_proc_locked()
            raise RuntimeError(f"Windows OCR 识别失败: {last_exc}")

    def recognize_image_file(
        self,
        image_path: Path,
        source_qimage: QImage | None = None,
        highlight_luma: float = 148.0,
    ) -> list[OcrBox]:
        """Recognize text boxes in an image file and optionally score button pill luminance."""
        raw = self._query_raw(image_path)
        if raw.get("error"):
            raise RuntimeError(f"OCR 识别报错: {raw['error']}")

        img_w = max(1, int(raw.get("width") or 1))
        img_h = max(1, int(raw.get("height") or 1))
        src_img = source_qimage
        if src_img is None:
            loaded = QImage(str(image_path))
            if not loaded.isNull():
                src_img = loaded

        boxes: list[OcrBox] = []
        for item in raw.get("lines", []) or []:
            txt = str(item.get("text", "")).strip()
            if not txt:
                continue
            nx = max(0.0, min(1.0, float(item.get("x", 0)) / img_w))
            ny = max(0.0, min(1.0, float(item.get("y", 0)) / img_h))
            nw = max(0.001, min(1.0 - nx, float(item.get("w", 1)) / img_w))
            nh = max(0.001, min(1.0 - ny, float(item.get("h", 1)) / img_h))

            luma = 0.0
            if src_img is not None and not src_img.isNull():
                bx0 = max(0.0, nx - 0.03)
                by0 = max(0.0, ny - 0.015)
                bx1 = min(1.0, nx + nw + 0.03)
                by1 = min(1.0, ny + nh + 0.015)
                sw = src_img.width()
                sh = src_img.height()
                luma = compute_qimage_luma(
                    src_img,
                    int(bx0 * sw),
                    int(by0 * sh),
                    max(1, int((bx1 - bx0) * sw)),
                    max(1, int((by1 - by0) * sh)),
                    grid=8,
                )

            boxes.append(
                OcrBox(
                    text=txt,
                    nx=nx,
                    ny=ny,
                    nw=nw,
                    nh=nh,
                    luma=round(luma, 1),
                    is_selected=bool(luma >= highlight_luma),
                )
            )
        return boxes

    def recognize_qimage(
        self,
        img: QImage,
        highlight_luma: float = 148.0,
        target_width: int = 1600,
    ) -> list[OcrBox]:
        """Scale and recognize an in-memory QImage via temporary PNG file."""
        tmp_path = Path(tempfile.gettempdir()) / f"gt7_ocr_{uuid.uuid4().hex}.png"
        try:
            prepare_ocr_png(img, tmp_path, target_width=target_width)
            return self.recognize_image_file(
                tmp_path,
                source_qimage=img,
                highlight_luma=highlight_luma,
            )
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _kill_proc_locked(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.poll() is None:
                if self._proc.stdin is not None:
                    self._proc.stdin.write("EXIT\n")
                    self._proc.stdin.flush()
                self._proc.wait(timeout=1.0)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        finally:
            for pipe in (self._proc.stdin,self._proc.stdout,self._proc.stderr):
                if pipe:
                    try:pipe.close()
                    except OSError:pass
            self._proc = None

    def close(self) -> None:
        atexit.unregister(self.close)
        with self._lock:
            self._kill_proc_locked()
