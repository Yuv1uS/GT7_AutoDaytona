"""GT7 native LAN UDP telemetry client (Salsa20 decryption & packet parser)."""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable


GT7_KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
GT7_IV_XOR = 0xDEADBEAF
GT7_MAGIC = 0x47375330  # "G7S0" in little-endian
GT7_PACKET_MIN_LEN = 296


@dataclass(frozen=True)
class TelemetrySample:
    timestamp: float
    package_id: int
    speed_kmh: float
    rpm: float
    gear: int
    current_lap: int
    total_laps: int
    car_on_track: bool
    is_paused: bool
    is_loading: bool
    in_gear: bool
    x: float=0.
    z: float=0.
    last_ms: int=-1
    car_id: int=0
    field_size: int=0
    yaw_rate: float=0.
    accelerator: float=-1.
    brake: float=-1.
    vx: float=0.
    vz: float=0.
    gas_level: float=0.
    gas_capacity: float=0.
    time_of_day_ms: int=0
    pre_race_start_pos: int=-1


def decrypt_gt7_packet(data: bytes) -> bytes:
    """Decrypt a GT7 UDP telemetry packet using Salsa20."""
    if len(data) < 0x70:
        return b""

    from Crypto.Cipher import Salsa20  # type: ignore

    oiv = data[0x40:0x44]
    iv1 = int.from_bytes(oiv, byteorder="little")
    iv2 = iv1 ^ GT7_IV_XOR
    nonce = iv2.to_bytes(4, "little") + iv1.to_bytes(4, "little")

    cipher = Salsa20.new(key=GT7_KEY, nonce=nonce)
    ddata = cipher.decrypt(data)
    if len(ddata) < 4 or int.from_bytes(ddata[0:4], "little") != GT7_MAGIC:
        return b""
    return ddata


def encrypt_gt7_packet_for_test(plain: bytes, iv1: int = 0x12345678) -> bytes:
    """Encrypt a synthetic 296-byte GT7 telemetry payload for unit testing."""
    from Crypto.Cipher import Salsa20  # type: ignore

    buf = bytearray(plain.ljust(GT7_PACKET_MIN_LEN, b"\x00"))
    struct.pack_into("<I", buf, 0x00, GT7_MAGIC)
    iv2 = iv1 ^ GT7_IV_XOR
    nonce = iv2.to_bytes(4, "little") + iv1.to_bytes(4, "little")
    cipher = Salsa20.new(key=GT7_KEY, nonce=nonce)
    enc = bytearray(cipher.encrypt(bytes(buf)))
    enc[0x40:0x44] = iv1.to_bytes(4, "little")
    return bytes(enc)


def parse_gt7_packet(ddata: bytes, now: float | None = None) -> TelemetrySample | None:
    """Parse decrypted GT7 telemetry payload into TelemetrySample."""
    if len(ddata) < 0x92:
        return None
    if int.from_bytes(ddata[0:4], "little") != GT7_MAGIC:
        return None

    ts = time.monotonic() if now is None else now
    rpm = float(struct.unpack_from("<f", ddata, 0x3C)[0])
    speed_ms = float(struct.unpack_from("<f", ddata, 0x4C)[0])
    package_id = int(struct.unpack_from("<i", ddata, 0x70)[0])
    current_lap = int(struct.unpack_from("<h", ddata, 0x74)[0])
    total_laps = int(struct.unpack_from("<h", ddata, 0x76)[0])
    flags = int(struct.unpack_from("<H", ddata, 0x8E)[0])
    gear_byte = int(ddata[0x90])
    gear = gear_byte & 0x0F

    gas_level = float(struct.unpack_from("<f", ddata, 0x44)[0])
    gas_capacity = float(struct.unpack_from("<f", ddata, 0x48)[0])
    time_of_day_ms = int(struct.unpack_from("<i", ddata, 0x80)[0])
    pre_race_start_pos = int(struct.unpack_from("<h", ddata, 0x84)[0])

    return TelemetrySample(
        timestamp=ts, accelerator=ddata[0x91]/255, brake=ddata[0x92]/255 if len(ddata)>0x92 else -1., yaw_rate=struct.unpack_from('<f',ddata,0x30)[0], field_size=struct.unpack_from('<h',ddata,0x86)[0], vx=struct.unpack_from('<f',ddata,0x10)[0], vz=struct.unpack_from('<f',ddata,0x18)[0], x=struct.unpack_from("<f",ddata,4)[0], z=struct.unpack_from("<f",ddata,12)[0],
        last_ms=struct.unpack_from("<i",ddata,0x7c)[0], car_id=struct.unpack_from("<i",ddata,0x124)[0] if len(ddata)>=296 else 0,
        gas_level=gas_level,
        gas_capacity=gas_capacity,
        time_of_day_ms=time_of_day_ms,
        pre_race_start_pos=pre_race_start_pos,
        package_id=package_id,
        speed_kmh=max(0.0, speed_ms * 3.6),
        rpm=max(0.0, rpm),
        gear=gear,
        current_lap=current_lap,
        total_laps=total_laps,
        car_on_track=bool(flags & (1 << 0)),
        is_paused=bool(flags & (1 << 1)),
        is_loading=bool(flags & (1 << 2)),
        in_gear=bool(flags & (1 << 3)),
    )


def _get_local_ipv4() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return None


def scan_lan_for_ps5(
    send_port: int = 33739,
    listen_port: int = 33740,
    timeout: float = 2.0,
) -> str | None:
    """Broadcast heartbeat across the local /24 subnet to discover a PS5 running GT7."""
    local_ip = _get_local_ipv4()
    if not local_ip or "." not in local_ip:
        return None
    prefix = ".".join(local_ip.split(".")[:3])

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1) if hasattr(socket,"SO_EXCLUSIVEADDRUSE") else None
        sock.bind(("0.0.0.0", listen_port))
        sock.settimeout(0.25)

        for host in range(1, 255):
            target = f"{prefix}.{host}"
            if target == local_ip:
                continue
            try:
                sock.sendto(b"A", (target, send_port))
            except OSError:
                pass

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(2048)
                ddata = decrypt_gt7_packet(data)
                if ddata and parse_gt7_packet(ddata) is not None:
                    return str(addr[0])
            except socket.timeout:
                continue
    except OSError:
        return None
    finally:
        sock.close()
    return None


class GT7TelemetryClient:
    """Background UDP telemetry receiver + heartbeat sender for GT7."""

    def __init__(
        self,
        ps5_ip: str,
        send_port: int = 33739,
        listen_port: int = 33740,
        log_fn: Callable[[str], None] = print,
    ) -> None:
        self.ps5_ip = ps5_ip.strip()
        self.send_port = int(send_port)
        self.listen_port = int(listen_port)
        self.log_fn = log_fn

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._latest_sample: TelemetrySample | None = None
        self._latest_rx_ts: float = 0.0
        self.trace_hook = None
        self._sample_hook: Callable[[TelemetrySample], None] | None = None

    def set_sample_hook(self, hook: Callable[[TelemetrySample], None] | None) -> None:
        self._sample_hook = hook

    def start(self) -> None:
        if not self.ps5_ip:
            raise ValueError("PS5 IP is empty; enter IP or click Scan LAN.")

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1) if hasattr(socket,"SO_EXCLUSIVEADDRUSE") else None
            try:sock.bind(("0.0.0.0", self.listen_port))
            except OSError as exc:
                sock.close()
                raise RuntimeError("UDP port busy; close other instance first") from exc
            sock.settimeout(0.25)
        except OSError as exc:
            sock.close()
            raise RuntimeError(f"UDP port {self.listen_port} busy or unavailable: {exc}") from exc

        self._sock = sock
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _send_heartbeat(self) -> None:
        if self._sock is None:
            return
        try:
            self._sock.sendto(b"A", (self.ps5_ip, self.send_port))
        except OSError:
            pass

    def _loop(self) -> None:
        last_hb = 0.0
        while not self._stop_event.is_set() and self._sock is not None:
            now = time.monotonic()
            if now - last_hb >= 1.0:
                self._send_heartbeat()
                last_hb = now

            try:
                data, _addr = self._sock.recvfrom(2048)
                if _addr[0]!=self.ps5_ip:continue
            except socket.timeout:
                continue
            except OSError:
                break

            ddata = decrypt_gt7_packet(data)
            if not ddata:
                continue
            sample = parse_gt7_packet(ddata, now=time.monotonic())
            if sample is not None:
                with self._lock:
                    self._latest_sample = sample
                    self._latest_rx_ts = sample.timestamp
                trace = self.trace_hook
                if trace is not None:
                    trace(sample)
                hook = self._sample_hook
                if hook is not None:
                    try:
                        hook(sample)
                    except Exception:
                        pass

    def get_latest(self) -> tuple[TelemetrySample | None, float]:
        with self._lock:
            if self._latest_sample is None:
                return None, 0.0
            return self._latest_sample, time.monotonic() - self._latest_rx_ts

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
