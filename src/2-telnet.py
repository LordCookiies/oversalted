# --------------------------------------------------------------------------- telnet

# Log lines start with a timestamp: "2024-05-01T12:00:00 1234.567 INF ..."
# Command output does not, which is how we capture the response of a command.
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\s")
IAC_RE = re.compile(rb"\xff[\xfb-\xfe].|\xff[\xf0-\xfa]", re.S)
CHAT_RE = re.compile(
    r"Chat \(from '(?P<src>[^']*)', entity id '(?P<eid>[^']*)', to '(?P<to>[^']*)'\): "
    r"'(?P<name>.*?)': (?P<msg>.*)$"
)
GMSG_RE = re.compile(r"\bGMSG: (?P<msg>.*)$")
PLAYER_RE = re.compile(r"^\s*\d+\. id=(?P<id>\d+), (?P<name>.*?), pos=")
TOTAL_RE = re.compile(r"Total of (\d+) in the game")
TIME_RE = re.compile(r"Day (\d+), (\d{1,2}:\d{2})")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class AuthError(Exception):
    pass


class TelnetClient:
    """Keeps a connection to the 7DTD telnet console open, reconnecting forever."""

    def __init__(self, host, port, password, on_line, on_state):
        self.host, self.port, self.password = host, port, password
        self._on_line = on_line
        self._on_state = on_state
        self.connected = False
        self._writer = None
        self._lock = asyncio.Lock()
        self._capture = None
        self._capture_last = 0.0
        self._quiet = False
        self.gate = None          # optional: only connect while this returns True (the game runs elsewhere)
        self.tunnel = False       # through SSH: a connection without any greeting isn't a game console

    async def run(self):
        delay = 5
        said = None
        while True:
            if self.gate is not None and not self.gate():
                await asyncio.sleep(2)
                continue
            wait = delay
            try:
                await self._session()
                reason = "connection closed by server"
                delay = 5
            except AuthError as e:
                reason = str(e)
                wait = 300  # don't get our IP blocked for too many failed logins
            except asyncio.CancelledError:
                raise
            except (OSError, ConnectionError, asyncio.TimeoutError) as e:
                reason = str(e) or e.__class__.__name__
                delay = min(delay * 2, 30)
            except Exception as e:  # pragma: no cover - safety net
                log.exception("Unexpected telnet error")
                reason = repr(e)
            if reason != said:
                log.warning("Telnet: %s (retrying in %ss)", reason, wait)
                said = reason
            await self._on_state(False, reason)
            await asyncio.sleep(wait)

    async def _session(self):
        log.debug("Connecting to telnet %s:%s", self.host, self.port)
        reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 10)
        try:
            buf = await self._login(reader, writer)
            self._writer = writer
            self.connected = True
            log.info("Telnet connected")
            await self._on_state(True, None)
            while True:
                *lines, buf = buf.split(b"\n")
                for raw in lines:
                    self._handle(raw)
                chunk = await reader.read(65536)
                if not chunk:
                    return
                buf += IAC_RE.sub(b"", chunk)
        finally:
            self.connected = False
            self._writer = None
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _login(self, reader, writer):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 20
        buf, sent = b"", False
        while loop.time() < deadline:
            try:
                chunk = await asyncio.wait_for(reader.read(4096), 3)
            except asyncio.TimeoutError:
                if not sent and self.tunnel and not buf:
                    raise ConnectionError("no answer from the game console yet")
                if not sent:
                    return buf  # no password prompt: console is open
                continue
            if not chunk:
                raise ConnectionError("server closed the connection during login")
            buf += IAC_RE.sub(b"", chunk)
            low = buf.lower()
            if b"incorrect" in low or b"wrong password" in low:
                raise AuthError("telnet login failed: wrong TELNET_PASSWORD")
            if sent and b"logon successful" in low:
                end = buf.find(b"\n", low.find(b"logon successful"))
                return buf[end + 1:] if end >= 0 else b""
            if not sent and b"password" in low:
                if not self.password:
                    raise AuthError("server asks for a telnet password but TELNET_PASSWORD is empty")
                writer.write(self.password.encode("utf-8") + b"\r\n")
                await writer.drain()
                sent, buf = True, b""
            elif not sent and b"connected with" in low:
                return buf
        raise ConnectionError("timed out during telnet login")

    def _handle(self, raw):
        line = raw.decode("utf-8", "replace").rstrip()
        if not line.strip():
            return
        if self._capture is not None:
            if not TS_RE.match(line):
                self._capture.append(line)
                self._capture_last = time.monotonic()
                if self._quiet:
                    return
            elif self._quiet and "Executing command '" in line and "by Telnet" in line:
                return
        self._on_line(line)

    def _write(self, cmd):
        if not self.connected or self._writer is None:
            raise ConnectionError("not connected to the game server")
        cmd = cmd.replace("\r", " ").replace("\n", " ")
        self._writer.write((cmd + "\r\n").encode("utf-8"))

    async def send(self, cmd):
        async with self._lock:
            self._write(cmd)
            await self._writer.drain()

    async def run_command(self, cmd, timeout=3.0, quiet=False):
        """Send a command and return the (un-timestamped) output lines it produced."""
        async with self._lock:
            self._capture, self._quiet, self._capture_last = [], quiet, 0.0
            try:
                self._write(cmd)
                await self._writer.drain()
                start = time.monotonic()
                while time.monotonic() - start < timeout:
                    await asyncio.sleep(0.1)
                    if self._capture and time.monotonic() - self._capture_last > 0.6:
                        break
                return list(self._capture)
            finally:
                self._capture, self._quiet = None, False


