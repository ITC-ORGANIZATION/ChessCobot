"""JSON-lines client for the robot middleware.

The middleware is a TCP **server** on ``127.0.0.1:8080``.  This client:

* appends the framing newline required by ``reader.readline()`` on the server,
* sends ``ai_identify`` on connect,
* keeps a reader task alive for ``status`` / ``error`` messages,
* reconnects with a small backoff if the middleware restarts.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable, Dict, Optional


class MiddlewareClient:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8080,
        on_message: Optional[Callable[[Dict[str, Any]], Any]] = None,
        on_connect: Optional[Callable[[], Any]] = None,
        on_disconnect: Optional[Callable[[], Any]] = None,
        ai_id: str = "chess_vision_ai",
    ):
        self.host = host
        self.port = int(port)
        self.on_message = on_message
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect
        self.ai_id = ai_id

        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self._lock = asyncio.Lock()
        self._closed = False
        self._connected = False

    @property
    def connected(self) -> bool:
        return bool(self._connected and self.writer is not None and not self.writer.is_closing())

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    # ------------------------------------------------------------------
    # connection
    # ------------------------------------------------------------------
    async def connect(self, retries: int = 0, delay: float = 1.0) -> bool:
        if self.connected:
            return True
        async with self._lock:
            if self.connected:
                return True
            attempt = 0
            while not self._closed:
                t0 = time.perf_counter()
                try:
                    self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
                    self._connected = True
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    print(f"[middleware] connected {self.address} in {elapsed_ms:.1f}ms")
                    if self.on_connect is not None:
                        try:
                            self.on_connect()
                        except Exception:
                            pass
                    await self.send_json({"type": "ai_identify", "ai_id": self.ai_id}, force=True)
                    return True
                except (OSError, asyncio.TimeoutError) as exc:
                    attempt += 1
                    if attempt > retries:
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        print(f"[middleware] connect failed ({elapsed_ms:.1f}ms): {exc}")
                        return False
                    await asyncio.sleep(delay)
            return False

    async def _drop(self) -> None:
        writer, self.writer = self.writer, None
        self.reader = None
        was_connected = self._connected
        self._connected = False
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        if was_connected:
            print("[middleware] disconnected")
            if self.on_disconnect is not None:
                try:
                    self.on_disconnect()
                except Exception:
                    pass

    async def close(self) -> None:
        self._closed = True
        await self._drop()

    # ------------------------------------------------------------------
    # sending
    # ------------------------------------------------------------------
    async def send(self, message: str, force: bool = False) -> bool:
        if not self.connected:
            if not force:
                print("[middleware] not connected, drop message")
                return False
            if not await self.connect():
                return False
        writer = self.writer
        if writer is None:
            return False
        try:
            line = message if message.endswith("\n") else message + "\n"
            writer.write(line.encode("utf-8"))
            await writer.drain()
            return True
        except (OSError, ConnectionResetError, BrokenPipeError) as exc:
            print(f"[middleware] send failed: {exc}")
            await self._drop()
            return False

    async def send_json(self, payload: Dict[str, Any], force: bool = False) -> bool:
        return await self.send(json.dumps(payload, ensure_ascii=False), force=force)

    # ------------------------------------------------------------------
    # receiving
    # ------------------------------------------------------------------
    async def listen_once(self) -> None:
        reader = self.reader
        if reader is None:
            return
        try:
            while not self._closed:
                line = await reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    print(f"[middleware] bad JSON: {text[:120]}")
                    continue
                if self.on_message is not None:
                    try:
                        self.on_message(payload)
                    except Exception as exc:
                        print(f"[middleware] message callback failed: {exc}")
        except (ConnectionResetError, OSError) as exc:
            print(f"[middleware] read failed: {exc}")
        finally:
            await self._drop()

    async def run(self, retry_delay: float = 1.0) -> None:
        """Connect, read, reconnect until :meth:`close` is called."""

        while not self._closed:
            if not self.connected:
                ok = await self.connect()
                if not ok:
                    await asyncio.sleep(retry_delay)
                    continue
            await self.listen_once()
            if not self._closed:
                await asyncio.sleep(retry_delay)
