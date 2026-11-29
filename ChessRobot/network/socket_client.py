"""Small JSON-lines TCP client (kept for compatibility).

The AI process uses :class:`network.middleware_client.MiddlewareClient`, which
also listens for status messages and reconnects.  This class remains the
minimal client used by older examples and by ``FEN.tcp_config``.
"""

from __future__ import annotations

import asyncio


class TCPClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 8080):
        self.host = host
        self.port = port
        self.reader = None
        self.writer = None
        self.last_message = None

    async def connect(self):
        """Establish TCP connection."""
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        print(f"Connected to {self.host}:{self.port}")

    async def send(self, message: str) -> bool:
        """Send one JSON line. Returns ``False`` if the connection is gone."""

        if self.writer is None:
            raise RuntimeError("TCP connection is not established")
        if self.last_message == message:
            print("Duplicate message, not sending.")
            return True
        line = message if message.endswith("\n") else message + "\n"
        try:
            self.writer.write(line.encode("utf-8"))
            await self.writer.drain()
        except (OSError, ConnectionResetError, BrokenPipeError) as exc:
            print(f"Send failed: {exc}")
            return False
        self.last_message = message
        print(f"Sending: {message}")
        return True

    async def receive(self) -> str:
        """Receive one line from the server."""
        if self.reader is None:
            raise RuntimeError("TCP connection is not established")
        data = await self.reader.readline()
        response = data.decode("utf-8").strip()
        print(f"Received: {response}")
        return response

    async def close(self):
        """Close the TCP connection."""
        if self.writer:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
            print("Connection closed")
            self.reader = None
            self.writer = None


async def main():  # pragma: no cover - manual smoke test
    client = TCPClient(host="127.0.0.1", port=8080)
    await client.connect()
    await client.send("Hello from TCP client class!")
    await client.receive()
    await client.close()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
