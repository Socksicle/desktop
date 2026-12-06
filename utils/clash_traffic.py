"""Live traffic speed monitor over sing-box's Clash API (/traffic)."""
import http.client
import json
import logging
import socket
import threading
from typing import Callable

log = logging.getLogger(__name__)

_CONNECT_TIMEOUT_S = 2.5
_MAX_STARTUP_RETRIES = 3
_RETRY_DELAY_S = 0.5


def format_speed(bytes_per_sec: int | float) -> str:
    """Format a byte-per-second rate into a compact human-readable string."""
    val = max(0.0, float(bytes_per_sec))
    if val < 1024:
        return f"{int(val)} B/s"
    if val < 1024 * 1024:
        return f"{val / 1024:.1f} KB/s"
    if val < 1024 * 1024 * 1024:
        return f"{val / (1024 * 1024):.1f} MB/s"
    return f"{val / (1024 * 1024 * 1024):.2f} GB/s"


class ClashTrafficMonitor:
    """Streams ``GET /traffic`` from a local Clash API controller."""

    def __init__(
        self,
        port: int,
        secret: str | None,
        on_traffic: Callable[[int, int], None],
    ):
        self._port = int(port)
        self._secret = secret
        self._on_traffic = on_traffic
        self._stop_event = threading.Event()
        self._conn_lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="clash-traffic",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._conn_lock:
            conn = self._conn
            self._conn = None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def _open_stream(self) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=_CONNECT_TIMEOUT_S)
        with self._conn_lock:
            if self._stop_event.is_set():
                conn.close()
                raise InterruptedError("stopped")
            self._conn = conn
        headers = {}
        if self._secret:
            headers["Authorization"] = f"Bearer {self._secret}"
        conn.request("GET", "/traffic", headers=headers)
        resp = conn.getresponse()
        if resp.status != 200:
            raise OSError(f"Unexpected Clash API /traffic status: {resp.status}")
        return conn, resp

    def _run(self) -> None:
        received_any = False
        attempts = 0
        while not self._stop_event.is_set():
            conn = None
            try:
                conn, resp = self._open_stream()
                while not self._stop_event.is_set():
                    try:
                        line = resp.readline()
                    except (socket.timeout, TimeoutError):
                        continue
                    except AttributeError:
                        # Concurrent conn.close() during stop() clears resp.fp while readline() is reading.
                        break
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    up = max(0, int(data.get("up", 0) or 0))
                    down = max(0, int(data.get("down", 0) or 0))
                    received_any = True
                    self._on_traffic(up, down)
                # Stream ended cleanly (e.g. engine stopped)
                break
            except InterruptedError:
                break
            except (OSError, http.client.HTTPException, ValueError) as e:
                if self._stop_event.is_set():
                    break
                attempts += 1
                if received_any or attempts >= _MAX_STARTUP_RETRIES:
                    log.debug("Clash traffic stream stopped: %s", e)
                    break
                if self._stop_event.wait(_RETRY_DELAY_S):
                    break
            finally:
                with self._conn_lock:
                    if self._conn is conn:
                        self._conn = None
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass
