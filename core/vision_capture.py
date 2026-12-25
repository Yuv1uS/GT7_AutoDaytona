"""Request a new Veyra-only frame through Windows Graphics Capture."""
import base64
import os
from pathlib import Path
import queue
import subprocess
import threading
from PySide6.QtGui import QImage


class WindowStream:
    def __init__(self):
        self.process = None
        self.hwnd = None

    def _open(self, hwnd):
        self.close()
        python = Path(os.environ['LOCALAPPDATA']) / 'ClubmanSharp-OilService/vision/Scripts/python.exe'
        worker = Path(__file__).with_name('vision_worker.py')
        self.process = subprocess.Popen(
            [str(python), '-I', '-B', '-u', str(worker), str(int(hwnd))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.hwnd = hwnd
        self.messages = queue.Queue(maxsize=2)
        threading.Thread(target=self._receive, args=(self.process, self.messages), daemon=True).start()

    @staticmethod
    def _receive(process, messages):
        try:
            with process.stdout:
                for line in process.stdout:
                    messages.put_nowait(line.rstrip())
        except (OSError, queue.Full):
            pass
        finally:
            if not messages.full():
                messages.put_nowait(None)

    def read(self, hwnd):
        try:
            if self.process is None or self.hwnd != hwnd or self.process.poll() is not None:
                self._open(hwnd)
            self.process.stdin.write(b'read\n')
            self.process.stdin.flush()
            data = self.messages.get(timeout=3.5)
            if data and data != b'empty':
                image = QImage.fromData(base64.b64decode(data, validate=True), 'JPG')
                if not image.isNull():
                    return image
        except (OSError, ValueError, queue.Empty):
            pass
        self.close()
        return None

    def close(self):
        proc, self.process = self.process, None
        if proc:
            try:
                proc.stdin.close()
                proc.wait(timeout=.45)
            except (OSError, subprocess.TimeoutExpired):
                # EOF closes this worker after its current read. Never kill another process.
                pass

