# --------------------------------------------------------------------------- Minecraft (Java edition) server
# The Minecraft server runs in its OWN container/machine. The bot reaches it over the network:
#   * RCON (MC_RCON_PORT)        console commands, player list, chat from Discord into the game
#   * server list ping (MC_PORT) online/offline, version, players, MOTD (works without any password)
#   * SSH (MC_SSH, MC_SSH_KEY)   the live log (chat, joins, deaths), start/stop/restart, backups, updates.
#     The bot's key may only run the server's `mcctl` tool (a forced command set up on the Minecraft side):
#       mcctl status | start | stop | restart | log [lines] | backup [tag] | backups | keep <name>
#             restore <name> | new-world [seed] | fetch <name> | delete <name> | latest | storage | cleanup | players | update | properties | diag
# How the Minecraft server itself is installed is not part of this bot.

import json as _json
import struct

MC_LOG_RE = re.compile(r"^\[(?:\d{4}-\d\d-\d\d )?(\d\d:\d\d:\d\d)(?: (\w+))?\]:? (?:\[([^\]]*?)/(\w+)\]:? )?(.*)$")
MC_CHAT_RE = re.compile(r"^(?:\[Not Secure\] )?<([^<>]{1,40})> (.*)$")
MC_SYSTEM_RE = re.compile(r"^System chat: ")     # newer Paper puts this before joins, leaves, deaths and advancements
MC_JOIN_RE = re.compile(r"^(\w{2,16}) (joined|left) the game")
MC_ADV_RE = re.compile(r"^(\w{2,16}) has (made the advancement|completed the challenge|reached the goal) \[(.+)\]$")
MC_DONE_RE = re.compile(r"^Done \(([\d.,]+)s\)! For help")
MC_STARTING_RE = re.compile(r"^Starting minecraft server version (.+)$")
MC_STOPPING_RE = re.compile(r"^Stopping (?:the )?server")
MC_LIST_RE = re.compile(r"There are (\d+) of a max(?: of)? (\d+) players online:?\s*(.*)", re.S)
MC_COLOR_RE = re.compile(r"\u00a7.")
MC_NAME_RE = re.compile(r"^\w{2,16}$")
MC_FAILED_RE = re.compile(r"<--\[HERE\]|^(?:No (?:player|entity|targets?) (?:was|were|matched)|That player does not exist|"
                          r"Unknown |Incorrect |Expected |Invalid |Can't |Cannot |Could not |Unable to |Nothing changed|"
                          r"Player is (?:not|already) whitelisted|.* is not a valid|.* must not be |.* cannot support)", re.I)
MC_DEATH_WORDS = (
    "was slain", "was shot", "was killed", "drowned", " died", "blew up", "was blown up", "fell ", "fell off",
    "hit the ground", "burned", "went up in flames", "walked into", "tried to swim in lava", "was struck by lightning",
    "starved", "suffocated", "was squashed", "was squished", "was pricked", "was impaled", "was fireballed",
    "was pummeled", "was stung", "was poked", "froze to death", "was frozen", "withered away", "experienced kinetic",
    "discovered the floor was lava", "was obliterated", "was skewered", "was doomed", "was roasted",
    "didn't want to live", "left the confines", "was sniped", "was speared", "went off with a bang", "was crushed",
    "was burned", "was burnt", "was killed by", "was smashed", "was stomped",
)
MC_NOT_DEATH = ("lost connection", "logged in with entity", "issued server command", "moved too quickly",
                "moved wrongly", "was kicked", "joined the game", "left the game", "has made the advancement",
                "has completed the challenge", "has reached the goal")
MC_STATE_LOOK = {
    "ready": ("\U0001F7E2 Online", GREEN), "starting": ("\U0001F7E1 Starting…", YELLOW),
    "stopping": ("\U0001F7E0 Stopping…", ORANGE), "offline": ("⚫ Offline", SLATE),
    "crashed": ("\U0001F534 Crashed", RED), "unknown": ("❔ Can't reach it", SLATE),
}
MC_DIAGNOSE_SYSTEM = (
    "You help the owner of a Minecraft Java Edition server (Paper or vanilla) that runs in its own Proxmox "
    "container. A Discord bot talks to it through RCON and an SSH key that may only run the `mcctl` tool. "
    "You get a status report with the service state, resources and recent log errors. Explain in plain, "
    "friendly language what is wrong (or that nothing is), the most likely cause, and concrete steps to fix it. "
    "The owner is not a Linux expert: give exact commands for the Proxmox shell where useful "
    "(the container's shell is `pct enter <id>`; the server lives in /opt/minecraft; the tool is `mcctl`; "
    "the service is `minecraft`). Keep it short: at most about 250 words, Discord markdown, no tables."
)


def mc_clean(text):
    return MC_COLOR_RE.sub("", text or "")


class Rcon:
    """Minimal async Minecraft RCON client (one command at a time)."""

    def __init__(self, host, port, password):
        self.host, self.port, self.password = host, port, password
        self.reader = self.writer = None
        self.lock = asyncio.Lock()
        self._id = 0
        self.connected = False
        self.last_error = ""

    async def _packet(self, kind, body):
        self._id = (self._id % 2000000000) + 1
        data = struct.pack("<ii", self._id, kind) + body.encode("utf-8") + b"\x00\x00"
        self.writer.write(struct.pack("<i", len(data)) + data)
        await self.writer.drain()
        return self._id

    async def _read(self, timeout):
        head = await asyncio.wait_for(self.reader.readexactly(4), timeout)
        size = struct.unpack("<i", head)[0]
        if size < 10 or size > 1 << 20:
            raise ConnectionError("bad RCON packet")
        data = await asyncio.wait_for(self.reader.readexactly(size), timeout)
        rid, kind = struct.unpack("<ii", data[:8])
        return rid, kind, data[8:-2].decode("utf-8", "replace")

    def close(self):
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
        self.reader = self.writer = None
        self.connected = False

    async def _connect(self):
        self.close()
        if not self.password:
            raise ConnectionError("no RCON password set (MC_RCON_PASSWORD)")
        self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
        await self._packet(3, self.password)
        while True:
            rid, kind, _ = await self._read(5)
            if kind == 2:
                break
        if rid == -1:
            self.close()
            raise PermissionError("the RCON password was rejected")
        self.connected = True

    async def command(self, cmd, timeout=10):
        """-> the answer text. Raises ConnectionError / PermissionError / asyncio.TimeoutError."""
        async with self.lock:
            for attempt in (1, 2):
                fresh = not self.connected
                try:
                    if fresh:
                        await self._connect()
                    want = await self._packet(2, cmd)
                    parts = []
                    rid, _, body = await self._read(timeout)
                    while rid != want:
                        rid, _, body = await self._read(timeout)
                    parts.append(body)
                    while len(body.encode("utf-8")) >= 4000:     # long answers come in 4096-byte pieces
                        try:
                            _, _, body = await self._read(0.3)
                        except asyncio.TimeoutError:
                            break
                        parts.append(body)
                    self.last_error = ""
                    return mc_clean("".join(parts))
                except PermissionError as ex:
                    self.last_error = str(ex)
                    raise
                except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError, struct.error) as ex:
                    self.close()
                    self.last_error = str(ex) or type(ex).__name__
                    # retry only when an old connection turned out closed (server restarted); after a timeout the
                    # command may have run already, and must not run twice
                    if attempt == 2 or fresh or isinstance(ex, asyncio.TimeoutError):
                        raise ConnectionError(self.last_error)


def _varint(n):
    out = b""
    n &= 0xFFFFFFFF
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


async def _read_varint(reader, timeout):
    n = shift = 0
    for _ in range(5):
        b = (await asyncio.wait_for(reader.readexactly(1), timeout))[0]
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n
        shift += 7
    raise ConnectionError("bad varint")


async def mc_ping(host, port, timeout=4):
    """Server list ping: {"version", "online", "max", "sample": [names], "motd", "ms"} or None when unreachable."""
    start = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        h = host.encode("utf-8")
        hs = b"\x00" + _varint(767) + _varint(len(h)) + h + struct.pack(">H", port) + b"\x01"
        writer.write(_varint(len(hs)) + hs + b"\x01\x00")
        await writer.drain()
        await _read_varint(reader, timeout)
        await _read_varint(reader, timeout)                    # packet id
        size = await _read_varint(reader, timeout)
        data = _json.loads((await asyncio.wait_for(reader.readexactly(size), timeout)).decode("utf-8", "replace"))
    except Exception:
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
    desc = data.get("description", "")

    def flat(d):
        if isinstance(d, str):
            return d
        if isinstance(d, list):
            return "".join(flat(x) for x in d)
        if isinstance(d, dict):
            return flat(d.get("text", "")) + "".join(flat(x) for x in d.get("extra", []))
        return ""
    players = data.get("players") or {}
    return {"version": mc_clean((data.get("version") or {}).get("name", "")),
            "online": int(players.get("online") or 0), "max": int(players.get("max") or 0),
            "sample": [p.get("name", "") for p in players.get("sample") or [] if MC_NAME_RE.match(p.get("name", ""))],
            "motd": mc_clean(flat(desc)).strip(), "ms": int((time.monotonic() - start) * 1000)}


class McStats:
    """Per-player stats from the Minecraft log, kept in minecraft-stats.json."""

    def __init__(self):
        self.path = os.path.join(APP_DIR, "minecraft-stats.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = _json.load(f)
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("players", {})
        self.sessions = {}           # name (lower) -> join time
        self.dirty = False

    def p(self, name):
        key = name.lower()
        p = self.data["players"].setdefault(key, {"name": name, "first": time.time()})
        p["name"] = name
        return p

    def join(self, name, at=None):
        p = self.p(name)
        p["joins"] = p.get("joins", 0) + 1
        p["last"] = time.time()
        self.sessions.setdefault(name.lower(), at or time.time())
        self.dirty = True

    def leave(self, name):
        start = self.sessions.pop(name.lower(), None)
        p = self.p(name)
        p["last"] = time.time()
        if start:
            spent = max(0, time.time() - start)
            p["time"] = p.get("time", 0) + spent
            p["longest"] = max(p.get("longest", 0), spent)
        self.dirty = True

    def leave_all(self):
        for key in list(self.sessions):
            self.leave(self.data["players"].get(key, {}).get("name", key))

    def online_seen(self, names):
        """Players the server lists as online: start sessions for ones we missed (e.g. after a bot restart)."""
        now = {n.lower(): n for n in names}
        for key, n in now.items():
            if key not in self.sessions:
                self.sessions[key] = time.time()
                self.p(n)["last"] = time.time()
                self.dirty = True
        for key in list(self.sessions):
            if key not in now:
                self.leave(self.data["players"].get(key, {}).get("name", key))

    def event(self, kind, name, other=None):
        p = self.p(name)
        p["last"] = time.time()
        if kind == "death":
            p["deaths"] = p.get("deaths", 0) + 1
            if other:
                kb = p.setdefault("killed_by", {})
                kb[other] = kb.get(other, 0) + 1
        elif kind == "adv":
            p["adv"] = p.get("adv", 0) + 1
        elif kind == "chat":
            p["chats"] = p.get("chats", 0) + 1
        self.dirty = True

    def new_world(self):
        """Everyone starts at zero in a new world. The old numbers are kept in a file next to it."""
        self.save(force=True)
        try:
            shutil.copyfile(self.path, "%s.%s" % (self.path, time.strftime("%Y%m%d-%H%M%S")))
        except OSError:
            log.warning("Could not keep the old Minecraft stats, so they stay", exc_info=True)
            return
        self.data["players"], self.data["world"], self.sessions = {}, {}, {}
        self.save(force=True)

    def played(self, p):
        start = self.sessions.get(p["name"].lower())
        return p.get("time", 0) + (time.time() - start if start else 0)

    def top(self, key, n=10):
        ps = self.everyone()
        return [p for p in sorted(ps, key=lambda p: -(p.get(key) or 0)) if p.get(key)][:n]

    # ---- everything known about a player: the game's own statistics (`mcctl players`) + what the bot saw itself
    def set_world(self, rows):
        old = self.data.get("world", {})
        for r in rows:             # the server forgets names after a while; the bot doesn't
            r["name"] = r.get("name") or old.get(r["uuid"], {}).get("name", "")
        self.data["world"] = {r["uuid"]: r for r in rows if r["name"]}
        self.dirty = True

    def everyone(self):
        """[player], each: name, seen, last, time, deaths, adv, chats, joins, longest, first, and with the game's
        statistics (world=True) also mobs, pvp, dist, mined, diamonds, fish, ..."""
        out = {}
        for key, p in self.data["players"].items():
            q = dict(p)
            q["time"] = self.played(p)
            out[key] = q
        for w in self.data.get("world", {}).values():
            q = out.setdefault(w["name"].lower(), {"name": w["name"]})
            q["last"] = max(q.get("last", 0), w.get("saved", 0))
            q.update((k, v) for k, v in w.items() if v is not None and k != "name")
            q["world"] = True
            # the game saves its statistics every few minutes; the bot adds the time since then
            start = self.sessions.get(w["name"].lower())
            if start:
                q["time"] += max(0, time.time() - max(start, w.get("saved", 0)))
        return list(out.values())

    def save(self, force=False):
        if not (self.dirty or force):
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                _json.dump(self.data, f)
            os.replace(tmp, self.path)
            self.dirty = False
        except OSError:
            log.warning("Could not save Minecraft stats", exc_info=True)


class Minecraft:
    """Everything the bot does with the Minecraft server."""

    POLL_SECONDS = 30

    def __init__(self, bot):
        self.bot, self.cfg = bot, bot.cfg
        c = self.cfg
        self.rcon = Rcon(c.mc_host, c.mc_rcon_port, c.mc_rcon_password)
        self.state = "unknown"        # unknown | offline | starting | ready | stopping | crashed
        self.state_since = time.time()
        self.service = {}             # last `mcctl status`
        self.ping = None              # last server list ping
        self.version = ""
        self.online = []              # names
        self.max_players = 0
        self.ready_at = None
        self.console_lines = collections.deque(maxlen=3000)
        self.dropped = 0
        self.chat_events = collections.deque(maxlen=300)
        self.notes = collections.deque(maxlen=30)
        self.stats = McStats()
        self.props, self._props_at = {}, 0.0
        self.backups, self._backups_at = [], 0.0
        self.seed, self._seed_for = "", None     # the world's seed, and the start (ready_at) it was read after
        self.busy = ""                # "backup" / "restore" / "update" while one runs
        self.played_since_backup = False
        self.log_ok = None            # is the live log connected
        self.ssh_error = ""
        self._warned_start = False
        self._last_backup_error = ""
        self._lines_at = 0.0
        self._ping_fails = 0
        self._restarts = None
        self._world_at = 0.0
        self.old_tool = False         # the server's mcctl is from before `players` and `fetch`

    # ---- ssh to the Minecraft server (only `mcctl` commands are allowed there)
    def ssh_args(self, *args):
        c = self.cfg
        return ["ssh", "-i", c.mc_ssh_key, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "UserKnownHostsFile=%s" % os.path.join(APP_DIR, "minecraft_known_hosts"),
                "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=30", "-o", "LogLevel=ERROR",
                c.mc_ssh] + [str(a) for a in args]

    def switched_off(self):
        """Its container is off (Proxmox says so)."""
        return self.bot.power is not None and self.bot.power.is_off("mc")

    async def wake(self):
        """Make sure its container is on and answers. -> error text or None"""
        power = self.bot.power
        if power is None or not power.can("mc") or await power.refresh("mc") != "stopped":
            return None
        err = await power.switch_on("mc")
        if err:
            return err
        for _ in range(30):
            if (await self.ssh("status", timeout=15))[0] == 0:
                return None
            await asyncio.sleep(3)
        return "The container is on, but doesn't answer yet (%s)." % (self.ssh_error or "no answer")

    async def ssh(self, *args, timeout=60):
        """-> (exit code, output). -1 = couldn't run / timed out."""
        if self.switched_off():
            self.ssh_error = "its container is switched off"
            return -1, "The Minecraft container is switched off. Start it with `/%s server start`." % self.cfg.mc_command
        try:
            rc, lines = await stream_process(self.ssh_args(*args), timeout=timeout, keep=400)
        except (OSError, FileNotFoundError) as ex:
            self.ssh_error = "ssh can't run: %s" % ex
            return -1, self.ssh_error
        text = "\n".join(lines)
        if rc == 255:
            self.ssh_error = text.strip().splitlines()[-1] if text.strip() else "SSH connection failed"
        else:
            self.ssh_error = ""
        return rc, text

    @staticmethod
    def kv(text):
        out = {}
        for line in text.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    # ---- lifecycle
    def start(self, loop):
        for coro in (self.log_loop(), self.poll_loop(), self.flusher(), self.info_loop(), self.backup_loop(),
                     self.version_loop()):
            loop.create_task(coro)

    def note(self, title, text=None, color=BLURPLE, chat=False, footer=None):
        e = embed(title, text, color, footer=footer)
        self.notes.append(e)
        if chat:
            self.chat_events.append(("event", "**%s**%s" % (title, (" · " + text.split("\n")[0]) if text else "")))

    def set_state(self, new, why=""):
        old = self.state
        if new == old:
            return
        self.state, self.state_since = new, time.time()
        log.info("Minecraft server: %s -> %s %s", old, new, why)
        addr = self.join_address()
        if new == "starting" and old != "unknown":
            self._warned_start = False
            self.note("\U0001F7E1 Minecraft server is starting…", None, YELLOW)
        elif new == "ready":
            self.ready_at = self.ready_at or time.time()
            if old != "unknown":
                self.note("\U0001F7E2 Minecraft server is ready", "Players can join%s." % (
                    " at `%s`" % addr if addr else ""), GREEN, chat=True)
        elif new == "stopping":
            self.note("\U0001F7E0 Minecraft server is stopping…", None, ORANGE)
        elif new == "offline":
            self.ready_at = None
            self.stats.leave_all()
            self.online = []
            if old not in ("unknown", "stopping", "offline"):
                self.note("\U0001F534 Minecraft server stopped", "Start it with `/%s server start`." % self.cfg.mc_command,
                          RED, chat=True)
            elif old == "stopping":
                self.note("⚫ Minecraft server is offline", None, SLATE, chat=True)
        elif new == "crashed":
            self.ready_at = None
            self.stats.leave_all()
            self.online = []
            self.note("\U0001F4A5 Minecraft server crashed", "Systemd restarts it by itself. If it keeps crashing, "
                      "run `/%s diagnose`." % self.cfg.mc_command, RED, chat=True)
        asyncio.get_running_loop().create_task(self.bot._safe_presence())

    def join_address(self):
        a = self.cfg.mc_address
        if not a:
            return ""
        port = self.props.get("server-port", "25565")
        return a if port in ("", "25565") or ":" in a else "%s:%s" % (a, port)

    # ---- live log
    async def log_loop(self):
        await self.bot.wait_until_ready()
        delay = 5
        while not self.bot.is_closed():
            started = time.monotonic()
            if self.switched_off():
                self.log_ok, delay = False, 5
                await asyncio.sleep(5)
                continue
            try:
                proc = await asyncio.create_subprocess_exec(
                    *self.ssh_args("log", "0"), stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            except OSError as ex:
                self.ssh_error = "ssh can't run: %s" % ex
                await asyncio.sleep(60)
                continue
            self.log_ok = True
            try:
                while True:
                    raw = await proc.stdout.readline()
                    if not raw:
                        break
                    line = ANSI_RE.sub("", raw.decode("utf-8", "replace")).rstrip("\r\n")
                    if line:
                        try:
                            self.on_line(line)
                        except Exception:
                            log.exception("Minecraft log line failed: %r", line)
                err = (await proc.stderr.read()).decode("utf-8", "replace").strip()
                await proc.wait()
            finally:
                if proc.returncode is None:
                    proc.kill()
            self.log_ok = False
            if err:
                self.ssh_error = err.splitlines()[-1]
            if time.monotonic() - started > 120:
                delay = 5
            else:
                delay = min(delay * 2, 120)
            log.info("Minecraft log connection closed (%s); again in %ds", self.ssh_error or "no error", delay)
            await asyncio.sleep(delay)

    def on_line(self, line):
        self._lines_at = time.time()
        if len(self.console_lines) == self.console_lines.maxlen:
            self.dropped += 1
        self.console_lines.append(line)
        m = MC_LOG_RE.match(line)
        if not m:
            return
        clock, level1, thread, level2, msg = m.groups()
        msg = MC_SYSTEM_RE.sub("", msg)
        level = (level2 or level1 or "INFO").upper()
        if thread and not thread.startswith("Server thread") and not thread.startswith("Async Chat"):
            if not MC_CHAT_RE.match(msg):
                return
        if level != "INFO":
            return
        if MC_STARTING_RE.match(msg):
            self.version = MC_STARTING_RE.match(msg).group(1)
            self.set_state("starting", "log")
            return
        if MC_DONE_RE.match(msg):
            self.ready_at = time.time()
            self.set_state("ready", "log")
            return
        if MC_STOPPING_RE.match(msg):
            self.set_state("stopping", "log")
            return
        cm = MC_CHAT_RE.match(msg)
        if cm:
            name, text = cm.group(1), cm.group(2)
            if name.startswith("[") or name == "Server":
                return
            self.stats.event("chat", name)
            self.chat_events.append(("chat", "**%s**: %s" % (esc(name), esc(text))))
            return
        jm = MC_JOIN_RE.match(msg)
        if jm:
            name, what = jm.groups()
            if what == "joined":
                if name not in self.online:
                    self.online.append(name)
                self.stats.join(name)
                self.played_since_backup = True
                self.chat_events.append(("join", "\U0001F7E2 **%s** joined the game" % esc(name)))
            else:
                if name in self.online:
                    self.online.remove(name)
                self.stats.leave(name)
                self.chat_events.append(("leave", "\U0001F534 **%s** left the game" % esc(name)))
            return
        am = MC_ADV_RE.match(msg)
        if am:
            name, what, adv = am.groups()
            self.stats.event("adv", name)
            icon = "\U0001F3C6" if what != "made the advancement" else "⭐"
            self.chat_events.append(("event", "%s **%s** %s **[%s]**" % (icon, esc(name), "has " + what, esc(adv))))
            return
        first = msg.split(" ", 1)[0]
        if first in self.online and not any(w in msg for w in MC_NOT_DEATH) and any(w in msg for w in MC_DEATH_WORDS):
            km = re.search(r" by (?:\[|)?([\w ]{2,32}?)(?:\]| using | with |$)", msg)
            self.stats.event("death", first, km.group(1).strip() if km else None)
            self.chat_events.append(("death", "\U0001F480 " + esc(msg)))

    # ---- polling: service state, players, properties
    async def poll_loop(self):
        await self.bot.wait_until_ready()
        n = 0
        while not self.bot.is_closed():
            try:
                await self.poll(full=(n % 2 == 0))
            except Exception:
                log.warning("Minecraft poll failed", exc_info=True)
            n += 1
            if self.stats.dirty and n % 2 == 0:
                self.stats.save()
            await asyncio.sleep(self.POLL_SECONDS)

    async def poll(self, full=True):
        if self.switched_off():
            self.service, self.ping = {}, None
            self.set_state("offline", "container is off")
            return
        if full or not self.service:
            rc, out = await self.ssh("status", timeout=25)
            self.service = self.kv(out) if rc == 0 else {}
            if time.time() - self._props_at > 600:
                await self.load_props()
            if time.time() - self._world_at > 300:
                await self.load_world_stats()
        self.ping = await mc_ping(self.cfg.mc_host, self.mc_port())
        players = None
        if self.ping:
            try:
                answer = await self.rcon.command("list", timeout=5)
                m = MC_LIST_RE.search(answer)
                if m:
                    players = [n.strip() for n in m.group(3).split(",") if MC_NAME_RE.match(n.strip())]
                    self.max_players = int(m.group(2))
            except (ConnectionError, PermissionError, asyncio.TimeoutError):
                pass
            if players is None and self.ping["online"] == len(self.ping["sample"]):
                players = list(self.ping["sample"])
            self.max_players = self.ping["max"] or self.max_players
            if self.ping["version"] and not self.version:
                self.version = self.ping["version"]
        if players is not None:
            self.online = players
            self.stats.online_seen(players)
            if players:
                self.played_since_backup = True
        svc = self.service.get("state", "")
        restarts = self.service.get("restarts")
        if restarts and restarts.isdigit():
            if self._restarts is not None and int(restarts) > self._restarts:
                self.set_state("crashed", "systemd restarted it")
            self._restarts = int(restarts)
        since = time.time() - self.state_since
        self._ping_fails = 0 if self.ping else self._ping_fails + 1
        if self.ping:
            if self.state == "stopping" and since < 180:
                pass                      # still answering while it shuts down
            elif self.state in ("starting", "crashed") and self.log_ok and since < 900:
                pass                      # the log says when it's really ready ("Done (…)!")
            else:
                self.set_state("ready", "ping")
        elif svc == "failed":
            self.set_state("crashed", "service")
        elif svc in ("inactive", "deactivating"):
            if not (svc == "deactivating" and self.state == "stopping"):
                self.set_state("offline", "service")
        elif svc in ("active", "activating", "reloading"):
            if self.state in ("offline", "crashed", "unknown") or (self.state == "ready" and self._ping_fails >= 3):
                self.set_state("starting", "service")
            warn = self.cfg.mc_startup_warn_minutes
            if self.state == "starting" and warn and since > warn * 60 and not self._warned_start:
                self._warned_start = True
                self.note("\U0001F534 Minecraft server is taking long to start",
                          "Still not ready after %d minutes. Check the console channel, or run `/%s diagnose`." % (
                              warn, self.cfg.mc_command), RED)
        elif not self.service and self._ping_fails >= 3 and self.state != "unknown":
            self.set_state("unknown", "unreachable")
        await self.load_seed()

    async def load_seed(self):
        """Ask the game for the world's seed, once per start."""
        if self.state != "ready" or (self.seed and self._seed_for == self.ready_at):
            return
        try:
            m = re.search(r"-?\d+", await self.command("seed", timeout=5))
        except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
            return
        if m:
            self.seed, self._seed_for = m.group(0), self.ready_at

    def mc_port(self):
        try:
            return int(self.props.get("server-port") or self.cfg.mc_port)
        except ValueError:
            return self.cfg.mc_port

    async def load_props(self):
        rc, out = await self.ssh("properties", timeout=20)
        if rc == 0:
            self.props = self.kv(out)
            self._props_at = time.time()
        return self.props

    async def load_world_stats(self):
        """The game's own statistics of every player."""
        self._world_at = time.time()
        rc, out = await self.ssh("players", timeout=60)
        if rc != 0:
            self.old_tool = "not allowed" in out
            return
        self.old_tool = False
        rows = []
        for line in out.splitlines():
            try:
                r = _json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("uuid"):
                rows.append(r)
        self.stats.set_world(rows)

    @staticmethod
    def storage_lines(text):
        """The answer of `mcctl storage` or `cleanup` as a storage report."""
        r = {"total": 0, "free": 0, "parts": [], "junk": []}
        for line in text.splitlines():
            key, _, value = line.partition("=")
            v = value.split("\t")
            if key in ("total", "free") and value.isdigit():
                r[key] = int(value)
            elif key == "part" and len(v) == 2 and v[1].isdigit():
                r["parts"].append([v[0], int(v[1])])
            elif key == "junk" and len(v) == 3 and v[1].isdigit() and v[2].isdigit():
                r["junk"].append([v[0], int(v[1]), int(v[2])])
        return r

    async def storage(self, clean=False):
        """-> a storage report, or with clean=True: [bytes, files] that were removed"""
        rc, out = await self.ssh("cleanup" if clean else "storage", timeout=300)
        if rc != 0:
            raise RuntimeError("The Minecraft server's tool is too old for this. It updates by itself every 3 hours."
                               if "not allowed" in out else out.strip()[-300:] or self.ssh_error or "exit %s" % rc)
        r = self.storage_lines(out)
        return [sum(j[1] for j in r["junk"]), sum(j[2] for j in r["junk"])] if clean else r

    async def load_backups(self, max_age=30):
        if time.time() - self._backups_at < max_age:
            return self.backups
        rc, out = await self.ssh("backups", timeout=30)
        if rc != 0:
            return self.backups
        items = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[1].isdigit():
                items.append({"name": parts[0], "size": int(parts[1]), "time": float(parts[2] or 0),
                              "kept": len(parts) > 3 and parts[3].strip() == "1"})
        self.backups, self._backups_at = sorted(items, key=lambda b: -b["time"]), time.time()
        return self.backups

    async def command(self, cmd, timeout=10):
        return await self.rcon.command(cmd.lstrip("/"), timeout=timeout)

    def reachable(self):
        return self.state == "ready"

    # ---- posting to Discord
    def channels(self, attr, name):
        return self.bot.channels(attr, name)

    async def flusher(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            for part in (self.flush_console, self.flush_chat):
                try:
                    await part()
                except Exception:
                    log.exception("Failed to post Minecraft messages to Discord")
            await asyncio.sleep(1.5)

    @staticmethod
    def pretty(line, colors=True):
        m = MC_LOG_RE.match(line)
        if not m:
            return "  " + console_safe(line), 0
        clock, level1, thread, level2, msg = m.groups()
        msg = MC_SYSTEM_RE.sub("", msg)
        level = (level2 or level1 or "INFO").upper()
        sev = 2 if level in ("ERROR", "FATAL", "SEVERE") else 1 if level in ("WARN", "WARNING") else 0
        c, tag = WHITE_, None
        if MC_CHAT_RE.match(msg):
            tag, c = "chat", GREEN_
        elif MC_JOIN_RE.match(msg) or MC_ADV_RE.match(msg) or MC_DONE_RE.match(msg):
            tag, c = "game", CYAN_
        elif "issued server command" in msg or msg.startswith("[Rcon]") or "Rcon" in (thread or ""):
            tag, c = "cmd", PINK_
        msg = console_safe(msg)
        if sev == 2:
            c = RED_
        elif sev == 1:
            c = YELLOW_
        label = tag or {"WARNING": "WARN", "SEVERE": "ERR", "ERROR": "ERR"}.get(level, level)
        if not colors:
            return "%s %-4s %s" % (clock, label, msg), sev
        lvl = RED_ if sev == 2 else YELLOW_ if sev == 1 else BLUE_
        return "%s %s %s" % (ansi(GRAY_, clock), ansi(lvl, "%-4s" % label[:4]),
                             ansi(c, msg) if c != WHITE_ else msg), sev

    async def flush_console(self):
        embeds = []
        while self.notes:
            embeds.append(self.notes.popleft())
        if self.console_lines:
            raw = list(self.console_lines)
            self.console_lines.clear()
            chunks, cur, size, sev = [], [], 0, 0
            for text, s in (self.pretty(l, self.cfg.console_colors) for l in raw):
                if cur and size + len(text) + 1 > EMBED_TEXT_LIMIT - 20:
                    chunks.append(("\n".join(cur), sev))
                    cur, size, sev = [], 0, 0
                cur.append(text)
                size += len(text) + 1
                sev = max(sev, s)
            if cur:
                chunks.append(("\n".join(cur), sev))
            skipped = sum(c.count("\n") + 1 for c, _ in chunks[:-3]) + self.dropped
            chunks, self.dropped = chunks[-3:], 0
            if skipped:
                embeds.append(embed(None, "*… %d console lines skipped (too much output)*" % skipped, YELLOW))
            lang = "ansi" if self.cfg.console_colors else ""
            for text, s in chunks:
                embeds.append(discord.Embed(description="```%s\n%s\n```" % (lang, text),
                                            color=RED if s == 2 else ORANGE if s == 1 else DARK))
        if not embeds:
            return
        for ch in self.channels("mc_console_channel", "Minecraft console"):
            try:
                await send_embeds(ch, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the Minecraft console channel %s", ch.id, exc_info=True)

    async def flush_chat(self):
        if not self.chat_events:
            return
        events = list(self.chat_events)
        self.chat_events.clear()
        chats = self.channels("mc_chat_channel", "Minecraft chat")
        if not chats:
            return
        embeds, kind, lines = [], None, []
        for k, text in events[-60:]:
            if lines and (k != kind or sum(len(l) + 1 for l in lines) + len(text) > EMBED_TEXT_LIMIT):
                embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
                lines = []
            kind = k
            lines.append(text)
        if lines:
            embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
        for ch in chats:
            try:
                await send_embeds(ch, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the Minecraft chat channel %s", ch.id, exc_info=True)

    # ---- Discord -> game
    async def handle_console_input(self, message):
        if not self.bot.is_admin(message.author):
            await message.add_reaction("⛔")
            return
        commands = [l.strip().lstrip("/") for l in message.content.splitlines() if l.strip()]
        out = []
        try:
            for cmd in commands[:10]:
                log.info("Minecraft console command from %s: %s", message.author, cmd)
                answer = await self.command(cmd)
                if answer.strip():
                    out.append("> %s\n%s" % (cmd, answer.strip()))
            await message.add_reaction("✅")
        except PermissionError:
            await message.reply(embed=err_embed("The RCON password was rejected: check `MC_RCON_PASSWORD`.", "RCON"))
            return
        except (ConnectionError, OSError, asyncio.TimeoutError):
            await message.add_reaction("❌")
            await message.reply(embed=err_embed("The Minecraft server console is not reachable right now.",
                                                "Server offline"))
            return
        if out:
            await message.reply(embed=embed(None, None, DARK, output="\n".join(out).splitlines()[-60:]))

    async def handle_chat_input(self, message):
        text = " ".join(message.clean_content.split())
        if message.attachments:
            text = (text + " (attachment)").strip()
        if not text:
            return
        if not self.reachable():
            await message.add_reaction("❌")
            return
        if not self.bot.chat_allowed(message.author.id):
            try:
                await message.add_reaction("\u23F3")
            except discord.HTTPException:
                pass
            return
        name = " ".join(message.author.display_name.split())[:32] or "someone"
        raw = ["", {"text": "[Discord] ", "color": self.cfg.mc_chat_color},
               {"text": name, "color": "white"}, {"text": ": " + mc_clean(text)[:300], "color": "gray"}]
        try:
            await self.command("tellraw @a " + _json.dumps(raw, ensure_ascii=False))
        except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
            await message.add_reaction("❌")

    # ---- info display
    async def info_loop(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(25)
        while not self.bot.is_closed():
            try:
                await self.refresh_info()
            except Exception:
                log.warning("Minecraft info display update failed", exc_info=True)
            await asyncio.sleep(60)

    def build_info_embed(self):
        p = self.props
        label, colour = MC_STATE_LOOK.get(self.state, MC_STATE_LOOK["unknown"])
        motd = (self.ping or {}).get("motd") or mc_clean(p.get("motd", ""))
        e = discord.Embed(title="⛏ " + (self.cfg.mc_name or "Minecraft server"), description=esc(motd)[:500] or None,
                          color=colour)
        e.add_field(name="Status", value=label)
        addr = self.join_address()
        e.add_field(name="\U0001F310 Address", value="`%s`" % addr if addr else "*not set*")
        e.add_field(name="\U0001F3F7 Version", value=esc(self.version or (self.ping or {}).get("version") or "?") +
                    " · Java Edition")
        if self.seed:
            e.add_field(name="\U0001F331 Seed", value="`%s`" % self.seed)
        names = self.online
        e.add_field(name="\U0001F465 Players", value="%d / %s%s" % (
            len(names), self.max_players or p.get("max-players", "?"),
            ("\n" + esc(", ".join(names))[:300]) if names else ""))
        mode = p.get("gamemode")
        diff = p.get("difficulty")
        if mode or diff:
            e.add_field(name="\U0001F3AE Game", value=" · ".join(x.capitalize() for x in (mode, diff) if x))
        if p.get("white-list") or p.get("enforce-whitelist"):
            on = p.get("white-list", "false") == "true"
            e.add_field(name="\U0001F4CB Whitelist", value="on: ask an admin to add you" if on else "off: anyone can join")
        if self.state == "ready" and self.ready_at:
            e.add_field(name="⏱ Up for", value=ago(time.time() - self.ready_at))
        if self.backups:
            e.add_field(name="\U0001F4BE Last backup", value="%s ago" % ago(time.time() - self.backups[0]["time"]))
        ps = [x for x in self.stats.everyone() if x.get("world")]
        if ps:
            e.add_field(name="\U0001F30D This world so far", inline=False, value=(
                "\U0001F465 **%d** players · ⏱ **%s** played · ⛏ **%s** blocks mined\n"
                "⚔ **%s** mobs killed · \U0001F480 **%s** deaths · \U0001F48E **%s** diamond ore") % (
                (len(ps), ago(sum(x["time"] for x in ps))) + tuple(
                    format(sum(x.get(k, 0) for x in ps), ",") for k in ("mined", "mobs", "deaths", "diamonds"))))
        top = self.stats.top("time", 3)
        if top:
            medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
            e.add_field(name="\U0001F3C6 Most time played", inline=False, value="\n".join(
                "%s **%s** · %s" % (medals[i], esc(t["name"]), ago(t["time"])) for i, t in enumerate(top)))
        e.set_footer(text="Updates every minute · /%s status · bot v%s" % (self.cfg.mc_command, BOT_VERSION))
        e.timestamp = discord.utils.utcnow()
        return e

    async def refresh_info(self):
        e = None
        for st in self.bot.all_settings():
            if not st.mc_info_channel:
                continue
            ch = self.bot.get_channel(st.mc_info_channel)
            if ch is None:
                continue
            if e is None:
                await self.load_backups(max_age=600)
                e = self.build_info_embed()
            try:
                if st.mc_info_message:
                    try:
                        await ch.get_partial_message(st.mc_info_message).edit(embed=e)
                        continue
                    except discord.NotFound:
                        pass
                msg = await ch.send(embed=e)
                st.mc_info_message = msg.id
                st.save("MC_INFO_MESSAGE_ID", msg.id)
            except discord.HTTPException:
                log.warning("Could not update the Minecraft info display", exc_info=True)

    # ---- backups
    async def version_loop(self):
        """Say it in the chat channel when the server can be updated to a newer Minecraft version."""
        await self.bot.wait_until_ready()
        await asyncio.sleep(180)
        while not self.bot.is_closed():
            try:
                await self.check_version()
            except Exception:
                log.warning("Looking for a new Minecraft version failed", exc_info=True)
            await asyncio.sleep(3 * 3600)

    async def check_version(self):
        if not self.cfg.mc_update_alert or self.busy or self.switched_off():
            return
        rc, out = await self.ssh("latest", timeout=120)
        v = self.kv(out) if rc == 0 else {}
        new = v.get("latest", "")
        if v.get("newer") != "yes" or not new or self.stats.data.get("told_version") == new:
            return
        paper = v.get("type") == "paper"
        how = "An admin can update with `/%s update`. The world is backed up first." % self.cfg.mc_command
        if v.get("wanted") not in ("latest", new):
            how = "The server is set to stay on %s (`VERSION=` in its settings)." % esc(v.get("wanted", "?"))
        e = embed("\U0001F195 %s %s is out!" % ("Paper for Minecraft" if paper else "Minecraft", esc(new)), (
            "The server runs **%s** and can now go to **%s**.\n%s\n\n"
            "After the update, everyone needs Minecraft **%s** to join.") % (
            esc(v.get("now", "?")), esc(new), how, esc(new)), GREEN)
        told = False
        for ch in self.channels("mc_chat_channel", "Minecraft chat"):
            try:
                await ch.send(embed=e)
                told = True
            except discord.HTTPException:
                log.warning("Could not post the new version in channel %s", ch.id, exc_info=True)
        if told:                        # no channel yet: try again later
            self.stats.data["told_version"] = new
            self.stats.save(force=True)

    async def backup_loop(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(120)
        while not self.bot.is_closed():
            hours = self.cfg.mc_backup_hours
            if hours > 0:
                try:
                    await self.maybe_backup(hours)
                except Exception:
                    log.warning("Automatic Minecraft backup failed", exc_info=True)
            await asyncio.sleep(600)

    async def maybe_backup(self, hours):
        if self.switched_off():
            return
        items = await self.load_backups(max_age=0)
        if self.ssh_error and not items:
            return
        last = items[0]["time"] if items else 0
        if time.time() - last < hours * 3600 or self.busy:
            return
        if items and self.cfg.mc_backup_only_when_played and not self.played_since_backup:
            return
        ok, text = await self.run_backup("auto", "automatic backup")
        if not ok and text != self._last_backup_error:
            self._last_backup_error = text
            self.note("⛔ Minecraft backup failed", "```\n%s\n```" % text[-800:], RED)

    async def run_backup(self, tag="", by_text=""):
        """-> (ok, text)"""
        if self.busy:
            return False, "Busy: a %s is running." % self.busy
        self.busy = "backup"
        try:
            rc, out = await self.ssh("backup", tag or "manual", timeout=3600)
        finally:
            self.busy = ""
        if rc != 0:
            return False, out.strip() or self.ssh_error or "exit %s" % rc
        self.played_since_backup = bool(self.online)
        info = self.kv(out)
        await self.load_backups(max_age=0)
        name, size = info.get("name", "?"), int(info.get("size", "0") or 0)
        asyncio.get_running_loop().create_task(self.publish_backup(name, size, by_text))
        return True, "`%s` · %s" % (name, human_size(size))

    async def backup_parts(self, name, size, part):
        """Yield (index, bytes): the backup file, straight from the Minecraft server."""
        proc = await asyncio.create_subprocess_exec(
            *self.ssh_args("fetch", name), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            i = 0
            while size > 0:
                try:
                    data = await asyncio.wait_for(proc.stdout.readexactly(min(part, size)), 300)
                except asyncio.IncompleteReadError:
                    raise RuntimeError("the backup file ended early")
                size -= len(data)
                i += 1
                yield i, data
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()

    async def publish_backup(self, name, size, by_text=""):
        """Report a backup in the backup channels, with the file itself when it fits."""
        c = self.cfg
        for ch in self.channels("mc_backup_channel", "Minecraft backups"):
            limit = getattr(getattr(ch, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024
            part = max(limit - 512 * 1024, 1024 * 1024)
            parts = -(-size // part)
            upload = bool(size) and c.backup_upload and not self.old_tool and parts <= c.backup_upload_max_parts
            text = "`%s`\nSize **%s** · %d backup(s) kept on the server" % (name, human_size(size), len(self.backups))
            if upload and parts > 1:
                text += "\n\U0001F4E6 Uploaded in %d parts. To use it: download all parts and join them (`cat %s.part* > %s`)." % (
                    parts, name, name)
            elif c.backup_upload and not self.old_tool and not upload:
                text += ("\n\U0001F4E6 Too big to upload here (%d files of %s; the limit is %d). It's kept on the server."
                         % (parts, human_size(part), c.backup_upload_max_parts))
            try:
                await ch.send(embed=embed("\U0001F4BE Minecraft world backup", text, GREEN, footer=by_text or None))
                if upload:
                    async for i, data in self.backup_parts(name, size, part):
                        await ch.send(file=discord.File(io.BytesIO(data), filename=name if parts == 1 else
                                                        "%s.part%d" % (name, i)))
            except (discord.HTTPException, OSError, RuntimeError, asyncio.TimeoutError) as ex:
                log.warning("Minecraft backup upload failed: %s", ex)
                try:
                    await ch.send(embed=err_embed("Uploading the backup failed (%s). It's still kept on the server." % (
                        ex or "too slow"), "Upload failed"))
                except discord.HTTPException:
                    pass

    # ---- diagnose
    async def diagnose(self, question=""):
        rc, out = await self.ssh("diag", timeout=60)
        lines = ["Bot's view:",
                 "  state=%s since %s ago" % (self.state, ago(time.time() - self.state_since)),
                 "  ping=%s" % ("ok, %d ms, %s" % (self.ping["ms"], self.ping["version"]) if self.ping else "no answer"),
                 "  rcon=%s" % ("ok" if self.rcon.connected else (self.rcon.last_error or "not connected")),
                 "  live log=%s" % ("connected" if self.log_ok else "not connected"),
                 "  ssh=%s" % (self.ssh_error or "ok"), ""]
        report = "\n".join(lines) + ("Server report (mcctl diag):\n" + out if rc == 0 else
                                     "Couldn't get the server report over SSH (exit %s): %s" % (rc, out[-500:]))
        report = redact(report, (self.cfg.mc_rcon_password,))
        if not self.cfg.anthropic_key:
            return embed("\U0001FA7A Minecraft server check", "Add `ANTHROPIC_API_KEY` to the settings to also get "
                         "Claude's explanation.", BLURPLE, output=report.splitlines()[-30:])
        title, text = await ask_claude(self.cfg, report, question, system=MC_DIAGNOSE_SYSTEM)
        return embed(title, text[:EMBED_TEXT_LIMIT], TEAL,
                     footer="Claude can make mistakes · sent without IPs or passwords")

    # ---- status line facts
    def status_facts(self):
        """[(kind, text)], without the game's name: the status line puts that in front"""
        out = []

        def number(v):
            return format(int(v), ",")
        if self.state == "ready":
            if self.online:
                out.append(("online", "%d online now" % len(self.online)))
            if self.join_address():
                out.append(("join", "join at %s" % self.join_address()))
        everyone = self.stats.everyone()
        for key, least, text in (("mined", 1000, "%s blocks mined"), ("mobs", 100, "%s mobs killed"),
                                 ("deaths", 1, "%s deaths"), ("diamonds", 5, "%s diamond ore found")):
            n = sum(p.get(key) or 0 for p in everyone)
            if n >= least:
                out.append((key, text % number(n)))
        for key, least, text, show in (
                ("time", 3600, "most time: %s (%s)", ago), ("mobs", 50, "most mobs killed: %s (%s)", number),
                ("mined", 500, "most blocks mined: %s (%s)", number), ("diamonds", 5, "most diamonds: %s (%s)", number),
                ("dist", 10000, "travelled most: %s (%s)", lambda v: "%.0f km" % (v / 1000)),
                ("deaths", 3, "most deaths: %s (%s)", number), ("fish", 10, "most fish: %s (%s)", number)):
            top = self.stats.top(key, 1)
            if top and top[0][key] >= least:
                out.append(("top " + key, text % (top[0]["name"], show(top[0][key]))))
        return out


# --------------------------------------------------------------------------- /mc commands


def register_mc(bot, k):
    if bot.mc is None:
        return None
    mc, M = bot.mc, bot.cfg.mc_command
    require, require_admin, by, set_channel, missing_perms = k.require, k.require_admin, k.by, k.set_channel, k.missing_perms
    group = app_commands.Group(name=M, description="Manage the Minecraft server")
    setup = app_commands.Group(name="setup", description="Minecraft channels", parent=group)
    backup = app_commands.Group(name="backup", description="Minecraft world backups", parent=group)
    world = app_commands.Group(name="world", description="Minecraft world settings", parent=group)
    whitelist = app_commands.Group(name="whitelist", description="Who may join the Minecraft server", parent=group)
    bot.tree.add_command(group)

    async def need_server(inter):
        if mc.reachable():
            return True
        why = {"starting": "still starting: try again in a minute", "stopping": "stopping",
               "crashed": "restarting after a crash", "offline": "offline"}.get(
            mc.state, "not reachable from the bot (%s)" % (mc.rcon.last_error or mc.ssh_error or "no answer"))
        await inter.followup.send(embed=err_embed(
            "The Minecraft server is %s.\nStart it with `/%s server start`, or check `/%s diagnose`." % (why, M, M),
            "Server not ready"))
        return False

    async def run(inter, cmd, title, ok_title=None):
        """Run an RCON command for a slash command (response already deferred) and show the answer."""
        if not await need_server(inter):
            return None
        try:
            answer = await mc.command(cmd)
        except PermissionError:
            await inter.followup.send(embed=err_embed("The RCON password was rejected: check `MC_RCON_PASSWORD`.", "RCON"))
            return None
        except (ConnectionError, OSError, asyncio.TimeoutError):
            await inter.followup.send(embed=err_embed("The Minecraft console didn't answer.", "No answer"))
            return None
        if ok_title and MC_FAILED_RE.search(answer):
            await inter.followup.send(embed=err_embed("Minecraft says: %s" % esc(answer.strip())[:1500], "That didn't work"))
        elif ok_title:
            await inter.followup.send(embed=ok_embed(ok_title, esc(answer.strip())[:1500] or None, footer=by(inter)))
        else:
            await inter.followup.send(embed=embed(title, None, DARK, output=answer.strip().splitlines()[-60:] or
                                                  ["(no output)"], footer=by(inter)))
        return answer

    async def online_autocomplete(inter, current):
        cur = current.lower()
        return [app_commands.Choice(name=n, value=n) for n in mc.online if cur in n.lower()][:25]

    async def known_autocomplete(inter, current):
        cur = current.lower()
        names = [n for n in mc.online if cur in n.lower()]
        names += [p["name"] for p in sorted(mc.stats.everyone(), key=lambda p: -p.get("last", 0)) if cur in p["name"].lower() and p["name"] not in names]
        return [app_commands.Choice(name=n, value=n) for n in names[:25]]

    async def banned_autocomplete(inter, current):
        try:
            answer = await asyncio.wait_for(mc.command("banlist players"), 2.5)
        except Exception:
            return []
        names = re.findall(r"(\w{2,16}) was banned by", answer)
        return [app_commands.Choice(name=n, value=n) for n in names if current.lower() in n.lower()][:25]

    def bad_name(name):
        return not MC_NAME_RE.match(name or "")

    async def name_error(inter, name):
        await inter.followup.send(embed=err_embed("`%s` isn't a Minecraft player name (3-16 letters, digits or _)." %
                                                  esc(name[:40])))

    # ---------------- info
    @group.command(name="status", description="Is the Minecraft server up, version and players online")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def status(inter: discord.Interaction):
        await inter.response.defer()
        if not mc.ping:
            mc.ping = await mc_ping(bot.cfg.mc_host, mc.mc_port())
        label, colour = MC_STATE_LOOK.get(mc.state, MC_STATE_LOOK["unknown"])
        e = discord.Embed(title="⛏ " + (bot.cfg.mc_name or "Minecraft server"), color=colour)
        e.add_field(name="Status", value=label)
        if mc.ping:
            e.add_field(name="Version", value=esc(mc.version or mc.ping["version"]))
            e.add_field(name="Ping", value="%d ms" % mc.ping["ms"])
        if mc.state == "ready" and mc.ready_at:
            e.add_field(name="Up for", value=ago(time.time() - mc.ready_at))
        e.add_field(name="Players (%d/%s)" % (len(mc.online), mc.max_players or "?"), inline=False,
                    value=esc(", ".join(mc.online))[:1000] or "nobody online")
        addr = mc.join_address()
        if addr:
            e.set_footer(text="Join: %s" % addr)
        await inter.followup.send(embed=e)

    @group.command(name="players", description="Who is on the Minecraft server")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def players(inter: discord.Interaction):
        body = "\n".join("• " + esc(n) for n in mc.online) or "Nobody is online right now."
        await inter.response.send_message(embed=info_embed("\U0001F465 %d player(s) on Minecraft" % len(mc.online), body))

    @group.command(name="info", description="How to join the Minecraft server, its seed and stats (only you see it)")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def info(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        await mc.load_backups(max_age=300)
        await mc.load_seed()
        await inter.followup.send(embed=mc.build_info_embed(), ephemeral=True)

    def nice(ident):
        """deepslate_diamond_ore -> Deepslate diamond ore"""
        return esc(str(ident).replace("_", " ").capitalize())

    def number(v):
        return format(int(v or 0), ",")

    def km(v):
        return "%.1f km" % (v / 1000) if v >= 1000 else "%d m" % v

    def kd(p):
        return p.get("mobs", 0) / max(p.get("deaths", 0), 1)

    TOP = {   # key: (label, emoji, value of a player, shown as)
        "time": ("Time played", "⏱", lambda p: p.get("time", 0), ago),
        "mobs": ("Mobs killed", "⚔", lambda p: p.get("mobs", 0), number),
        "deaths": ("Deaths", "\U0001F480", lambda p: p.get("deaths", 0), number),
        "kd": ("Mobs per death", "⚖", kd, lambda v: "%.1f" % v),
        "mined": ("Blocks mined", "⛏", lambda p: p.get("mined", 0), number),
        "diamonds": ("Diamond ore mined", "\U0001F48E", lambda p: p.get("diamonds", 0), number),
        "dist": ("Distance travelled", "\U0001F9ED", lambda p: p.get("dist", 0), km),
        "adv": ("Advancements", "⭐", lambda p: p.get("adv", 0), number),
        "pvp": ("Player kills", "\U0001F5E1", lambda p: p.get("pvp", 0), number),
        "fish": ("Fish caught", "\U0001F3A3", lambda p: p.get("fish", 0), number),
        "chats": ("Chat messages", "\U0001F4AC", lambda p: p.get("chats", 0), number),
        "joins": ("Sessions", "\U0001F6AA", lambda p: p.get("joins", 0), number),
    }
    MEDALS = ["\U0001F947", "\U0001F948", "\U0001F949"]
    TITLES = [(100, "\U0001F451 Legend of the world"), (50, "\U0001F9D9 Master builder"), (20, "⚔ Seasoned adventurer"),
              (5, "\U0001FA93 Settler"), (1, "\U0001F331 Explorer"), (0, "\U0001F423 New spawn")]

    def badges(p):
        h, out = p.get("time", 0) / 3600, []
        for key, steps in (
                ("mobs", ((1000, "⚔ 1,000 mobs"), (100, "\U0001F5E1 100 mobs"))),
                ("mined", ((50000, "⛏ Human quarry (50,000 blocks)"), (5000, "⛏ Miner (5,000 blocks)"))),
                ("diamonds", ((100, "\U0001F48E Diamond hoarder (100 ore)"), (1, "\U0001F48E Found diamonds"))),
                ("debris", ((1, "\U0001F525 Found ancient debris"),)),
                ("dist", ((100000, "\U0001F9ED 100 km travelled"), (42195, "\U0001F3C5 Ran a marathon (42 km)"))),
                ("fish", ((50, "\U0001F3A3 Fisher (50 fish)"),)),
                ("trades", ((50, "\U0001F4B0 Trader (50 trades)"),)),
                ("bred", ((50, "\U0001F404 Farmer (50 animals bred)"),)),
                ("enchants", ((10, "✨ Enchanter"),)),
                ("adv", ((50, "\U0001F3C6 50 advancements"),)),
                ("chats", ((500, "\U0001F4AC Chatterbox"),)),
                ("deaths", ((50, "⚰ Professional corpse (50 deaths)"),)),
                ("longest", ((6 * 3600, "\U0001FAAB No sleep (6h session)"),))):
            text = next((t for need, t in steps if p.get(key, 0) >= need), None)
            if text:
                out.append(text)
        if h >= 5 and not p.get("deaths"):
            out.append("\U0001F6E1 Never died")
        if h >= 100:
            out.append("⌛ 100 hours in")
        elif h >= 24:
            out.append("⌛ A full day of play")
        return out

    def fun_facts(p):
        h, out = p.get("time", 0) / 3600, []
        if p.get("top_mined"):
            out.append("Favourite block to mine: **%s** (%s)." % (nice(p["top_mined"][0]), number(p["top_mined"][1])))
        if p.get("top_killed"):
            out.append("Favourite target: **%s** (%s killed)." % (nice(p["top_killed"][0]), number(p["top_killed"][1])))
        if p.get("way"):
            out.append("Mostly gets around by: **%s** (%s)." % (nice(p["way"][0]), km(p["way"][1] / 100)))
        if p.get("deaths") and h >= 1:
            out.append("Dies about every **%s**. Stay safe out there." % ago(p["time"] / p["deaths"]))
        if p.get("mined", 0) >= 1000:
            out.append("Has mined **%s chests** full of blocks." % number(max(1, p["mined"] // 1728)))
        if p.get("jumps", 0) >= 1000:
            out.append("Has jumped **%s** times." % number(p["jumps"]))
        if p.get("fall", 0) >= 100:
            out.append("Has fallen **%s** in total." % km(p["fall"]))
        if p.get("slept"):
            out.append("Has slept in a bed **%s** time%s." % (number(p["slept"]), "" if p["slept"] == 1 else "s"))
        if p.get("damage", 0) >= 100:
            out.append("Has dealt **%s hearts** of damage." % number(p["damage"]))
        return out

    @group.command(name="stats", description="A player's Minecraft stats: time, mobs, deaths, blocks mined, diamonds and more")
    @app_commands.describe(player="Player name (empty = you, if your Discord name matches)")
    @app_commands.autocomplete(player=known_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def stats(inter: discord.Interaction, player: Optional[str] = None):
        ps = mc.stats.everyone()
        if not ps:
            await inter.response.send_message(embed=info_embed("\U0001F4CA No stats yet",
                                                               "Check back after someone has played."), ephemeral=True)
            return
        names = [player] if player else [inter.user.display_name, getattr(inter.user, "global_name", ""), inter.user.name]
        names = [n.strip().lower() for n in names if n and n.strip()]
        p = next((x for n in names for x in ps if x["name"].lower() == n), None)
        if p is None and player:
            hits = [x for x in ps if names and names[0] in x["name"].lower()]
            p = hits[0] if len(hits) == 1 else None
        if p is None:
            recent = ", ".join("`%s`" % x["name"] for x in sorted(ps, key=lambda x: -x.get("last", 0))[:8])
            await inter.response.send_message(embed=err_embed((
                "I don't know a Minecraft player called **%s**." % esc(player[:40]) if player else
                "Type a player name: `/%s stats player:` (names are suggested while you type)." % M) +
                "\nRecent players: %s" % recent, "Who?"), ephemeral=True)
            return

        def rank(key):
            value = TOP[key][2]
            return "#%d of %d" % (1 + sum(1 for x in ps if value(x) > value(p)), len(ps))
        online = p["name"] in mc.online
        title = next(t for need, t in TITLES if p.get("time", 0) / 3600 >= need)
        e = discord.Embed(title="\U0001F4CA %s" % esc(p["name"]), color=GREEN if online else BLURPLE,
                          description="**%s**\n%s" % (title, "\U0001F7E2 Online now" if online else
                                                      "Last seen %s ago" % ago(time.time() - p.get("last", time.time()))))
        e.add_field(name="⏱ Time played", value="**%s**\n%s" % (ago(p.get("time", 0)), rank("time")))
        if p.get("world"):
            e.add_field(name="⚔ Mobs killed", value="**%s**\n%s" % (number(p["mobs"]), rank("mobs")))
        e.add_field(name="\U0001F480 Deaths", value="**%s**%s" % (number(p.get("deaths")), (
            "\n%.1f mobs per death" % kd(p)) if p.get("world") else ""))
        if p.get("world"):
            e.add_field(name="⛏ Blocks mined", value="**%s**\n%s" % (number(p["mined"]), rank("mined")))
            e.add_field(name="\U0001F48E Diamond ore", value="**%s**%s" % (number(p["diamonds"]), (
                "\n%s ancient debris" % number(p["debris"])) if p.get("debris") else ""))
            e.add_field(name="\U0001F9ED Travelled", value="**%s**\n%s" % (km(p["dist"]), rank("dist")))
        e.add_field(name="⭐ Advancements", value="**%s**" % number(p.get("adv")))
        if p.get("pvp"):
            e.add_field(name="\U0001F5E1 Player kills", value="**%s**" % number(p["pvp"]))
        if p.get("joins"):
            e.add_field(name="\U0001F6AA Sessions", value="**%s**%s" % (number(p["joins"]), (
                "\nlongest %s" % ago(p["longest"])) if p.get("longest") else ""))
        if p.get("chats"):
            e.add_field(name="\U0001F4AC Chat", value="**%s** messages" % number(p["chats"]))
        life = [text % number(p[k]) for k, text in (("fish", "\U0001F3A3 %s fish"), ("bred", "\U0001F404 %s animals bred"),
                                                    ("trades", "\U0001F4B0 %s trades"), ("enchants", "✨ %s enchantments"))
                if p.get(k)]
        if life:
            e.add_field(name="\U0001F33E Life", value=" · ".join(life), inline=False)
        foe = p.get("top_killer") or max((p.get("killed_by") or {}).items(), key=lambda kv: kv[1], default=None)
        if foe:
            e.add_field(name="\U0001F608 Nemesis", value="**%s** (%s×)" % (nice(foe[0]), number(foe[1])), inline=False)
        b = badges(p)
        if b:
            e.add_field(name="\U0001F3C5 Badges", value="\n".join(b)[:1024], inline=False)
        facts = fun_facts(p)
        if facts:
            e.add_field(name="\U0001F3B2 Fun fact", value=random.choice(facts), inline=False)
        e.set_footer(text="From the game itself, updated every few minutes · /%s top for leaderboards" % M if p.get("world") else
                     "Counting since the bot joined · /%s top for leaderboards" % M)
        e.set_thumbnail(url="https://mc-heads.net/avatar/%s/64" % p["name"])
        await inter.response.send_message(embed=e)

    @group.command(name="top", description="Minecraft leaderboards: time played, mobs, blocks mined, diamonds and more")
    @app_commands.describe(what="What to rank by (default: time played)")
    @app_commands.choices(what=[app_commands.Choice(name=v[0], value=k) for k, v in TOP.items()])
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def top(inter: discord.Interaction, what: Optional[app_commands.Choice[str]] = None):
        label, icon, value, show = TOP[what.value if what else "time"]
        ps = mc.stats.everyone()
        rows = sorted((p for p in ps if value(p)), key=value, reverse=True)[:10]
        lines = ["%s **%s** · %s%s" % (MEDALS[i] if i < 3 else "`%2d.`" % (i + 1), esc(p["name"]), show(value(p)),
                                      " \U0001F7E2" if p["name"] in mc.online else "") for i, p in enumerate(rows)]
        e = info_embed("%s Minecraft · %s" % (icon, label), "\n".join(lines) or "Nobody on this list yet.")
        e.set_footer(text="%d players · /%s stats <player> for details" % (len(ps), M))
        await inter.response.send_message(embed=e)

    # ---------------- control
    @group.command(name="server", description="Start, stop or restart the Minecraft server (admin)")
    @app_commands.choices(action=[app_commands.Choice(name=n, value=n) for n in ("start", "stop", "restart")] + (
        [app_commands.Choice(name="off: stop it and switch its whole container off", value="off")]
        if bot.power is not None and bot.power.can("mc") else []))
    @app_commands.describe(delay="Seconds of warning for the players before stop/restart (default 10)")
    async def server(inter: discord.Interaction, action: app_commands.Choice[str], delay: Optional[int] = 10):
        if not await require_admin(inter):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        act = action.value
        await inter.response.defer()
        delay = max(0, min(delay or 0, 300))
        if mc.switched_off():
            if act in ("stop", "off"):
                await inter.followup.send(embed=embed("\U0001F4A4 Already off", "Start it with `/%s server start`." % mc.cfg.mc_command, SLATE))
                return
            act = "start"
            note = await inter.followup.send(embed=embed("\U0001F50C Switching the container on…",
                                                         "This takes about a minute.", YELLOW, footer=by(inter)), wait=True)
            err = await mc.wake()
            if err:
                await note.edit(embed=err_embed(err, "Couldn't switch it on"))
                return
            await note.edit(embed=ok_embed("Container is on", None, footer=by(inter)))
        off = act == "off"
        act = "stop" if off else act
        if act != "start" and mc.reachable() and mc.online and delay:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server %s in %d seconds" % (
                    "restarting" if act == "restart" else "stopping", delay), "color": "red", "bold": True}))
            except Exception:
                pass
            await asyncio.sleep(delay)
        rc, out = await mc.ssh(act, timeout=240)
        if rc == 0 and off:
            msg = await inter.followup.send(embed=embed("\U0001F50C Switching the container off…", "The world was saved.",
                                                        YELLOW, footer=by(inter)), wait=True)
            err = await bot.power.switch_off("mc")
            await mc.poll()
            await msg.edit(embed=err_embed(err, "Couldn't switch it off") if err else embed(
                "\U0001F4A4 Minecraft is switched off", "The container's memory is free again.\n"
                "Play again with `/%s server start`." % mc.cfg.mc_command, GREEN, footer=by(inter)))
            return
        if rc == 0:
            await inter.followup.send(embed=ok_embed("Minecraft server: %s" % act, {
                "start": "Starting. I'll say here and in the console channel when players can join.",
                "stop": "The world was saved and the server stopped.",
                "restart": "Restarting. I'll say when players can join."}[act], footer=by(inter)))
            mc.service = {}
            if act == "restart" or (act == "start" and not mc.reachable()):
                mc.set_state("starting", "command")
        else:
            await inter.followup.send(embed=err_embed("`%s` failed:\n```\n%s\n```" % (
                act, (out or mc.ssh_error or "no output")[-1200:]), "Couldn't %s it" % act))

    @group.command(name="cmd", description="Run a Minecraft console command and see the answer (admin)")
    @app_commands.describe(command="e.g. list, time set day, give Steve diamond 5")
    async def cmd(inter: discord.Interaction, command: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        log.info("Minecraft command from %s: %s", inter.user, command)
        await run(inter, command, "⛏ /%s" % command.lstrip("/")[:200])

    @group.command(name="announce", description="Show a big message to everyone in Minecraft (admin)")
    async def announce(inter: discord.Interaction, message: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        text = mc_clean(" ".join(message.split()))[:200]
        if not await need_server(inter):
            return
        try:
            await mc.command("title @a times 10 80 20")
            await mc.command("title @a subtitle " + _json.dumps({"text": text, "color": "yellow"}))
            await mc.command("title @a title " + _json.dumps({"text": "Announcement", "color": "gold", "bold": True}))
            await mc.command("tellraw @a " + _json.dumps([{"text": "[Announcement] ", "color": "gold"},
                                                           {"text": text, "color": "yellow"}]))
        except Exception:
            await inter.followup.send(embed=err_embed("The Minecraft console didn't answer.", "No answer"))
            return
        await inter.followup.send(embed=ok_embed("Announced", esc(text), footer=by(inter)))

    @group.command(name="kick", description="Kick a player from Minecraft (admin)")
    @app_commands.autocomplete(player=online_autocomplete)
    async def kick(inter: discord.Interaction, player: str, reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "kick %s %s" % (player, mc_clean(reason or "Kicked by an admin")[:200]), "", "Kicked " + player)

    @group.command(name="ban", description="Ban a player from Minecraft (admin)")
    @app_commands.autocomplete(player=known_autocomplete)
    async def ban(inter: discord.Interaction, player: str, reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "ban %s %s" % (player, mc_clean(reason or "Banned by an admin")[:200]), "", "Banned " + player)

    @group.command(name="unban", description="Unban a Minecraft player (admin)")
    @app_commands.autocomplete(player=banned_autocomplete)
    async def unban(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "pardon %s" % player, "", "Unbanned " + player)

    @whitelist.command(name="add", description="Let a player join while the whitelist is on (admin)")
    async def wl_add(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "whitelist add %s" % player, "", "Whitelist")

    @whitelist.command(name="remove", description="Take a player off the whitelist (admin)")
    @app_commands.autocomplete(player=known_autocomplete)
    async def wl_remove(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "whitelist remove %s" % player, "", "Whitelist")

    @whitelist.command(name="list", description="Who is on the whitelist (admin)")
    async def wl_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer(ephemeral=True)
        await run(inter, "whitelist list", "\U0001F4CB Whitelist")

    @whitelist.command(name="on", description="Only whitelisted players may join (admin)")
    async def wl_on(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if await run(inter, "whitelist on", "", "Whitelist on") is not None:
            mc._props_at = 0

    @whitelist.command(name="off", description="Anyone may join (admin)")
    async def wl_off(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if await run(inter, "whitelist off", "", "Whitelist off") is not None:
            mc._props_at = 0

    @group.command(name="op", description="Make a player a Minecraft operator, or take it away (server owner)")
    @app_commands.autocomplete(player=known_autocomplete)
    @app_commands.describe(remove="True = take operator away (deop)")
    async def op(inter: discord.Interaction, player: str, remove: bool = False):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "%s %s" % ("deop" if remove else "op", player), "", "Operator")

    # ---------------- world settings (no cheats here on purpose: no give, tp, gamemode, time, ...)
    RULES = {   # name since 1.21.11: (what it does, name before that)
        "pvp": ("Players can hurt each other", "pvp"),
        "players_sleeping_percentage": ("Percentage that must sleep to skip the night", "playersSleepingPercentage"),
        "show_death_messages": ("Deaths are shown in chat", "showDeathMessages"),
    }

    async def admin_run(inter, names, cmd, ok_title):
        """The start every command below shares: rights, names, then run it."""
        if not await require_admin(inter):
            return
        await inter.response.defer()
        for n in names:
            if bad_name(n):
                return await name_error(inter, n)
        await run(inter, cmd, "", ok_title)

    @world.command(name="difficulty", description="Peaceful, easy, normal or hard (admin)")
    @app_commands.choices(to=[app_commands.Choice(name=n, value=n) for n in ("peaceful", "easy", "normal", "hard")])
    async def difficulty(inter: discord.Interaction, to: app_commands.Choice[str]):
        await admin_run(inter, [], "difficulty %s" % to.value, "Difficulty: %s" % to.value)
        mc._props_at = 0

    @world.command(name="rule", description="See or change a game rule, like how many players must sleep (admin)")
    @app_commands.describe(value="true, false or a number (empty = show what it is now)")
    @app_commands.choices(rule=[app_commands.Choice(name="%s: %s" % (k, v[0]), value=k) for k, v in RULES.items()])
    async def rule(inter: discord.Interaction, rule: app_commands.Choice[str], value: Optional[str] = None):
        value = (value or "").strip().lower()
        value = {"on": "true", "yes": "true", "off": "false", "no": "false"}.get(value, value)
        if value and not re.match(r"^(true|false|\d{1,5})$", value):
            await inter.response.send_message(embed=err_embed("Use `true`, `false` or a number."), ephemeral=True)
            return
        if not await require_admin(inter):
            return
        await inter.response.defer()
        name = rule.value
        if mc.reachable():
            try:            # older versions have other names for the rules
                if MC_FAILED_RE.search(await mc.command("gamerule %s" % name)):
                    name = RULES[name][1]
            except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
                pass        # run() says what's wrong
        await run(inter, ("gamerule %s %s" % (name, value)).strip(), "", RULES[rule.value][0])

    @world.command(name="save", description="Save the world to disk right now (admin)")
    async def world_save(inter: discord.Interaction):
        await admin_run(inter, [], "save-all", "World saved")

    class NewWorld(discord.ui.View):
        """The question before a new world: only the one who asked can answer."""

        def __init__(self, inter, seed):
            super().__init__(timeout=120)
            self.asked, self.seed = inter, seed

        async def interaction_check(self, inter):
            if inter.user.id == self.asked.user.id:
                return True
            await inter.response.send_message(embed=err_embed("Only the person who asked can press this."), ephemeral=True)
            return False

        async def on_timeout(self):
            try:
                await self.asked.edit_original_response(embed=embed("Nothing changed", "You didn't choose in time."), view=None)
            except discord.HTTPException:
                pass

        @discord.ui.button(label="Start the new world", emoji="\U0001F331", style=discord.ButtonStyle.danger)
        async def yes(self, inter, button):
            self.stop()
            if mc.busy:
                await inter.response.edit_message(embed=err_embed("Wait: a %s is running." % mc.busy), view=None)
                return
            mc.busy = "new world"
            try:
                await inter.response.edit_message(embed=embed("\U0001F331 Making a new world…", (
                    "Backing up the old world, then making the new one. This takes a few minutes."), ORANGE,
                    footer=by(inter)), view=None)
                e = await make_new_world(inter, self.seed)
            finally:
                mc.busy = ""
            try:
                await inter.edit_original_response(embed=e)
            except discord.HTTPException:       # Discord allows changes for 15 minutes
                await inter.channel.send(embed=e)

        @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
        async def no(self, inter, button):
            self.stop()
            await inter.response.edit_message(embed=embed("Nothing changed", "The world stays as it is."), view=None)

    # not in /mc world rule, but kept in a new world when someone changed them in the console (new name, old name)
    KEPT_RULES = [("keep_inventory", "keepInventory"), ("mob_griefing", "mobGriefing"),
                  ("natural_health_regeneration", "naturalRegeneration"), ("immediate_respawn", "doImmediateRespawn"),
                  ("show_advancement_messages", "announceAdvancements"), ("advance_time", "doDaylightCycle"),
                  ("advance_weather", "doWeatherCycle"), ("spawn_phantoms", "doInsomnia"),
                  ("respawn_radius", "spawnRadius"), ("random_tick_speed", "randomTickSpeed")]

    async def make_new_world(inter, seed):
        """-> the embed with how it went"""
        async def ask(cmd):
            try:
                return await mc.command(cmd)
            except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
                return ""
        # the game rules belong to the world: remember them
        keep = []
        if await ask("seed"):           # it answers
            for names in [(k, v[1]) for k, v in RULES.items()] + KEPT_RULES:
                for name in names:
                    m = re.search(r"(?::|set to:?) *(true|false|\d+)\s*$", await ask("gamerule %s" % name))
                    if m:
                        keep.append("gamerule %s %s" % (name, m.group(1)))
                        break
            m = re.search(r"\b(peaceful|easy|normal|hard)\b", await ask("difficulty"), re.I)
            if m:
                keep.append("difficulty %s" % m.group(1).lower())
        if mc.online:
            await ask('tellraw @a ' + _json.dumps({"text": "A new world is coming: the server stops in 10 seconds",
                                                   "color": "red", "bold": True}))
            await asyncio.sleep(10)
        rc, out = await mc.ssh("new-world", *([seed] if seed else []), timeout=3600)
        mc._backups_at = mc._props_at = 0
        if rc != 0:
            if "not allowed" in out:
                return err_embed("The Minecraft server's tool is too old for this. It updates by itself every 3 hours, or run "
                                 "`mcctl self-update` in its container. Nothing changed.", "Not possible yet")
            return embed("⛔ New world failed", None, RED, output=out.splitlines()[-25:], footer=by(inter))
        old = mc.kv(out).get("old", "")
        mc.stats.new_world()
        mc.seed, mc._world_at, mc.ready_at = "", 0, None
        mc.set_state("starting", "new world")
        for _ in range(200):            # ten minutes
            await asyncio.sleep(3)
            m = re.search(r"-?\d+", await ask("seed"))
            if m:
                mc.seed = m.group(0)
                break
        kept = "\n\U0001F4E6 The old world is kept forever as `%s`. Go back with `/%s backup restore`." % (
            old, bot.cfg.mc_command) if old else ""
        if not mc.seed:
            return embed("\U0001F331 The new world is being made", "It's taking long. Check `/%s status` in a few minutes.%s" % (
                bot.cfg.mc_command, kept), ORANGE, footer=by(inter))
        failed = [c for c in keep if MC_FAILED_RE.search(await ask(c) or "<--[HERE]")]
        if failed:
            kept += "\n⚠ Set these again yourself: " + ", ".join("`%s`" % c for c in failed)
        return ok_embed("The new world is ready", "\U0001F331 Seed: `%s`%s" % (mc.seed, kept), footer=by(inter))

    @world.command(name="new", description="Start a completely new world. The old one is kept as a backup (owner)")
    @app_commands.describe(seed="The seed of the new world (empty = random)")
    async def world_new(inter: discord.Interaction, seed: Optional[str] = None):
        if not await require(inter, bot.is_owner, "to be the server owner"):
            return
        seed = (seed or "").strip()
        problem = ("Wait: a %s is running." % mc.busy if mc.busy else
                   "A seed can only have letters, numbers and `_` (and a `-` in front), without spaces."
                   if seed and not re.match(r"^-?[A-Za-z0-9_]{1,50}$", seed) else "")
        if problem:
            await inter.response.send_message(embed=err_embed(problem), ephemeral=True)
            return
        await inter.response.send_message(view=NewWorld(inter, seed), embed=embed("\U0001F331 Start a completely new world?", (
            "Seed: %s\n\n**Everyone starts over:** buildings, inventories, advancements and the Minecraft stats.\n"
            "**This stays:** whitelist, operators, bans, settings and the usual game rules.\n\n"
            "The old world is backed up first and kept forever, so you can go back.") % (
                "`%s`" % seed if seed else "**random**"), ORANGE))

    @group.command(name="update", description="Update Minecraft to the newest version (admin)")
    async def update(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        await inter.response.defer()
        msg = await inter.followup.send(embed=embed("⬇ Updating Minecraft…", "Backing up the world, then downloading "
                                                    "the newest version. This takes a few minutes.", ORANGE,
                                                    footer=by(inter)), wait=True)
        if mc.online:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server updating: back in a few minutes",
                                                              "color": "red", "bold": True}))
            except Exception:
                pass
        mc.busy = "update"
        try:
            rc, out = await mc.ssh("update", timeout=1800)
        finally:
            mc.busy = ""
        info_kv = mc.kv(out)
        mc._props_at = mc._backups_at = 0
        if rc == 0:
            text = ("Now on **%s**." % esc(info_kv["version"])) if info_kv.get("version") else "Done."
            if info_kv.get("changed") == "no":
                text = "Already the newest version (%s)." % esc(info_kv.get("version", "?"))
            await msg.edit(embed=ok_embed("Minecraft updated", text, footer=by(inter)))
        else:
            await msg.edit(embed=embed("⛔ Update failed", None, RED, output=out.splitlines()[-25:], footer=by(inter)))

    @group.command(name="diagnose", description="Check the Minecraft server; with Claude, explains what's wrong (admin)")
    @app_commands.checks.cooldown(1, 60, key=lambda i: i.guild_id)
    async def diagnose(inter: discord.Interaction, question: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        await inter.followup.send(embed=await mc.diagnose(question or ""))

    # ---------------- backups
    async def backup_autocomplete(inter, current):
        items = await mc.load_backups(max_age=60)
        cur = current.lower()
        return [app_commands.Choice(name=("%s%s · %s · %s ago" % ("\U0001F4CC " if b["kept"] else "", b["name"],
                                                                 human_size(b["size"]), ago(time.time() - b["time"])))[:100],
                                    value=b["name"]) for b in items if cur in b["name"].lower()][:25]

    @backup.command(name="now", description="Make a Minecraft world backup now (admin)")
    async def backup_now(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        ok, text = await mc.run_backup("manual", by(inter))
        await inter.followup.send(embed=ok_embed("Backup made", text) if ok else err_embed(text, "Backup failed"))

    async def mc_backups(fresh):
        return [{"name": b["name"], "time": b["time"], "size": b["size"], "keep": b["kept"], "extra": ""}
                for b in await mc.load_backups(max_age=0 if fresh else 60)]

    async def mc_delete(b):
        rc, out = await mc.ssh("delete", b["name"], timeout=30)
        mc._backups_at = 0
        if rc != 0:
            raise RuntimeError("the Minecraft server's tool is too old for this. It updates by itself every 3 hours."
                               if "not allowed" in out else out.strip()[-300:] or "exit %s" % rc)

    backups = BackupSource(
        "Minecraft backups", mc_backups, lambda b: mc.backup_parts(b["name"], b["size"], SHARE_PIECE), mc_delete,
        lambda: "a %s is running." % mc.busy if mc.busy else "", lambda: (
            "every %gh when someone played" % bot.cfg.mc_backup_hours) + (
            " · only the newest %s stay" % mc.service["keep_backups"] if mc.service.get("keep_backups") else ""))

    @backup.command(name="list", description="All Minecraft world backups, with download and delete buttons (admin)")
    async def backup_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer(ephemeral=True)
        await send_backup_list(bot, inter, backups, by)

    @backup.command(name="keep", description="Keep a known-good Minecraft backup forever (admin)")
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_keep(inter: discord.Interaction, backup: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        rc, out = await mc.ssh("keep", backup, timeout=30)
        mc._backups_at = 0
        await inter.followup.send(embed=ok_embed("Kept forever", "`%s`" % esc(backup)) if rc == 0 else
                                  err_embed(out[-500:] or "No such backup.", "Couldn't keep it"))

    @backup.command(name="restore", description="Put a Minecraft world backup back: everything since then is lost (owner)")
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_restore(inter: discord.Interaction, backup: str):
        if not await require(inter, bot.is_owner, "to be the server owner"):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        await inter.response.defer()
        items = await mc.load_backups(max_age=0)
        if not any(b["name"] == backup for b in items):
            await inter.followup.send(embed=err_embed("No backup called `%s`. Pick one from the list." % esc(backup)))
            return
        msg = await inter.followup.send(embed=embed("\U0001F4E6 Restoring the Minecraft world…", (
            "Stopping the server, making a safety backup of the world as it is now, then putting `%s` back." % backup),
            ORANGE, footer=by(inter)), wait=True)
        if mc.online:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server restoring a backup: stopping in 10 seconds",
                                                              "color": "red", "bold": True}))
            except Exception:
                pass
            await asyncio.sleep(10)
        mc.busy = "restore"
        try:
            rc, out = await mc.ssh("restore", backup, timeout=3600)
        finally:
            mc.busy = ""
        mc._backups_at = 0
        if rc == 0:
            safety = mc.kv(out).get("safety", "")
            await msg.edit(embed=ok_embed("World restored", "`%s` is back. The server is starting; I'll say when "
                                          "players can join.%s" % (backup, "\nThe world as it was is kept as `%s`." %
                                                                   safety if safety else ""), footer=by(inter)))
            mc.set_state("starting", "restore")
        else:
            await msg.edit(embed=embed("⛔ Restore failed", None, RED, output=out.splitlines()[-25:], footer=by(inter)))

    # ---------------- setup
    @setup.command(name="console", description="Channel for the live Minecraft console (leave empty = off)")
    async def setup_console(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "MC_CONSOLE_CHANNEL_ID", "mc_console_channel", channel, "Minecraft console")

    @setup.command(name="chat", description="Channel for Minecraft chat, joins, deaths (leave empty = off)")
    async def setup_chat(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "MC_CHAT_CHANNEL_ID", "mc_chat_channel", channel, "Minecraft chat")

    @setup.command(name="backups", description="Channel where Minecraft backups are posted (empty = off)")
    async def setup_backups(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        here = bot.gs(inter.guild)
        here.mc_backup_channel = channel.id if channel else 0
        here.save("MC_BACKUP_CHANNEL_ID", channel.id if channel else "")
        if channel:
            await inter.response.send_message(embed=ok_embed("Minecraft backup channel set", (
                "Backups are posted in %s (every %gh, when someone played), with the file when it fits. "
                "They are always kept on the Minecraft server too.%s") % (
                channel.mention, bot.cfg.mc_backup_hours, missing_perms(channel))))
        else:
            await inter.response.send_message(embed=ok_embed("Minecraft backup channel turned off"))

    @setup.command(name="info", description="A live Minecraft info display in a channel (empty = off)")
    @app_commands.describe(channel="Channel for the display (one message that updates every minute)",
                           address="The address players connect to, e.g. mc.example.com",
                           name="Name shown on the display")
    async def setup_info(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                         address: Optional[str] = None, name: Optional[str] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        c, here = bot.cfg, bot.gs(inter.guild)
        if (address is not None or name is not None) and not bot.is_home_admin(inter.user):
            address = name = None
        if address is not None:
            c.mc_address = address.strip()
            c.save("MC_ADDRESS", c.mc_address)
        if name is not None:
            c.mc_name = name.strip()[:100]
            c.save("MC_NAME", c.mc_name)
        if channel is None:
            if address is None and name is None:
                here.mc_info_channel = here.mc_info_message = 0
                here.save("MC_INFO_CHANNEL_ID", "")
                here.save("MC_INFO_MESSAGE_ID", "")
                await inter.response.send_message(embed=ok_embed("Minecraft info display turned off"))
            else:
                await inter.response.send_message(embed=ok_embed("Saved", "Address: `%s`" % (c.mc_address or "not set")))
            return
        here.mc_info_channel, here.mc_info_message = channel.id, 0
        here.save("MC_INFO_CHANNEL_ID", channel.id)
        here.save("MC_INFO_MESSAGE_ID", "")
        await inter.response.send_message(embed=ok_embed("Minecraft info display set", (
            "The display appears in %s within a minute and updates every minute.%s%s") % (
            channel.mention, "" if c.mc_address else "\nTip: add `address:` so players know where to join.",
            missing_perms(channel))))
        await mc.refresh_info()

    return group
