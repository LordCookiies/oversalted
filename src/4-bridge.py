# --------------------------------------------------------------------------- look & feel

GREEN, RED, YELLOW, BLURPLE, ORANGE = 0x57F287, 0xED4245, 0xFEE75C, 0x5865F2, 0xF0A030
SLATE, DARK, TEAL = 0x4F545C, 0x2B2D31, 0x1ABC9C
EMBED_TEXT_LIMIT = 3900      # per embed description (Discord max 4096)
MESSAGE_TEXT_LIMIT = 5800    # all embeds in one message together (Discord max 6000)

# Discord "ansi" code block colours
GRAY_, RED_, GREEN_, YELLOW_, BLUE_, PINK_, CYAN_, WHITE_ = "30", "31", "32", "33", "34", "35", "36", "37"
RESET = "\x1b[0m"


def ansi(code, text):
    return "\x1b[%sm%s%s" % (code, text, RESET)


def embed(title=None, text=None, color=BLURPLE, output=None, footer=None):
    """Standard embed. `output` (list of lines) is shown in a code block under the text."""
    desc = text or ""
    if output is not None:
        block = "\n".join(console_safe(l) for l in output) or "(no output)"
        room = EMBED_TEXT_LIMIT - len(desc) - 20
        if len(block) > room:
            block = block[:max(room, 0)] + "\n… (truncated)"
        desc = (desc + "\n" if desc else "") + "```\n%s\n```" % block
    e = discord.Embed(title=title, description=desc or None, color=color)
    if footer:
        e.set_footer(text=footer)
    return e


def ok_embed(title, text=None, **kw):
    return embed("✅ " + title, text, GREEN, **kw)


def err_embed(text, title="Can't do that"):
    return embed("⛔ " + title, text, RED)


def info_embed(title, text=None, **kw):
    return embed(title, text, BLURPLE, **kw)


async def send_embeds(channel, embeds):
    """Send embeds packed into as few messages as Discord allows (10 per message, 6000 chars)."""
    batch, size = [], 0
    for e in embeds:
        n = len(e)
        if batch and (len(batch) == 10 or size + n > MESSAGE_TEXT_LIMIT):
            await channel.send(embeds=batch)
            batch, size = [], 0
        batch.append(e)
        size += n
    if batch:
        await channel.send(embeds=batch)


# --------------------------------------------------------------------------- helpers

BAN_RE = re.compile(r"\b((?:EOS|Steam|XBL|PSN|EGS)_[0-9A-Za-z]+)\b(?:[^(\n]*\(([^)]*)\))?")
ENTITY_RE = re.compile(r"^\s*(\d+)\s*[-:=.]\s*([A-Za-z][\w]*)\s*$")
LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2}:\d{2})\s+[\d.]+\s+([A-Z]{3})\s?(.*)$")
EXEC_RE = re.compile(r"^Executing command '(.*)' by (\w+)")
PLAYER_EVENT_RE = re.compile(r"^Player '(.+?)' (joined the game|left the game|died|killed by '?(.*?)'?)$")

# Creatures offered by /7dtd spawn when the server's own list can't be read
DEFAULT_CREATURES = [
    "animalChicken", "animalRabbit", "animalBoar", "animalStag", "animalWolf", "animalBear",
    "animalZombieDog", "animalZombieVulture", "zombieBoe", "zombieJoe", "zombieArlene",
    "zombieMarlene", "zombieFatHawaiian", "zombieNurse", "zombieScreamer", "zombieSpider",
    "zombieBiker", "zombieUtilityWorker", "zombieDemolition", "zombieWight",
]

SLAP_OBJECTS = [
    "a large trout", "a rotten zombie arm", "a wet sock", "an expired can of chili",
    "a rubber chicken", "a stack of 40 raw iron", "a crumpled duct tape roll",
    "a zombie dog's chew toy", "a cactus", "the entire patch notes", "a soggy boiled-water jar",
    "a traffic cone", "a frozen lemon", "a very confused vulture",
]


def esc(text):
    return discord.utils.escape_markdown(text)


def console_safe(line, limit=400):
    line = line.replace("`", "ˋ")
    return line if len(line) <= limit else line[:limit] + " …"


def chunk_lines(lines, limit=1900):
    chunks, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) + 1 > limit:
            chunks.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def pretty_console_line(line, colors=True):
    """Raw telnet line -> (short readable line, severity 0/1/2)."""
    m = LOG_RE.match(line)
    if not m:  # output of a command
        return ("  " + console_safe(line)), 0
    clock, level, msg = m.groups()
    sev = 2 if level in ("ERR", "EXC") else 1 if level == "WRN" else 0
    c, tag = WHITE_, None
    chat = CHAT_RE.search(msg)
    gmsg = GMSG_RE.search(msg)
    ex = EXEC_RE.match(msg)
    if chat:
        to = chat.group("to")
        tag, c = "chat", GREEN_
        msg = "%s%s: %s" % ("" if to.lower() == "global" else "(%s) " % to, chat.group("name"), chat.group("msg"))
    elif gmsg:
        tag, c, msg = "game", CYAN_, gmsg.group("msg")
    elif ex:
        tag, c, msg = "cmd", PINK_, "%s  (via %s)" % (ex.group(1), ex.group(2))
    msg = console_safe(msg)
    if sev == 2:
        c = RED_
    elif sev == 1:
        c = YELLOW_
    lvl_color = RED_ if sev == 2 else YELLOW_ if sev == 1 else BLUE_
    label = tag or level
    if not colors:
        return "%s %-4s %s" % (clock, label, msg), sev
    return "%s %s %s" % (ansi(GRAY_, clock), ansi(lvl_color, "%-4s" % label), ansi(c, msg) if c != WHITE_ else msg), sev


def game_event(msg):
    """GMSG text -> (kind, pretty text)"""
    m = PLAYER_EVENT_RE.match(msg)
    if m:
        name, what = esc(m.group(1)), m.group(2)
        if what == "joined the game":
            return "join", "\U0001F7E2 **%s** joined the game" % name
        if what == "left the game":
            return "leave", "\U0001F534 **%s** left the game" % name
        if what == "died":
            return "death", "\U0001F480 **%s** died" % name
        return "death", "\U0001F480 **%s** was killed by **%s**" % (name, esc(m.group(3) or "?"))
    low = msg.lower()
    if "died" in low or "killed" in low:
        return "death", "\U0001F480 " + esc(msg)
    return "event", "\U0001F4E2 " + esc(msg)


CHAT_KINDS = {  # kind: (title, colour)
    "chat": (None, BLURPLE),
    "join": (None, GREEN),
    "leave": (None, RED),
    "death": (None, SLATE),
    "event": (None, YELLOW),
}


def parse_player_list(lines):
    """[(entity_id, name), ...] from 'lp' output"""
    return [(m.group("id"), m.group("name")) for m in (PLAYER_RE.match(l) for l in lines) if m]


def parse_players(lines):
    names = [n for _, n in parse_player_list(lines)]
    total = len(names)
    for l in lines:
        m = TOTAL_RE.search(l)
        if m:
            total = int(m.group(1))
    return total, names


def parse_time(lines):
    for l in lines:
        m = TIME_RE.search(l)
        if m:
            return int(m.group(1)), m.group(2)
    return None, None


def quote(text):
    return '"%s"' % " ".join(text.replace('"', "'").split())


async def run_shell(cmd, timeout=900):
    proc = await asyncio.create_subprocess_shell(
        cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return -1, "(timed out after %ss)" % timeout
    text = ANSI_RE.sub("", out.decode("utf-8", "replace")).replace("\r", "\n")
    text = "\n".join(l for l in text.splitlines() if l.strip())
    return proc.returncode, text[-1500:]



# --------------------------------------------------------------------------- game updates (SteamCMD)

APP_ID = "294420"  # 7 Days to Die Dedicated Server
PROGRESS_RE = re.compile(r"Update state \(0x[0-9a-fA-F]+\) ([\w ,]+?), progress: ([\d.]+) \((\d+) / (\d+)\)")
VERSION_RE = re.compile(r"Game version:\s*(.+?)\s*(?:Compatibility|$)")


def read_manifest(server_dir):
    """-> (installed build id or None, installed branch)"""
    try:
        with open(os.path.join(server_dir, "steamapps", "appmanifest_%s.acf" % APP_ID), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None, "public"
    build = re.search(r'"buildid"\s+"(\d+)"', text)
    beta = re.search(r'"BetaKey"\s+"([^"]+)"', text)
    return (build.group(1) if build else None), (beta.group(1) if beta else "public")


def as_game_user(cfg, args):
    """Run SteamCMD as the owner of the game files (never leave root-owned files behind)."""
    user = cfg.game_user or "root"
    if user != "root" and os.geteuid() == 0:
        try:
            home = pwd.getpwnam(user).pw_dir
        except KeyError:
            return list(args)
        return ["runuser", "-u", user, "--", "env", "HOME=" + home] + list(args)
    return list(args)


async def stream_process(args, on_line=None, timeout=3600, keep=60):
    """Run a program, calling on_line for every output line (also '\r' progress lines)."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    lines = collections.deque(maxlen=keep)

    async def pump():
        buf = b""
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for part in parts:
                line = ANSI_RE.sub("", part.decode("utf-8", "replace")).strip()
                if line:
                    lines.append(line)
                    if on_line:
                        on_line(line)
        await proc.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        lines.append("(stopped: took longer than %d minutes)" % (timeout // 60))
        return -1, list(lines)
    return proc.returncode, list(lines)


async def latest_build(cfg, branch):
    """Newest build id Steam offers for this branch (None if unknown)."""
    args = as_game_user(cfg, [cfg.steamcmd, "+login", "anonymous", "+app_info_update", "1",
                              "+app_info_print", APP_ID, "+quit"])
    _, lines = await stream_process(args, timeout=300, keep=100000)
    text = "\n".join(lines)
    i = text.rfind('"branches"')
    if i < 0:
        return None
    m = re.search(r'"%s"\s*\{[^{}]*?"buildid"\s+"(\d+)"' % re.escape(branch), text[i:])
    return m.group(1) if m else None


def progress_bar(pct, width=18):
    full = int(round(pct / 100.0 * width))
    return "█" * full + "░" * (width - full)


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%d B" % n if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


# --------------------------------------------------------------------------- bot self-update


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4]) or (0,)


def read_small(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def write_small(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")


def http_get(url, timeout=30):
    """Download a URL (runs in a thread so the bot keeps going)."""
    import urllib.request

    def get():
        req = urllib.request.Request(url, headers={"User-Agent": "7dtd-discord-bot", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8")
    return asyncio.get_running_loop().run_in_executor(None, get)


def changes_since(changelog, current, limit=1000):
    """The changelog sections ('## 2.1.0 ...') for versions newer than `current`."""
    out, keep = [], False
    for line in changelog.splitlines():
        m = re.match(r"#+\s*v?(\d+(?:\.\d+)+)", line)
        if m:
            keep = version_tuple(m.group(1)) > version_tuple(current)
            if keep:
                out.append("**v%s**" % m.group(1))
            continue
        if keep and line.strip():
            out.append(line.rstrip())
    text = "\n".join(out)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


# --------------------------------------------------------------------------- shell channel

SHELL_MARK = "__7DTD_SHELL_DONE__"


class ShellSession:
    """One long-lived bash process. Messages are typed into it; output is streamed back."""

    def __init__(self, on_text):
        self._on_text = on_text
        self.proc = None
        self._lock = asyncio.Lock()

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    async def _start(self):
        home = os.path.expanduser("~") or "/"
        env = dict(os.environ)
        env.update(TERM="dumb", NO_COLOR="1", SYSTEMD_COLORS="0", PAGER="cat", SYSTEMD_PAGER="",
                   GIT_PAGER="cat", DEBIAN_FRONTEND="noninteractive", HOME=home)
        self.proc = await asyncio.create_subprocess_exec(
            "/bin/bash", "--noprofile", "--norc",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            cwd=home, env=env, start_new_session=True,
        )
        asyncio.get_running_loop().create_task(self._read(self.proc))
        self._on_text("[new shell: user %s, folder %s]\n" % (getpass.getuser(), home))

    async def _read(self, proc):
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            self._on_text(ANSI_RE.sub("", chunk.decode("utf-8", "replace")).replace("\r\n", "\n"))
        await proc.wait()
        self._on_text("\n[shell closed (exit %s). A new one starts with your next command.]\n" % proc.returncode)

    async def run(self, text):
        async with self._lock:
            if not self.alive:
                await self._start()
            data = text.rstrip("\n") + '\necho "%s $? $PWD"\n' % SHELL_MARK
            self.proc.stdin.write(data.encode("utf-8"))
            await self.proc.stdin.drain()

    def _children(self):
        kids = []
        if not self.alive:
            return kids
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open("/proc/%s/stat" % pid) as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            if ppid == self.proc.pid:
                kids.append(int(pid))
        return kids

    def signal_running(self, sig):
        """Send a signal to whatever command is running (not to the shell itself)."""
        n = 0
        for pid in self._children():
            try:
                os.kill(pid, sig)
                n += 1
            except OSError:
                pass
        return n

    def reset(self):
        if self.alive:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass


# --------------------------------------------------------------------------- discord


class Bridge(discord.Client):
    MAX_BUFFER = 5000

    def __init__(self, cfg):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.cfg = cfg
        self.tree = app_commands.CommandTree(self)
        self.telnet = TelnetClient(
            cfg.telnet_host, cfg.telnet_port, cfg.telnet_password, self.on_game_line, self.on_telnet_state
        )
        self.shell = ShellSession(self.on_shell_text)
        self.exclude = re.compile(cfg.console_exclude) if cfg.console_exclude else None
        self.console_lines = collections.deque()
        self.chat_events = collections.deque(maxlen=500)   # (kind, text)
        self.notes = collections.deque(maxlen=50)           # embeds for the console channel
        self.shell_buf = ""
        self.shell_last = 0.0
        self.dropped = 0
        self.owner_ids = set()
        self._announced = None
        self._warned = set()
        self._players, self._players_at = [], 0.0
        self._creatures = None
        self._cooldowns = {}
        self.updating = False
        self.steam_lock = asyncio.Lock()
        self._notified_build = None
        self.bot_updating = False
        self._notified_bot = None
        self._status_text, self._status_at, self._status_state = "", 0.0, None
        self._status_shown, self._status_recent = None, collections.deque(maxlen=6)
        self.world_init()

    # ---- lifecycle
    async def setup_hook(self):
        register_commands(self)
        self.loop.create_task(self.telnet.run())
        self.loop.create_task(self.flusher())
        self.loop.create_task(self.status_loop())
        self.loop.create_task(self.command_watchdog())
        self.loop.create_task(self.update_check_loop())
        self.loop.create_task(self.bot_update_loop())
        self.loop.create_task(self.log_loop())
        self.loop.create_task(self.health_loop())
        self.loop.create_task(self.info_loop())

    async def on_ready(self):
        log.info("Logged in to Discord as %s (id %s), bot version %s", self.user, self.user.id, BOT_VERSION)
        await self.report_self_update()
        try:
            info = await self.application_info()
            if info.team:
                self.owner_ids = {m.id for m in info.team.members}
            elif info.owner:
                self.owner_ids = {info.owner.id}
        except Exception:
            log.warning("Could not read the bot's owner", exc_info=True)
        if not (self.cfg.console_channel or self.cfg.chat_channel):
            log.warning("No channels configured yet: use /%s setup in Discord", self.cfg.command_name)
        for name, cid in (("console", self.cfg.console_channel), ("chat", self.cfg.chat_channel),
                          ("shell", self.cfg.shell_channel)):
            if cid and self.get_channel(cid) is None:
                log.error("%s channel %s not found or the bot cannot see it", name, cid)

    async def on_guild_join(self, guild):
        await self.sync_guild(guild)

    OWNED_FILE = "commands-owned.json"

    def owned_commands(self):
        try:
            with open(os.path.join(APP_DIR, self.OWNED_FILE), encoding="utf-8") as f:
                names = set(json.load(f))
        except (OSError, ValueError):
            names = set()
        return names | {self.cfg.command_name}

    def save_owned(self, names):
        try:
            write_small(os.path.join(APP_DIR, self.OWNED_FILE), json.dumps(sorted(names)))
        except OSError:
            log.warning("Could not save the list of our commands", exc_info=True)

    async def sync_guild(self, guild, only_if_missing=False):
        """Add/update OUR commands in this guild without removing any other commands
        (a bulk sync would delete the commands of another program using the same bot).
        A top-level name that another program already uses (e.g. its own /help) is left alone."""
        try:
            existing = await self.http.get_guild_commands(self.application_id, guild.id)
            names = {c.get("name") for c in existing}
            if not hasattr(self, "_global_names"):
                try:
                    self._global_names = {c.get("name") for c in await self.http.get_global_commands(self.application_id)}
                except Exception:
                    self._global_names = set()
            owned = self.owned_commands()
            mine = []
            for command in self.tree.get_commands():
                if command.name not in owned and (command.name in names or command.name in self._global_names):
                    if (guild.id, command.name) not in self._warned:
                        self._warned.add((guild.id, command.name))
                        log.warning("/%s is already used by another program on this bot: not replacing it", command.name)
                        self.notes.append(embed("\u26A0 /%s is taken" % command.name, (
                            "Another program on this bot already has a `/%s` command, so I left it alone. "
                            "To use mine, give it another name in config.env (`%s=`) and restart the bot.") % (
                            command.name, "HELP_COMMAND" if command.name == self.cfg.help_command else "BOT_COMMAND"),
                            ORANGE))
                    continue
                mine.append(command)
            if only_if_missing and all(c.name in names for c in mine):
                return
            for command in mine:
                await self.http.upsert_guild_command(self.application_id, guild.id, command.to_dict(self.tree))
            if not owned.issuperset(c.name for c in mine):
                self.save_owned(owned | {c.name for c in mine})
            log.info("Slash commands (%s) registered in %s", " ".join("/" + c.name for c in mine), guild.name)
        except Exception:
            log.exception("Could not register slash commands in %s", guild.name)

    async def command_watchdog(self):
        """Register commands at start, then re-add them if something removed them."""
        await self.wait_until_ready()
        first = True
        while not self.is_closed():
            for guild in list(self.guilds):
                await self.sync_guild(guild, only_if_missing=not first)
            first = False
            await asyncio.sleep(600)

    # ---- permissions
    def is_owner(self, user):
        """Discord server owner or the bot's owner."""
        if user.id in self.owner_ids:
            return True
        return isinstance(user, discord.Member) and user.guild.owner_id == user.id

    def is_setup_admin(self, user):
        return self.is_owner(user) or (isinstance(user, discord.Member) and user.guild_permissions.administrator)

    def is_admin(self, member):
        if self.is_setup_admin(member):
            return True
        if not isinstance(member, discord.Member):
            return False
        if self.cfg.admin_role:
            return any(r.id == self.cfg.admin_role for r in member.roles)
        return member.guild_permissions.manage_guild

    def can_shell(self, user):
        return self.is_owner(user) or user.id in self.cfg.shell_users

    # ---- game -> discord
    def on_game_line(self, line):
        if not (self.exclude and self.exclude.search(line)):
            if len(self.console_lines) >= self.MAX_BUFFER:
                self.console_lines.popleft()
                self.dropped += 1
            self.console_lines.append(line)
        if not self.cfg.chat_channel:
            return
        m = CHAT_RE.search(line)
        if m:
            if m.group("src") == "-non-player-" or m.group("eid") == "-1":
                return  # server messages, including our own relayed Discord chat
            if m.group("to").lower() != "global" and not self.cfg.relay_all_chat:
                return
            tag = "" if m.group("to").lower() == "global" else "*(%s)* " % m.group("to")
            self.chat_events.append(("chat", "%s**%s**: %s" % (tag, esc(m.group("name")), esc(m.group("msg")))))
            return
        m = GMSG_RE.search(line)
        if m:
            self.chat_events.append(game_event(m.group("msg")))

    async def on_telnet_state(self, up, reason):
        if up:
            self._creatures = None  # re-read the creature list after a (re)start
        if up == self._announced:
            return
        if up and self.watch_active():
            note = embed("\U0001F50C Console connected", "Connected to the server console.", BLURPLE)
        elif not up and self.watch_active() and self._announced:
            note = embed("\U0001F50C Console disconnected", "The server console closed (server stopping or restarting?).",
                         SLATE, footer=reason)
        elif up:
            note = embed("\U0001F7E2 Server online", "Connected to the 7 Days to Die server console.", GREEN)
        elif self._announced:
            note = embed("\U0001F534 Server offline", "Lost connection to the server console.\nReconnecting automatically…",
                         RED, footer=reason)
        else:
            note = embed("\U0001F534 Server not reachable", "Can't reach the server console. Retrying automatically…",
                         RED, footer=reason)
        self._announced = up
        self.notes.append(note)
        # run in the background: the telnet reader must not wait on this
        asyncio.get_running_loop().create_task(self._safe_presence())

    async def _safe_presence(self):
        try:
            await self.refresh_status()
        except Exception:
            log.debug("presence update failed", exc_info=True)

    def on_shell_text(self, text):
        self.shell_buf = (self.shell_buf + text)[-200000:]
        self.shell_last = time.monotonic()

    def channel(self, cid, name):
        if not cid:
            return None
        ch = self.get_channel(cid)
        if ch is None and (name, cid) not in self._warned:
            self._warned.add((name, cid))
            log.error("Cannot find %s channel %s", name, cid)
        return ch

    async def flusher(self):
        await self.wait_until_ready()
        while not self.is_closed():
            for part in (self.flush_console, self.flush_chat, self.flush_shell):
                try:
                    await part()
                except Exception:
                    log.exception("Failed to post to Discord")
            await asyncio.sleep(1.5)

    async def flush_console(self):
        console = self.channel(self.cfg.console_channel, "console")
        embeds = []
        while self.notes:
            embeds.append(self.notes.popleft())
        if self.console_lines:
            raw = list(self.console_lines)
            self.console_lines.clear()
            pretty = [pretty_console_line(l, self.cfg.console_colors) for l in raw]
            chunks, cur, size, sev = [], [], 0, 0
            for text, s in pretty:  # chunk while remembering the worst severity per chunk
                if cur and size + len(text) + 1 > EMBED_TEXT_LIMIT - 20:
                    chunks.append(("\n".join(cur), sev))
                    cur, size, sev = [], 0, 0
                cur.append(text)
                size += len(text) + 1
                sev = max(sev, s)
            if cur:
                chunks.append(("\n".join(cur), sev))
            skipped = sum(c.count("\n") + 1 for c, _ in chunks[:-3]) + self.dropped
            chunks = chunks[-3:]  # at most 3 big embeds per flush
            self.dropped = 0
            if skipped:
                embeds.append(embed(None, "*… %d console lines skipped (too much output)*" % skipped, YELLOW))
            lang = "ansi" if self.cfg.console_colors else ""
            for text, s in chunks:
                embeds.append(discord.Embed(description="```%s\n%s\n```" % (lang, text),
                                            color=RED if s == 2 else ORANGE if s == 1 else DARK))
        if console and embeds:
            await send_embeds(console, embeds)

    async def flush_chat(self):
        if not self.chat_events:
            return
        events = list(self.chat_events)
        self.chat_events.clear()
        chat = self.channel(self.cfg.chat_channel, "chat")
        if not chat:
            return
        embeds, kind, lines = [], None, []
        for k, text in events[-60:]:  # group consecutive events of the same kind into one embed
            if lines and (k != kind or sum(len(l) + 1 for l in lines) + len(text) > EMBED_TEXT_LIMIT):
                embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
                lines = []
            kind = k
            lines.append(text)
        if lines:
            embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
        await send_embeds(chat, embeds)

    async def flush_shell(self):
        if not self.shell_buf:
            return
        buf = self.shell_buf
        if "\n" in buf:
            text, rest = buf.rsplit("\n", 1)
        else:
            text, rest = "", buf
        # a half line is only posted once the command has been quiet for a moment (e.g. a prompt)
        if rest and time.monotonic() - self.shell_last > 2:
            text, rest = (text + "\n" + rest) if text else rest, ""
        if not text:
            return
        self.shell_buf = rest
        ch = self.channel(self.cfg.shell_channel, "shell")
        if not ch:
            return
        # one embed per finished command: output + "exit code · folder" footer
        embeds, cur = [], []

        def close(code=None, cwd=None):
            if not cur and code is None:
                return
            for part in chunk_lines(cur or ["(no output)"], EMBED_TEXT_LIMIT - 20)[-3:]:
                e = discord.Embed(description="```\n%s\n```" % part,
                                  color=SLATE if code is None else GREEN if code == "0" else RED)
                embeds.append(e)
            if code is not None:
                embeds[-1].set_footer(text="%s exit %s  ·  %s" % ("✔" if code == "0" else "✖", code, cwd))
            cur.clear()

        for line in text.split("\n"):
            if line.startswith(SHELL_MARK):
                parts = line.split(" ", 2)
                close(parts[1] if len(parts) > 1 else "?", parts[2] if len(parts) > 2 else "")
            else:
                cur.append(console_safe(line, 1000))
        close()
        await send_embeds(ch, embeds[-10:])

    # ---- status line in the member list ("Playing …" / custom status)
    STATUS_BY_STATE = {
        "offline": ("\U0001F534 Server offline", "dnd"),
        "starting": ("\U0001F7E1 Server is starting…", "idle"),
        "stuck": ("\U0001F534 Server stuck while starting · admins are on it", "dnd"),
        "repairing": ("\U0001F6E0 Repairing the world…", "idle"),
        "updating": ("\u2B07 Updating the game…", "idle"),
    }

    async def status_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(20)          # let the first stats poll finish
        while not self.is_closed():
            try:
                await self.refresh_status()
            except Exception:
                log.debug("status update failed", exc_info=True)
            await asyncio.sleep(30)

    def status_candidates(self):
        """Short plain-text facts and stats for the status line (max 128 characters each)."""
        props = xml_props(find_server_config(self.cfg))
        out = []
        total, _ = parse_players(self._lp_cache) if self._lp_cache else (0, [])
        if total:
            out.append("\U0001F465 %d/%s survivors online right now" % (total, props.get("ServerMaxPlayerCount", "?")))
        day, clock = self._game_time
        if day:
            freq = int(props.get("BloodMoonFrequency") or 7) or 7
            left = (freq - day % freq) % freq
            out.append("\U0001F315 Blood moon TONIGHT · day %d" % day if left == 0 else
                       "\U0001F4C5 Day %d · blood moon in %d day%s" % (day, left, "" if left == 1 else "s"))
        if self.cfg.server_address:
            out.append("\U0001F310 Join us: %s" % self.cfg.server_address)
        if self.watch.ready_at and self.server_state() == "ready":
            up = time.time() - self.watch.ready_at
            if up > 3600:
                out.append("\u23F1 Online for %s without a break" % ago(up))
        players = self.stats.data.get("players", {}).values()
        kills = sum(p.get("zombies", 0) for p in players)
        if kills:
            out.append("\U0001F9DF %s zombies killed on this server so far" % format(kills, ","))
        played = sum(p.get("time", 0) for p in players)
        if played > 3600:
            out.append("\u231B %s survived here in total" % ago(played))
        deaths = sum(p.get("deaths", 0) for p in players)
        if deaths:
            out.append("\u26B0 %s deaths on this server. Respect the dead." % format(deaths, ","))
        for f in server_facts(props, self.stats):
            out.append(re.sub(r"\*\*|\\", "", f))
        return [t[:128] for t in out if t]

    def pick_status_fact(self):
        cands = self.status_candidates()
        if not cands:
            return "\U0001F9DF 7 Days to Die · /%s" % self.cfg.help_command
        fresh = [t for t in cands if t.split(" ")[0] not in self._status_recent] or cands
        text = random.choice(fresh)
        self._status_recent.append(text.split(" ")[0])   # don't repeat the same kind of fact soon
        return text

    async def refresh_status(self):
        if not self.is_ready():
            return
        if not self.cfg.status_facts:
            if self._status_shown is not None:
                self._status_shown = None
                await self.change_presence(status=discord.Status.online, activity=None)
            return
        state = self.server_state()
        if state == "ready":
            if (self._status_state != "ready" or not self._status_text
                    or time.time() - self._status_at >= self.cfg.status_minutes * 60):
                self._status_text, self._status_at = self.pick_status_fact(), time.time()
            text, status = self._status_text, "online"
        else:
            text, status = self.STATUS_BY_STATE.get(state, ("\u2754 Server status unknown", "idle"))
        self._status_state = state
        if (text, status) != self._status_shown:
            await self.change_presence(status=discord.Status(status), activity=discord.CustomActivity(name=text))
            self._status_shown = (text, status)

    # ---- game updates
    def updates_configured(self):
        c = self.cfg
        return bool(c.update_cmd or (c.steamcmd and c.server_dir))

    async def check_for_update(self):
        """-> (installed, latest, branch); latest None = couldn't ask Steam"""
        installed, branch = read_manifest(self.cfg.server_dir)
        branch = self.cfg.steam_branch or branch
        async with self.steam_lock:
            latest = await latest_build(self.cfg, branch)
        return installed, latest, branch

    async def update_check_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(180)
        while not self.is_closed():
            hours = self.cfg.update_check_hours
            if hours > 0 and self.cfg.steamcmd and self.cfg.server_dir and not self.updating:
                try:
                    installed, latest, branch = await self.check_for_update()
                    if latest and installed and int(latest) > int(installed) and latest != self._notified_build:
                        self._notified_build = latest
                        ch = self.channel(self.cfg.console_channel, "console")
                        if ch:
                            await ch.send(embed=embed(
                                "\U0001F195 Game update available",
                                "A new version of 7 Days to Die is out (branch `%s`).\n"
                                "Installed build **%s** → new build **%s**\n\n"
                                "Run `/%s update` to install it." % (branch, installed, latest, self.cfg.command_name),
                                TEAL))
                except Exception:
                    log.warning("Update check failed", exc_info=True)
            await asyncio.sleep(max(hours, 0.5) * 3600)

    async def game_version(self):
        if not self.telnet.connected:
            return None
        for line in await self.telnet.run_command("version", quiet=True):
            m = VERSION_RE.search(line)
            if m:
                return m.group(1)
        return None

    async def shut_down_for_update(self, warning, report):
        """Warn players, save, stop the server. Returns an error text or None."""
        players = [n for _, n in await self.online_players(max_age=0)]
        if players and warning > 0:
            steps = [s for s in (300, 120, 60, 30, 10) if s <= warning]
            if warning not in steps:
                steps.insert(0, warning)
            for i, left in enumerate(steps):
                txt = "%d minute(s)" % (left // 60) if left >= 60 else "%d seconds" % left
                await report(embed("⏳ Updating soon", "Players online: %s\nWarning them: server update in **%s**." % (
                    esc(", ".join(players)), txt), YELLOW))
                try:
                    await self.telnet.send('say "[ffaa00]Server update in %s. The server will restart, find a safe spot![-]"' % txt)
                except Exception:
                    pass
                await asyncio.sleep(left - (steps[i + 1] if i + 1 < len(steps) else 0))
        await report(embed("\U0001F4BE Saving and stopping the server…", None, YELLOW))
        if self.telnet.connected:
            try:
                await self.telnet.run_command("saveworld", timeout=15)
            except Exception:
                pass
        if self.cfg.stop_cmd:
            await run_shell(self.cfg.stop_cmd)
        elif self.telnet.connected:
            try:
                await self.telnet.send("shutdown")
            except Exception:
                pass
        for _ in range(240):  # up to 4 minutes for the process to really exit
            if not self.telnet.connected and not game_process_running():
                return None
            await asyncio.sleep(1)
        return "The server didn't stop within 4 minutes, so I didn't touch the game files."

    async def backup_before_update(self, report):
        save = find_save_dir(self.cfg)
        if not save or not self.world_lock.acquire():
            return
        try:
            await report(embed("\U0001F4BE World backup before the update…", None, YELLOW))
            await make_backup(self.cfg, save, "before-update")
        except Exception:
            log.warning("World backup before the update failed", exc_info=True)
        finally:
            self.world_lock.release()

    def backup_server_config(self):
        path = self.cfg.server_config_file
        if not path or not os.path.isfile(path):
            return None
        folder = os.path.join(os.path.dirname(os.path.abspath(self.cfg.path)), "backups")
        os.makedirs(folder, exist_ok=True)
        dst = os.path.join(folder, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), os.path.basename(path)))
        shutil.copy2(path, dst)
        for old in sorted(os.listdir(folder))[:-15]:  # keep the last 15
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        return dst

    def restore_server_config(self, backup):
        """Steam may replace serverconfig.xml with the default one: put the user's version back."""
        path = self.cfg.server_config_file
        if not backup:
            return False
        try:
            with open(backup, "rb") as a:
                mine = a.read()
            try:
                with open(path, "rb") as b:
                    if b.read() == mine:
                        return False
            except OSError:
                pass
            with open(path, "wb") as b:
                b.write(mine)
            try:
                pw = pwd.getpwnam(self.cfg.game_user)
                os.chown(path, pw.pw_uid, pw.pw_gid)
            except (KeyError, OSError):
                pass
            return True
        except OSError:
            log.exception("Could not restore %s", path)
            return False

    async def run_update(self, report, warning=60, force=False, by_text=""):
        """The whole update. `report(embed)` shows progress (edits one Discord message)."""
        c = self.cfg
        was_running = self.telnet.connected or game_process_running()
        old_version = await self.game_version()

        # LinuxGSM (or another tool) knows how to update by itself
        if c.update_cmd:
            if was_running:
                err = await self.shut_down_for_update(warning, report)
                if err:
                    return embed("⚠️ Update cancelled", err, RED, footer=by_text)
            await report(embed("⬇ Updating…", "Running `%s`" % c.update_cmd, YELLOW))
            rc, out = await run_shell(c.update_cmd, timeout=3600)
            lines = out.splitlines()[-15:]
            started = None
            if was_running and c.start_cmd and not self.telnet.connected:
                await run_shell(c.start_cmd)
                started = "The server is starting again (1-3 minutes)."
            return embed("✅ Update finished" if rc == 0 else "⚠️ Update failed",
                         started, GREEN if rc == 0 else RED, output=lines, footer=by_text)

        await report(embed("\U0001F50D Checking for updates…", "Asking Steam for the newest version.", BLURPLE))
        installed, latest, branch = await self.check_for_update()
        if latest and installed and latest == installed and not force:
            return embed("✅ Already up to date", "Build **%s** (branch `%s`)%s\nNothing to do." % (
                installed, branch, "\nVersion: **%s**" % old_version if old_version else ""), GREEN, footer=by_text)

        if was_running:
            err = await self.shut_down_for_update(warning, report)
            if err:
                return embed("⚠️ Update cancelled", err, RED, footer=by_text)

        backup = self.backup_server_config()
        await self.backup_before_update(report)
        args = [c.steamcmd, "+force_install_dir", c.server_dir, "+login", "anonymous", "+app_update", APP_ID]
        if branch and branch != "public":
            args += ["-beta", branch]
        if force:
            args.append("validate")
        args.append("+quit")

        state = {"last": 0.0}
        loop = asyncio.get_running_loop()

        def on_line(line):
            m = PROGRESS_RE.search(line)
            if not m:
                return
            pct, done, total = float(m.group(2)), int(m.group(3)), int(m.group(4))
            what = m.group(1).strip()
            text = "`%s` %5.1f%%\n%s%s" % (progress_bar(pct), pct, what.capitalize(),
                                          "  ·  %s / %s" % (human_size(done), human_size(total)) if total else "")
            if time.monotonic() - state["last"] > 4:  # Discord rate limits: edit at most every 4 s
                state["last"] = time.monotonic()
                loop.create_task(report(embed("⬇ Downloading update…", text, BLURPLE,
                                              footer="branch %s · this can take a while" % branch)))

        await report(embed("⬇ Downloading update…", "Starting SteamCMD (the first run can take a minute)…", BLURPLE))
        async with self.steam_lock:
            rc, lines = await stream_process(as_game_user(c, args), on_line, timeout=3600)
        ok = any("Success! App '%s'" % APP_ID in l for l in lines)
        restored = self.restore_server_config(backup)
        new_build, _ = read_manifest(c.server_dir)
        if not ok:
            hint = ""
            joined = " ".join(lines).lower()
            if "0x202" in joined or "disk" in joined:
                hint = "\n\U0001F4A1 Probably not enough disk space in the container."
            elif "0x6" in joined or "timeout" in joined or "network" in joined:
                hint = "\n\U0001F4A1 Looks like a network problem. Try again in a few minutes."
            if was_running and c.start_cmd:
                await run_shell(c.start_cmd)
                hint += "\nStarted the server again on the old version."
            return embed("⚠️ Update failed", "SteamCMD didn't finish the update.%s" % hint, RED,
                         output=lines[-12:], footer=by_text)

        details = "Build **%s** → **%s** (branch `%s`)" % (installed or "?", new_build or latest or "?", branch)
        if restored:
            details += "\n\U0001F6E1 Steam replaced your server config. I put your own settings back."
        if backup:
            details += "\n\U0001F4BE Config backup: `%s`" % backup
        if was_running:
            if c.start_cmd:
                await run_shell(c.start_cmd)
                details += "\n\n▶ The server is starting again. It needs 1-3 minutes; the console channel says when it's online."
            else:
                details += "\n\n⚠️ Start the server yourself (starting from Discord isn't set up)."
        chat = self.channel(c.chat_channel, "chat")
        if chat:
            try:
                await chat.send(embed=embed("\U0001F195 Server updated", "The server was updated to the newest version "
                                            "of 7 Days to Die%s." % (" and is starting again" if was_running else ""), TEAL))
            except discord.HTTPException:
                pass
        return embed("✅ Update installed", details, GREEN, footer=by_text)

    # ---- bot self-update
    async def report_self_update(self):
        """Runs at start: say whether a self-update worked, and tell self-update.sh we're up."""
        if getattr(self, "_reported_self_update", False):
            return
        self._reported_self_update = True
        try:
            write_small(os.path.join(APP_DIR, ".ready"), BOT_VERSION)
        except OSError:
            log.warning("Could not write the .ready file", exc_info=True)
        pending = read_small(os.path.join(UPD_DIR, "pending"))
        if not pending:
            return
        version, _, cid = pending.partition(" ")
        result = read_small(os.path.join(UPD_DIR, "result"))
        if version == BOT_VERSION:
            e = ok_embed("Bot updated to v%s" % BOT_VERSION, "The update was installed and the bot restarted. "
                         "`/%s` shows all commands." % self.cfg.help_command)
        elif result.startswith("rolled-back"):
            e = embed("⚠️ Bot update failed", "v%s did not start, so v%s was put back. Nothing else changed; "
                      "I won't try v%s again automatically.\n```%s```" % (
                          version, BOT_VERSION, version, result[:500]), RED)
        else:
            return      # update still running (installer restarted us); wait for the next start
        for f in ("pending", "result"):
            try:
                os.remove(os.path.join(UPD_DIR, f))
            except OSError:
                pass
        ch = self.get_channel(int(cid)) if cid.isdigit() else None
        ch = ch or self.channel(self.cfg.console_channel, "console")
        if ch:
            try:
                await ch.send(embed=e)
            except discord.HTTPException:
                log.warning("Could not post the update result", exc_info=True)

    async def check_bot_update(self):
        """-> (latest version or None, what changed)"""
        base = self.cfg.update_url
        latest = (await http_get(base + "/version.txt")).strip()
        if not re.fullmatch(r"\d+(\.\d+)+", latest):
            raise ValueError("version.txt doesn't contain a version number")
        notes = ""
        if version_tuple(latest) > version_tuple(BOT_VERSION):
            try:
                notes = changes_since(await http_get(base + "/CHANGELOG.md"), BOT_VERSION)
            except Exception:
                pass
        return latest, notes

    async def install_bot_update(self, version, channel_id=0, script=None):
        """Download (or take) the new installer and run it outside this service (it restarts the bot)."""
        if self.bot_updating:
            raise RuntimeError("a bot update is already running")
        self.bot_updating = True
        try:
            if script is None:
                script = await http_get(self.cfg.update_url + "/install.sh", timeout=120)
            if not script.startswith("#!") or ("__7DTD_" + "BOT_PY__") not in script \
                    or ('BOT_VERSION = "%s"' % version) not in script:
                raise RuntimeError("the downloaded installer looks incomplete; try again later")
            os.makedirs(UPD_DIR, exist_ok=True)
            path = os.path.join(UPD_DIR, "install.sh")
            with open(path, "w", encoding="utf-8") as f:
                f.write(script)
            os.chmod(path, 0o700)
            helper = os.path.join(APP_DIR, "self-update.sh")
            if not os.path.exists(helper):
                raise RuntimeError("self-update.sh is missing; run the installer once by hand")
            write_small(os.path.join(UPD_DIR, "pending"), "%s %d" % (version, channel_id or 0))
            try:
                os.remove(os.path.join(UPD_DIR, "result"))
            except OSError:
                pass
            args = ["/bin/bash", helper, path, version]
            if shutil.which("systemd-run") and os.path.isdir("/run/systemd/system"):
                # its own unit: restarting this service must not kill the update
                args = ["systemd-run", "--quiet", "--collect", "--unit",
                        "7dtd-discord-update-%d" % int(time.time())] + args
            log.info("Installing bot update %s: %s", version, " ".join(args))
            proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE, start_new_session=True)
            if args[0] == "systemd-run":
                _, err = await proc.communicate()
                if proc.returncode:
                    raise RuntimeError("systemd-run failed: %s" % err.decode(errors="replace").strip()[:300])
        except Exception:
            self.bot_updating = False
            raise

    async def bot_update_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(300)
        while not self.is_closed():
            hours = self.cfg.bot_update_check_hours
            if hours > 0 and self.cfg.update_url and not self.bot_updating:
                try:
                    latest, notes = await self.check_bot_update()
                    failed = read_small(os.path.join(UPD_DIR, "failed-version"))
                    if version_tuple(latest) > version_tuple(BOT_VERSION) and latest != failed \
                            and latest != self._notified_bot:
                        self._notified_bot = latest
                        ch = self.channel(self.cfg.console_channel, "console")
                        auto = self.cfg.auto_update_bot and not self.updating
                        if ch:
                            await ch.send(embed=embed(
                                "\U0001F916 Bot update v%s %s" % (latest, "— installing" if auto else "available"),
                                "%s\n\n%s" % (notes or "*(no notes)*",
                                              "The bot restarts in a moment." if auto else
                                              "Run `/%s update` to install it." % self.cfg.bot_command),
                                TEAL, footer="installed: v%s" % BOT_VERSION))
                        if auto:
                            await self.install_bot_update(latest, ch.id if ch else 0)
                except Exception:
                    log.warning("Bot update check failed", exc_info=True)
            await asyncio.sleep(max(hours, 0.5) * 3600)

    # ---- world: startup watch, backups, repair, info display
    def world_init(self):
        self.watch = StartupWatch(self.on_watch_event)
        self.gamelog = GameLog(self.cfg)
        self.stats = Stats(os.path.join(APP_DIR, "stats.json"))
        self.world_lock = RepairLock()
        self.repairing = False
        self.backing_up = False
        self.players_since_backup = True
        self._auto_repair_at = 0.0
        self._disk_warned_at = 0.0
        self._stuck_alerted = None
        self._lp_cache = []
        self._game_time = (None, None)
        self._version = None
        self._version_at = 0.0

    def watch_active(self):
        return self.gamelog.path is not None

    def ctl(self):
        return GameControl(self.cfg, self.telnet)

    def server_state(self):
        if self.repairing:
            return "repairing"
        if self.updating:
            return "updating"
        if self.watch_active() and self.watch.state != "unknown":
            return self.watch.state
        return "ready" if self.telnet.connected else "offline"

    async def post_console(self, e):
        ch = self.channel(self.cfg.console_channel, "console")
        if ch:
            try:
                return await ch.send(embed=e)
            except discord.HTTPException:
                log.warning("Could not post to the console channel", exc_info=True)
        return None

    async def log_loop(self):
        await self.wait_until_ready()
        loop = asyncio.get_running_loop()
        started = time.time() - 5
        while not self.is_closed():
            try:
                lines, replay = await loop.run_in_executor(None, self.gamelog.read_new)
                live = not replay
                for line in lines:
                    m = LOGLINE_RE.match(line)
                    if replay and m:
                        live = ts_to_epoch(m.group(1)) >= started   # written after the bot started: news
                    self.watch.feed(line, live=live)
                if replay:
                    log.info("Game log %s: server is %s", self.gamelog.path, self.watch.state)
                    if not game_process_running():
                        self.watch.state = "offline"
                    elif self.watch.state == "stuck":
                        info = {"why": "region", "files": list(self.watch.region_errors)} if self.watch.region_errors \
                            else {"why": "kicks"}
                        self.on_watch_event("stuck", info, True)
            except Exception:
                log.warning("Reading the game log failed", exc_info=True)
            await asyncio.sleep(2)

    def on_watch_event(self, kind, info, live):
        if live and self.is_ready():
            asyncio.get_running_loop().create_task(self.handle_watch_event(kind, info))

    async def handle_watch_event(self, kind, info):
        N = self.cfg.command_name
        if kind == "starting":
            self.notes.append(embed("\U0001F7E1 Server is starting…", "Loading the world. I'll tell you when players can join.",
                                    YELLOW))
        elif kind == "ready":
            self.notes.append(embed("\U0001F7E2 Server is ready", "The world is loaded (took %s). Players can join." % ago(
                info.get("took", 0)), GREEN))
            chat = self.channel(self.cfg.chat_channel, "chat")
            if chat and not self.repairing:
                addr = self.cfg.server_address
                port = xml_props(find_server_config(self.cfg)).get("ServerPort", "26900")
                try:
                    await chat.send(embed=embed("✅ The server is online!", "Come and play%s" % (
                        ": `%s` port `%s`" % (addr, port) if addr else "."), GREEN))
                except discord.HTTPException:
                    pass
            await self.refresh_info()
        elif kind == "slow":
            self.notes.append(embed("\U0001F7E1 Still starting…", "The server has been loading for %d minutes. That's normal "
                                    "while a new world is being generated. Otherwise try `/%s diagnose`." % (
                                        info["minutes"], N), YELLOW))
        elif kind == "stuck":
            key = (self.watch.runs, tuple(info.get("files", ())))
            if self._stuck_alerted == key or self.repairing:
                return
            self._stuck_alerted = key
            if info["why"] == "region":
                text = ("The server got **stuck while loading the world** because of damaged world file(s):\n%s\n\n"
                        "Until this is fixed, players are kicked with *\"Server is still initializing\"*." % "\n".join(
                            "• `%s`" % os.path.basename(f) for f in info["files"]))
            else:
                text = ("The server started a while ago but is still turning players away with *\"Server is still "
                        "initializing\"*, so it's stuck while loading.")
            auto = self.cfg.auto_repair and info["why"] == "region" and not self.updating \
                and time.time() - self._auto_repair_at > 3600
            text += "\n\n" + ("\U0001F6E0 Trying to fix it automatically from the backups…" if auto else
                              "Run `/%s repair` to fix it." % N)
            await self.post_console(embed("\U0001F534 Server stuck while starting", text, RED))
            await self.refresh_info()
            if auto:
                self._auto_repair_at = time.time()
                msg = await self.post_console(embed("\U0001F6E0 Automatic repair…", None, ORANGE))

                async def progress(t):
                    if msg:
                        try:
                            await msg.edit(embed=embed("\U0001F6E0 Automatic repair…", t, ORANGE))
                        except discord.HTTPException:
                            pass
                result = await self.run_repair(progress, only_restorable=True, by_text="automatic repair")
                if msg:
                    await msg.edit(embed=result)
                else:
                    await self.post_console(result)
            elif self.cfg.anthropic_key and self.cfg.ai_auto_diagnose:
                await self.post_console(await self.claude_embed())

    async def run_repair(self, progress, allow_reset=False, only_restorable=False, by_text=""):
        N = self.cfg.command_name
        if self.updating:
            return err_embed("A game update is running. Try again when it's done.", "Busy")
        if not self.world_lock.acquire():
            return err_embed("A repair, restore or backup is already running.", "Busy")
        self.repairing = True
        log.info("World repair started (%s)", by_text)
        try:
            async def pump():
                await asyncio.sleep(0)      # log_loop feeds the watch
            rep = await repair_world(self.cfg, self.ctl(), self.watch, pump, progress, allow_reset, only_restorable)
        except Exception as ex:
            log.exception("Repair failed")
            rep = {"error": "Something went wrong: `%s`" % ex}
        finally:
            self.repairing = False
            self.world_lock.release()
        title, text, colour = repair_summary(rep, N)
        if rep.get("result") == "needs_ok" and only_restorable:
            title = "✋ Can't fix it automatically"
        await self.refresh_info()
        return embed(title, text, colour, footer=by_text or None)

    async def run_restore(self, backup, progress, by_text="", only_damaged=False, allow_reset=False):
        if self.updating:
            return err_embed("A game update is running. Try again when it's done.", "Busy")
        if not self.world_lock.acquire():
            return err_embed("A repair, restore or backup is already running.", "Busy")
        self.repairing = True
        try:
            async def pump():
                await asyncio.sleep(0)
            rep = await restore_world(self.cfg, self.ctl(), self.watch, pump, progress, backup,
                                      only_damaged=only_damaged, allow_reset=allow_reset)
            title, text, colour = restore_summary(rep, self.cfg.command_name)
            return embed(title, text[:EMBED_TEXT_LIMIT], colour, footer=by_text or None)
        except Exception as ex:
            log.exception("Restore failed")
            return embed("\u26A0\uFE0F Restore failed", "Something went wrong: `%s`" % ex, RED, footer=by_text or None)
        finally:
            self.repairing = False
            self.world_lock.release()
            await self.refresh_info()

    async def run_backup(self, tag="", by_text=""):
        save = find_save_dir(self.cfg)
        if not save:
            raise RuntimeError("Couldn't find the world's save folder. Set SAVE_DIR= in config.env.")
        if not self.world_lock.acquire():
            raise RuntimeError("a repair, restore or backup is already running")
        self.backing_up = True
        try:
            if self.telnet.connected and self.watch.state in ("ready", "unknown"):
                try:
                    await self.telnet.run_command("saveworld", timeout=30, quiet=True)
                    await asyncio.sleep(3)
                except Exception:
                    pass
            b = await make_backup(self.cfg, save, tag)
            self.players_since_backup = bool(self.stats.online)
            self.last_backup_error = None
        finally:
            self.backing_up = False
            self.world_lock.release()
        log.info("World backup %s (%s)", b["name"], human_size(b["size"]))
        asyncio.get_running_loop().create_task(self.publish_backup(b, by_text))
        return b

    async def publish_backup(self, b, by_text=""):
        ch = self.channel(self.cfg.backup_channel, "backups")
        if not ch:
            return
        n = len(list_backups(self.cfg))
        text = "Size **%s** · %d backup(s) kept on the server" % (human_size(b["size"]), n)
        if b["damaged"]:
            text += "\n⚠️ Damaged files in this backup (not used for repairs): %s" % ", ".join(
                "`%s`" % d for d in b["damaged"])
        limit = getattr(getattr(ch, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024
        part = max(limit - 512 * 1024, 1024 * 1024)
        parts = -(-b["size"] // part)
        upload = self.cfg.backup_upload and parts <= self.cfg.backup_upload_max_parts
        if self.cfg.backup_upload and not upload:
            text += ("\n\U0001F4E6 Too big to upload here (%d files of %s; the limit is %d). It's kept on the server."
                     % (parts, human_size(part), self.cfg.backup_upload_max_parts))
        elif upload and parts > 1:
            text += "\n\U0001F4E6 Uploaded in %d parts. To use it: download all parts and join them (`cat %s.part* > %s`)." % (
                parts, b["name"], b["name"])
        try:
            await ch.send(embed=embed("\U0001F4BE World backup", "`%s`\n%s" % (b["name"], text), TEAL,
                                      footer=by_text or "automatic backup"))
            if upload:
                for i, data in split_file(b["path"], part):
                    fname = b["name"] if parts == 1 else "%s.part%d" % (b["name"], i)
                    await ch.send(file=discord.File(io.BytesIO(data), filename=fname))
        except discord.HTTPException as ex:
            log.warning("Backup upload failed: %s", ex)
            try:
                await ch.send(embed=err_embed("Uploading the backup failed (%s). It's still kept on the server." % ex,
                                              "Upload failed"))
            except discord.HTTPException:
                pass

    async def health_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(60)
        while not self.is_closed():
            try:
                if self.watch_active() and self.watch.state in ("starting", "ready", "stuck") \
                        and not game_process_running():
                    self.watch.state = "offline"
                self.watch.check_slow(self.cfg.startup_warn_minutes)
                await self.check_disk()
                await self.maybe_backup()
            except Exception:
                log.warning("Health check failed", exc_info=True)
            await asyncio.sleep(60)

    async def check_disk(self):
        path = find_save_dir(self.cfg) or self.cfg.server_dir or "/"
        try:
            du = shutil.disk_usage(path)
        except OSError:
            return
        used = 100.0 * (du.total - du.free) / du.total
        if used >= self.cfg.disk_warn_percent and time.time() - self._disk_warned_at > 12 * 3600:
            self._disk_warned_at = time.time()
            await self.post_console(embed("\U0001F4BD Disk almost full", (
                "The game's disk is **%.0f%%** full (%s free).\nA full disk can damage the world while it saves. "
                "Make the container's disk bigger: Proxmox → the container → Resources → Root Disk → Volume Action → "
                "Resize.") % (used, human_size(du.free)), ORANGE))

    async def maybe_backup(self):
        c = self.cfg
        if c.backup_hours <= 0 or self.repairing or self.updating or self.backing_up:
            return
        if self.server_state() not in ("ready", "offline") or not find_save_dir(c):
            return
        plain = [b for b in list_backups(c) if not b["tag"]]
        last = plain[0]["time"] if plain else 0
        age = time.time() - last
        if age < c.backup_hours * 3600:
            return
        if self.cfg.backup_only_when_played and last and not self.players_since_backup and age < 24 * 3600:
            return      # nobody played since the last one: nothing changed
        try:
            await self.run_backup(by_text="automatic backup")
        except Exception as ex:
            if str(ex) != self.last_backup_error:
                self.last_backup_error = str(ex)
                await self.post_console(err_embed("The automatic world backup failed: `%s`" % ex, "Backup failed"))

    async def info_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(15)
        while not self.is_closed():
            try:
                await self.poll_stats()
                await self.refresh_info()
            except Exception:
                log.warning("Info display update failed", exc_info=True)
            await asyncio.sleep(60)

    async def poll_stats(self):
        if not self.telnet.connected or self.server_state() != "ready":
            self._lp_cache = []
            return
        self._lp_cache = await self.telnet.run_command("lp", quiet=True)
        self._game_time = parse_time(await self.telnet.run_command("gettime", quiet=True))
        if self.stats.update(self._lp_cache, self._game_time[0]):
            self.players_since_backup = True
        if time.time() - self._version_at > 1800:
            self._version_at = time.time()
            self._version = await self.game_version()

    def build_info_embed(self):
        c = self.cfg
        props = xml_props(find_server_config(c))
        state = self.server_state()
        label, colour = {
            "ready": ("\U0001F7E2 Online", GREEN), "starting": ("\U0001F7E1 Starting…", YELLOW),
            "stuck": ("\U0001F534 Stuck while starting", RED), "offline": ("⚫ Offline", SLATE),
            "repairing": ("\U0001F6E0 Being repaired", ORANGE), "updating": ("⬇ Updating", BLURPLE),
        }.get(state, ("❔ Unknown", SLATE))
        name = re.sub(r"\[[0-9a-fA-F]{6}\]|\[-\]", "", props.get("ServerName") or "7 Days to Die server")
        desc = re.sub(r"\[[0-9a-fA-F]{6}\]|\[-\]", "", props.get("ServerDescription") or "")
        e = discord.Embed(title="\U0001F9DF " + name[:240], description=esc(desc)[:500] or None, color=colour)
        e.add_field(name="Status", value=label)
        e.add_field(name="\U0001F310 Address", value="`%s`" % c.server_address if c.server_address else "*not set*")
        e.add_field(name="\U0001F50C Port", value="`%s`" % props.get("ServerPort", "26900"))
        if c.show_password:
            pw = props.get("ServerPassword", "")
            e.add_field(name="\U0001F511 Password", value="`%s`" % pw if pw else "none")
        total, names = parse_players(self._lp_cache) if self._lp_cache else (0, [])
        e.add_field(name="\U0001F465 Players", value="%d / %s%s" % (
            total, props.get("ServerMaxPlayerCount", "?"), ("\n" + esc(", ".join(names))[:300]) if names else ""))
        day, clock = self._game_time
        if day and state == "ready":
            freq = int(props.get("BloodMoonFrequency") or 7) or 7
            left = (freq - day % freq) % freq
            e.add_field(name="\U0001F4C5 Day %d · %s" % (day, clock),
                        value="\U0001F315 Blood moon **tonight!**" if left == 0 else "\U0001F315 Blood moon in %d day%s" % (
                            left, "" if left == 1 else "s"))
        if state == "ready" and self.watch.ready_at:
            e.add_field(name="⏱ Up for", value=ago(time.time() - self.watch.ready_at))
        world = props.get("GameWorld")
        if world:
            e.add_field(name="\U0001F5FA World", value="%s%s" % (esc(world), " · difficulty %s" % props["GameDifficulty"]
                                                                if props.get("GameDifficulty") else ""))
        backups = list_backups(c)
        if backups:
            e.add_field(name="\U0001F4BE Last backup", value="%s ago" % ago(time.time() - backups[0]["time"]))
        if self._version:
            e.add_field(name="\U0001F3F7 Version", value=esc(self._version))
        top = self.stats.top("zombies", 3)
        if top:
            medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
            e.add_field(name="\U0001F3C6 Top zombie slayers", inline=False, value="\n".join(
                "%s **%s** · %d kills" % (medals[i], esc(p["name"]), p["zombies"]) for i, p in enumerate(top)))
        facts = server_facts(props, self.stats)
        if facts:
            e.add_field(name="\U0001F4A1 Did you know?", inline=False, value=facts[int(time.time() // 300) % len(facts)])
        e.set_footer(text="Updates every minute · bot v%s" % BOT_VERSION)
        e.timestamp = discord.utils.utcnow()
        return e

    async def refresh_info(self):
        c = self.cfg
        if not c.info_channel:
            return
        ch = self.get_channel(c.info_channel)
        if ch is None:
            return
        e = self.build_info_embed()
        if c.info_message:
            try:
                await ch.get_partial_message(c.info_message).edit(embed=e)
                return
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.warning("Could not update the info display", exc_info=True)
                return
        msg = await ch.send(embed=e)
        c.info_message = msg.id
        c.save("INFO_MESSAGE_ID", msg.id)

    async def claude_embed(self, question=""):
        report = await asyncio.get_running_loop().run_in_executor(
            None, diagnosis_report, self.cfg, self.watch, self.telnet.connected)
        if not self.cfg.anthropic_key:
            return embed("\U0001FA7A Server check", "Add `ANTHROPIC_API_KEY` to the settings to also get Claude's "
                         "explanation (see the guide).", BLURPLE, output=report.splitlines()[-25:])
        title, text = await ask_claude(self.cfg, report, question)
        return embed(title, text[:EMBED_TEXT_LIMIT], TEAL,
                     footer="Claude can make mistakes · logs are sent without IPs, player IDs or passwords")

    # ---- game info helpers
    async def online_players(self, max_age=8):
        if time.monotonic() - self._players_at < max_age:
            return self._players
        if not self.telnet.connected:
            return []
        self._players = parse_player_list(await self.telnet.run_command("lp", quiet=True))
        self._players_at = time.monotonic()
        return self._players

    async def resolve_player(self, text):
        """Name typed/picked in Discord -> (id-or-name to use in a console command, display name)"""
        for pid, name in await self.online_players(max_age=0):
            if name.lower() == text.lower() or pid == text:
                return pid, name
        return quote(text), text

    async def creatures(self):
        """{name: id-or-name} from the server's 'se' list, falling back to a built-in list."""
        if self._creatures is None and self.telnet.connected:
            found = {}
            for line in await self.telnet.run_command("se", quiet=True):
                m = ENTITY_RE.match(line)
                if m and m.group(2).startswith(("zombie", "animal")):
                    found[m.group(2)] = m.group(1)
            self._creatures = found or {n: n for n in DEFAULT_CREATURES}
        return self._creatures or {n: n for n in DEFAULT_CREATURES}

    def cooldown(self, key, seconds):
        """True if still cooling down; otherwise starts the cooldown."""
        now = time.monotonic()
        if now - self._cooldowns.get(key, 0) < seconds:
            return True
        self._cooldowns[key] = now
        return False

    # ---- discord -> game / shell
    async def on_message(self, message):
        if message.author.bot or message.webhook_id:
            return
        cid = message.channel.id
        if cid == self.cfg.shell_channel:
            await self.handle_shell_input(message)
        elif cid == self.cfg.console_channel:
            await self.handle_console_input(message)
        elif cid == self.cfg.chat_channel:
            await self.handle_chat_input(message)

    async def handle_console_input(self, message):
        if not self.is_admin(message.author):
            await message.add_reaction("⛔")
            return
        commands = [l.strip() for l in message.content.splitlines() if l.strip()]
        if not commands:
            return
        try:
            for cmd in commands:
                log.info("Console command from %s: %s", message.author, cmd)
                await self.telnet.send(cmd)
            await message.add_reaction("✅")
        except (ConnectionError, OSError):
            await message.add_reaction("❌")
            await message.reply(embed=err_embed("The game server console is not connected right now.", "Server offline"))

    async def handle_chat_input(self, message):
        text = " ".join(message.clean_content.split())
        if message.attachments:
            text = (text + " [attachment]").strip()
        if not text:
            return
        line = self.cfg.chat_format.replace("{name}", message.author.display_name).replace("{message}", text)
        line = line.replace('"', "''")[:400]
        try:
            await self.telnet.send('say "%s"' % line)
        except (ConnectionError, OSError):
            await message.add_reaction("❌")

    async def handle_shell_input(self, message):
        if not self.can_shell(message.author):
            await message.add_reaction("⛔")
            return
        text = message.content.strip()
        m = re.match(r"^```[\w-]*\n?(.*?)\n?```$", text, re.S)
        if m:
            text = m.group(1)
        if not text.strip():
            return
        word = text.strip().lower()
        if word in ("^c", "!ctrlc", "!stop", "ctrl+c"):
            n = self.shell.signal_running(signal.SIGINT)
            await message.reply(embed=info_embed("⏹ Ctrl+C", "Stopped %d running process(es)." % n if n else "Nothing is running."))
            return
        if word == "!kill":
            n = self.shell.signal_running(signal.SIGKILL)
            await message.reply(embed=info_embed("☠ Kill", "Killed %d running process(es)." % n if n else "Nothing is running."))
            return
        if word == "!reset":
            self.shell.reset()
            await message.reply(embed=info_embed("\U0001F504 Shell reset", "Your next message starts a fresh shell."))
            return
        if word in ("!help", "help"):
            await message.reply(embed=shell_help_embed())
            return
        log.info("Shell command from %s: %s", message.author, text)
        await self.shell.run(text)
        await message.add_reaction("✅")


def shell_help_embed():
    return info_embed("\U0001F5A5 Shell channel", (
        "Every message here runs as a command on the server, as **%s**.\n\n"
        "• `cd`, variables etc. are remembered between messages\n"
        "• `^C` stops the running command · `!kill` force-kills it · `!reset` starts a new shell\n"
        "• No full-screen programs (nano, top, htop). Use e.g. `top -bn1`, `tail -n 50 file`, "
        "`apt-get install -y …`\n"
        "• Each result shows **✔ exit 0** (success) or **✖ exit N** and the current folder"
    ) % getpass.getuser())


# --------------------------------------------------------------------------- slash commands


def register_commands(bot):
    group = app_commands.Group(name=bot.cfg.command_name, description="Manage the 7 Days to Die server")
    setup = app_commands.Group(name="setup", description="Set up channels and permissions", parent=group)
    backup = app_commands.Group(name="backup", description="World backups", parent=group)
    botg = app_commands.Group(name=bot.cfg.bot_command, description="Bot settings, permissions and updates")
    bot.tree.add_command(group)
    bot.tree.add_command(botg)
    N = bot.cfg.command_name
    B = bot.cfg.bot_command

    # ---------------- shared helpers
    async def require(inter, check, what="the admin role"):
        if check(inter.user):
            return True
        await inter.response.send_message(embed=err_embed("You need %s to do that." % what, "No permission"),
                                           ephemeral=True)
        return False

    async def require_admin(inter):
        return await require(inter, bot.is_admin)

    async def need_server(inter):
        if bot.telnet.connected:
            return True
        await inter.followup.send(embed=err_embed(
            "The server console is not reachable (is the server offline?).\nStart it with `/%s server start`." % N,
            "Server offline"))
        return False

    async def player_autocomplete(inter, current):
        try:
            players = await asyncio.wait_for(bot.online_players(), 2.5)
        except Exception:
            players = []
        cur = current.lower()
        return [app_commands.Choice(name=n[:100], value=n[:100]) for _, n in players if cur in n.lower()][:25]

    async def creature_autocomplete(inter, current):
        try:
            names = await asyncio.wait_for(bot.creatures(), 2.5)
        except Exception:
            names = {n: n for n in DEFAULT_CREATURES}
        cur = current.lower()
        return [app_commands.Choice(name=n, value=n) for n in sorted(names) if cur in n.lower()][:25]

    async def banned_autocomplete(inter, current):
        choices = []
        try:
            out = await asyncio.wait_for(bot.telnet.run_command("ban list", quiet=True), 2.5)
            for line in out:
                m = BAN_RE.search(line)
                if m:
                    label = "%s (%s)" % (m.group(2), m.group(1)) if m.group(2) else m.group(1)
                    if current.lower() in label.lower():
                        choices.append(app_commands.Choice(name=label[:100], value=m.group(1)))
        except Exception:
            pass
        return choices[:25]

    def by(inter):
        return "by %s" % inter.user.display_name

    # ---------------- help
    # categories: (key, emoji, title, one-line summary, [command paths])
    H = bot.cfg.help_command

    def g(*names):
        return ["%s %s" % (N, x) for x in names]

    def bc(*names):
        return ["%s %s" % (B, x) for x in names]
    HELP_CATEGORIES = [
        ("general", "\U0001F916", "Bot & general", "Help, settings, permissions, shell, bot updates",
         [H] + bc("settings", "status-line", "admin-role", "shell", "shell-user", "update")),
        ("info", "\U0001F4CA", "Server info", "Is it up, who's on and how to join",
         g("status", "players", "info")),
        ("fun", "\U0001F3AE", "Fun", "Chickens, hordes, supply drops and slaps",
         g("slap", "spawn", "horde", "airdrop", "time")),
        ("players", "\U0001F465", "Players & chat", "Kick, ban, announce and console commands",
         g("kick", "ban", "unban", "announce", "cmd")),
        ("server", "\U0001F5A5", "Server control", "Start, stop, restart and update the game",
         g("server", "update")),
        ("fix", "\U0001F6E0", "Fix & backups", "Repair, backups and restoring a good world, Claude's check-up",
         g("repair", "diagnose", "backup now", "backup list", "backup keep", "backup restore")),
        ("setup", "\u2699", "Game server setup", "Console, chat, backups and info channels",
         g("setup console", "setup chat", "setup backups", "setup info")),
    ]
    OWNER_CMDS = set(g("backup restore"))
    EVERYONE_CMDS = {H, "%s settings" % B} | set(g("status", "players", "info", "slap"))
    GAME_CONSOLE = [
        ("saveworld", "save the world right now"),
        ("lp", "list players with position, level and ping"),
        ("say \"hello\"", "message everyone in game"),
        ("gettime · settime 7 8 0", "show / set the time (day 7, 08:00)"),
        ("weather · weather rain 1", "show or change the weather"),
        ("admin add <player> 0", "make someone a game admin"),
        ("teleportplayer <player> <x> <y> <z>", "teleport a player"),
        ("give <player> <item> <count>", "give an item (e.g. `ammo9mmBulletBall 100`)"),
        ("buff <player> <buff>", "add a buff (e.g. `buffDrunkLv3`)"),
        ("killall", "kill all zombies and animals"),
        ("mem", "memory use, FPS, chunks and zombies"),
        ("shutdown", "save and stop the server"),
        ("help", "every console command of the game"),
    ]

    def help_level(path):
        if path in EVERYONE_CMDS:
            return "all"
        if path.startswith(("%s setup " % N, "%s " % B)) or path in OWNER_CMDS:
            return "owner"
        return "all" if path in EVERYONE_CMDS else "admin"

    def help_allowed(user, level):
        return level == "all" or (level == "admin" and bot.is_admin(user)) or bot.is_setup_admin(user)

    def help_commands():
        """{path: (usage, description)} for every command, read from the real commands."""
        out = {}
        for c in bot.tree.walk_commands():
            if isinstance(c, app_commands.Group):
                continue
            path = c.qualified_name
            args = []
            for p in c.parameters:
                if p.choices and len(p.choices) <= 4:
                    word = "|".join(str(ch.value) for ch in p.choices)
                else:
                    word = p.display_name
                args.append(("<%s>" if p.required else "[%s]") % word)
            desc = re.sub(r"\s*\((admin|owner|everyone)[^)]*\)", "", c.description)
            out[path] = (("/%s %s" % (path, " ".join(args))).strip(), desc)
        return out

    def help_role(user):
        return ("server owner \U0001F451" if bot.is_setup_admin(user) else
                "admin \U0001F512" if bot.is_admin(user) else "player")

    def help_overview(user):
        cmds = help_commands()
        e = discord.Embed(
            title="\U0001F916 Help · everything this bot can do",
            description=("General commands start with `/%s`, game server commands with `/%s`.\n"
                         "**Pick a category in the menu below** to see its commands.\n\nYou are: **%s**" % (B, N, help_role(user))),
            color=BLURPLE)
        if bot.cfg.server_address:
            props = xml_props(find_server_config(bot.cfg))
            e.add_field(name="\U0001F310 Join the server", inline=False, value="`%s` · port `%s`%s" % (
                bot.cfg.server_address, props.get("ServerPort", "26900"),
                " · password: `/%s info`" % N if props.get("ServerPassword") else ""))
        for key, emoji, title, summary, paths in HELP_CATEGORIES:
            if key == "info":
                e.add_field(name="\u2501\u2501 \U0001F9DF 7 Days to Die server \u2501\u2501", inline=False,
                            value="Everything for the game server, under `/%s`" % N)
            have = [p for p in paths if p in cmds]
            mine = sum(1 for p in have if help_allowed(user, help_level(p)))
            e.add_field(name="%s %s" % (emoji, title),
                        value="%s\n*%d command%s%s*" % (summary, len(have), "" if len(have) == 1 else "s",
                                                       "" if mine == len(have) else ", %d for you" % mine))
        e.add_field(name="\U0001F4BB Game console", value="Handy game commands for `/%s cmd`\n*%d commands*" % (
            N, len(GAME_CONSOLE)))
        e.add_field(name="\U0001F4E1 Channels & automatic", value="What the bot posts and does by itself")
        e.set_footer(text="\U0001F512 admins   \U0001F451 server owner   ·   bot v%s" % BOT_VERSION)
        return e

    def help_category(user, key):
        cmds = help_commands()
        if key == "console":
            e = discord.Embed(title="\U0001F4BB Game console commands", color=TEAL, description=(
                "Type these in the console channel, or use `/%s cmd <command>` \U0001F512.\n\n" % N + "\n".join(
                    "`%s`\n ↳ %s" % (c, d) for c, d in GAME_CONSOLE)))
            e.set_footer(text="Player names with spaces go in \"quotes\" · bot v%s" % BOT_VERSION)
            return e
        if key == "auto":
            def ch(cid):
                return "<#%d>" % cid if cid else "*not set*"
            c = bot.cfg
            e = discord.Embed(title="\U0001F4E1 Channels & automatic messages", color=TEAL)
            e.add_field(name="Channels", inline=False, value=(
                "%s **console** · live server log; admins type game commands here\n"
                "%s **chat** · talk with players in game\n"
                "%s **shell** · a shell on the server (owner only)\n"
                "%s **info** · live display: address, password, players, stats\n"
                "%s **backups** · world backup reports and files" % (
                    ch(c.console_channel), ch(c.chat_channel), ch(c.shell_channel), ch(c.info_channel),
                    ch(c.backup_channel))))
            e.add_field(name="What the bot does by itself", inline=False, value=(
                "\U0001F7E2 Posts when the server is **ready to join** (also in the chat channel)\n"
                "\U0001F534 Warns when the server is **stuck while starting**%s\n"
                "\U0001F4BE World backup every **%sh**, and before updates, repairs and restores\n"
                "\U0001F4A1 Status line: a new server fact or stat every **%d min**%s\n"
                "⬆ Bot updates %s\n"
                "\U0001F4BD Warns when the disk is **%d%%** full" % (
                    " and repairs it from backups" if c.auto_repair else "",
                    ("%g" % c.backup_hours) if c.backup_hours > 0 else "(off)",
                    c.status_minutes, "" if c.status_facts else " *(off)*",
                    "install themselves" if c.update_url and c.auto_update_bot else
                    "are announced" if c.update_url else "via `/%s update`" % B,
                    c.disk_warn_percent)))
            e.set_footer(text="Change these with /%s setup and /%s · bot v%s" % (N, B, BOT_VERSION))
            return e
        for k, emoji, title, summary, paths in HELP_CATEGORIES:
            if k != key:
                continue
            lines = []
            for p in paths:
                if p not in cmds:
                    continue
                usage, desc = cmds[p]
                level = help_level(p)
                icon = {"admin": " \U0001F512", "owner": " \U0001F451"}.get(level, "")
                lock = "" if help_allowed(user, level) else " *(not for you)*"
                lines.append("`%s`%s%s\n ↳ %s" % (usage, icon, lock, desc))
            e = discord.Embed(title="%s %s" % (emoji, title), color=TEAL,
                              description="*%s*\n\n%s" % (summary, "\n".join(lines)))
            e.set_footer(text="<required>  [optional]  a|b = pick one   ·   \U0001F512 admins  \U0001F451 owner")
            return e
        return help_overview(user)

    class HelpMenu(discord.ui.View):
        def __init__(self, user):
            super().__init__(timeout=900)
            options = [discord.SelectOption(label="Overview", value="home", emoji="\U0001F3E0")]
            options += [discord.SelectOption(label=t, value=k, emoji=em, description=s[:100])
                        for k, em, t, s, _ in HELP_CATEGORIES]
            options += [discord.SelectOption(label="Game console commands", value="console", emoji="\U0001F4BB",
                                             description="Handy commands for /%s cmd" % N),
                        discord.SelectOption(label="Channels & automatic", value="auto", emoji="\U0001F4E1",
                                             description="What the bot posts and does by itself")]
            self.select = discord.ui.Select(placeholder="\U0001F4DA Pick a category…", options=options)
            self.select.callback = self.pick
            self.add_item(self.select)

        async def pick(self, inter: discord.Interaction):
            key = self.select.values[0]
            e = help_overview(inter.user) if key == "home" else help_category(inter.user, key)
            await inter.response.edit_message(embed=e, view=self)

    @bot.tree.command(name=H, description="All commands of this bot by category, with a menu to browse them")
    @app_commands.describe(category="Jump straight to a category")
    @app_commands.choices(category=[app_commands.Choice(name=t, value=k) for k, _, t, _, _ in HELP_CATEGORIES] + [
        app_commands.Choice(name="Game console commands", value="console"),
        app_commands.Choice(name="Channels & automatic", value="auto")])
    async def help_cmd(inter: discord.Interaction, category: Optional[app_commands.Choice[str]] = None):
        e = help_category(inter.user, category.value) if category else help_overview(inter.user)
        await inter.response.send_message(embed=e, view=HelpMenu(inter.user), ephemeral=True)

    bot.help_commands = help_commands
    bot.help_categories = HELP_CATEGORIES

    # ---------------- info
    @group.command(name="status", description="Server status, in-game time and players online")
    async def status(inter: discord.Interaction):
        await inter.response.defer()
        if not await need_server(inter):
            return
        total, names = parse_players(await bot.telnet.run_command("lp", quiet=True))
        day, clock = parse_time(await bot.telnet.run_command("gettime", quiet=True))
        e = discord.Embed(title="\U0001F9DF 7 Days to Die server", color=GREEN)
        e.add_field(name="Status", value="\U0001F7E2 Online")
        e.add_field(name="Game time", value="\U0001F552 Day %s, %s" % (day, clock) if day else "unknown")
        if day:
            e.add_field(name="Blood moon", value="\U0001F315 **TONIGHT!**" if day % 7 == 0
                        else "in %d day(s)" % (7 - day % 7))
        version = await bot.game_version()
        if version:
            e.add_field(name="Version", value=esc(version))
        e.add_field(name="Players (%d)" % total, value=esc(", ".join(names)) or "nobody online", inline=False)
        e.set_footer(text="Blood moon assumes the default: every 7 days")
        await inter.followup.send(embed=e)

    @group.command(name="players", description="List the players that are online")
    async def players(inter: discord.Interaction):
        await inter.response.defer()
        if not await need_server(inter):
            return
        total, names = parse_players(await bot.telnet.run_command("lp", quiet=True))
        body = "\n".join("• " + esc(n) for n in names) or "Nobody is online right now."
        await inter.followup.send(embed=info_embed("\U0001F465 %d player(s) online" % total, body))

    # ---------------- admin
    @group.command(name="cmd", description="Run a server console command and show its output (admin)")
    @app_commands.describe(command="e.g. saveworld, help, admin add <id> 0")
    async def cmd(inter: discord.Interaction, command: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        out = await bot.telnet.run_command(command, timeout=6)
        await inter.followup.send(embed=embed("\U0001F4BB %s" % command[:200], None, DARK, output=out, footer=by(inter)))

    @group.command(name="kick", description="Kick a player from the server (admin)")
    @app_commands.describe(player="Player to kick", reason="Shown to the player")
    @app_commands.autocomplete(player=player_autocomplete)
    async def kick(inter: discord.Interaction, player: str, reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        target, name = await bot.resolve_player(player)
        reason = reason or "Kicked by %s" % inter.user.display_name
        out = await bot.telnet.run_command("kick %s %s" % (target, quote(reason)), timeout=4)
        await inter.followup.send(embed=embed("\U0001F462 Kicked %s" % name, "**Reason:** %s" % esc(reason), ORANGE,
                                              output=out, footer=by(inter)))

    @group.command(name="ban", description="Ban a player (admin)")
    @app_commands.describe(player="Player to ban (must be online, or a platform id like EOS_...)")
    @app_commands.autocomplete(player=player_autocomplete)
    @app_commands.choices(duration=[
        app_commands.Choice(name="1 hour", value="1 hours"),
        app_commands.Choice(name="1 day", value="1 days"),
        app_commands.Choice(name="1 week", value="1 weeks"),
        app_commands.Choice(name="forever", value="100 years"),
    ])
    async def ban(inter: discord.Interaction, player: str, duration: app_commands.Choice[str],
                  reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        target, name = await bot.resolve_player(player)
        reason = reason or "Banned by %s" % inter.user.display_name
        out = await bot.telnet.run_command("ban add %s %s %s" % (target, duration.value, quote(reason)), timeout=4)
        await inter.followup.send(embed=embed(
            "\U0001F528 Banned %s" % name, "**Duration:** %s\n**Reason:** %s" % (duration.name, esc(reason)), RED,
            output=out, footer=by(inter)))

    @group.command(name="unban", description="Remove a ban (admin)")
    @app_commands.describe(player="Pick from the ban list")
    @app_commands.autocomplete(player=banned_autocomplete)
    async def unban(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        out = await bot.telnet.run_command("ban remove %s" % player.split()[0], timeout=4)
        await inter.followup.send(embed=embed("\U0001F54A Unbanned %s" % player, None, GREEN, output=out, footer=by(inter)))

    @group.command(name="announce", description="Big coloured announcement in game (admin)")
    async def announce(inter: discord.Interaction, message: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        await bot.telnet.send('say "[ff3333]❗ %s[-]"' % message.replace('"', "''")[:300])
        await inter.followup.send(embed=embed("\U0001F4E3 Announced in game", esc(message), ORANGE, footer=by(inter)))

    @group.command(name="server", description="Start, stop or restart the game server (admin)")
    @app_commands.choices(action=[
        app_commands.Choice(name="start", value="start"),
        app_commands.Choice(name="stop", value="stop"),
        app_commands.Choice(name="restart", value="restart"),
    ])
    async def server(inter: discord.Interaction, action: app_commands.Choice[str]):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        a = action.value
        cfg = bot.cfg
        log.info("/server %s by %s", a, inter.user)
        not_set_up = err_embed("Starting the server from Discord isn't set up yet.\n"
                               "Re-run the installer and say **yes** to creating the game service.", "Not set up")

        async def warn_players(text):
            if bot.telnet.connected:
                try:
                    await bot.telnet.send('say "[ff4444]%s[-]"' % text)
                    await asyncio.sleep(5)
                except Exception:
                    pass

        async def stop():
            await warn_players("Server is going down in 5 seconds (requested from Discord)")
            if cfg.stop_cmd:
                return await run_shell(cfg.stop_cmd)
            if not bot.telnet.connected:
                return 1, "The server isn't running (console not reachable)."
            await bot.telnet.send("shutdown")
            for _ in range(180):  # wait until it is really down
                if not bot.telnet.connected:
                    break
                await asyncio.sleep(1)
            return 0, ""

        if bot.updating:
            await inter.followup.send(embed=err_embed("An update is running right now. The server starts again by itself when it's done.", "Busy updating"))
            return
        titles = {"start": "▶ Starting server…", "stop": "⏹ Stopping server…", "restart": "\U0001F504 Restarting server…"}
        if a in ("start", "restart") and not (cfg.start_cmd or (a == "restart" and cfg.restart_cmd)):
            await inter.followup.send(embed=not_set_up)
            return
        if a == "start" and bot.telnet.connected:
            await inter.followup.send(embed=ok_embed("Already running", "The server is already online."))
            return
        msg = await inter.followup.send(embed=embed(titles[a], "Players get a 5 second warning." if a != "start" else
                                                    "This takes a moment…", YELLOW, footer=by(inter)), wait=True)
        if a == "start":
            rc, out = await run_shell(cfg.start_cmd)
        elif a == "stop":
            rc, out = await stop()
        elif cfg.restart_cmd:
            await warn_players("Server is restarting in 5 seconds (requested from Discord)")
            rc, out = await run_shell(cfg.restart_cmd)
        else:
            rc, out = await stop()
            await asyncio.sleep(10)
            rc2, out2 = await run_shell(cfg.start_cmd)
            rc, out = rc or rc2, (out + "\n" + out2).strip()
        lines = [l for l in out.splitlines() if l.strip()] if out else None
        if rc == 0:
            done = {"start": ("\U0001F7E2 Server is starting", "It needs 1-3 minutes to load. The console channel says when it's online."),
                    "stop": ("\U0001F534 Server stopped", "The world was saved."),
                    "restart": ("\U0001F504 Server restarting", "Back online in 1-3 minutes.")}[a]
            e = embed(done[0], done[1], GREEN, output=lines, footer=by(inter))
        else:
            e = embed("⚠️ %s failed" % a.capitalize(), None, RED, output=lines or ["exit code %s" % rc], footer=by(inter))
        await msg.edit(embed=e)

    @group.command(name="update", description="Update the game server to the newest version of 7 Days to Die (admin)")
    @app_commands.describe(check_only="Only check whether there is an update", warning="Warn online players first",
                           force="Also verify every game file (slower, fixes broken installs)")
    @app_commands.choices(warning=[
        app_commands.Choice(name="1 minute (default)", value=60),
        app_commands.Choice(name="5 minutes", value=300),
        app_commands.Choice(name="no warning", value=0),
    ])
    async def update(inter: discord.Interaction, check_only: bool = False,
                     warning: Optional[app_commands.Choice[int]] = None, force: bool = False):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not bot.updates_configured():
            await inter.followup.send(embed=err_embed(
                "Updating from Discord isn't set up yet.\nRe-run the installer: it finds (or installs) SteamCMD "
                "and sets this up.", "Not set up"))
            return
        if bot.updating:
            await inter.followup.send(embed=err_embed("An update is already running.", "Busy"))
            return
        if check_only:
            if bot.cfg.update_cmd and not bot.cfg.steamcmd:
                await inter.followup.send(embed=info_embed("\U0001F50D Update check", "Your server is updated with `%s`; "
                                                           "run `/%s update` to update it." % (bot.cfg.update_cmd, N)))
                return
            installed, latest, branch = await bot.check_for_update()
            version = await bot.game_version()
            if not latest:
                e = err_embed("Couldn't ask Steam for the newest version. Try again later.", "Check failed")
            elif installed and latest == installed:
                e = ok_embed("Up to date", "Build **%s** (branch `%s`)%s" % (
                    installed, branch, "\nVersion: **%s**" % version if version else ""))
            else:
                e = embed("\U0001F195 Update available", "Installed build **%s** → new build **%s** (branch `%s`)%s\n\n"
                          "Run `/%s update` to install it." % (
                              installed or "?", latest, branch,
                              "\nCurrent version: **%s**" % version if version else "", N), TEAL)
            await inter.followup.send(embed=e)
            return

        msg = await inter.followup.send(embed=embed("\U0001F504 Update starting…", None, BLURPLE, footer=by(inter)), wait=True)

        async def report(e):
            try:
                await msg.edit(embed=e)
            except discord.HTTPException:
                pass

        bot.updating = True
        log.info("Game update started by %s", inter.user)
        try:
            result = await bot.run_update(report, warning.value if warning else 60, force, by(inter))
        except Exception as ex:
            log.exception("Update failed")
            result = embed("⚠️ Update failed", "Something went wrong: `%s`" % ex, RED, footer=by(inter))
        finally:
            bot.updating = False
        await report(result)

    @botg.command(name="update", description="Update this bot to its newest version (server owner)")
    @app_commands.describe(check_only="Only check, don't install",
                           file="Optional: a new install.sh to install (instead of downloading it)")
    async def bot_update(inter: discord.Interaction, check_only: bool = False,
                         file: Optional[discord.Attachment] = None):
        if not await require(inter, bot.is_owner, "to be the server owner"):
            return
        if bot.bot_updating:
            await inter.response.send_message(embed=err_embed("A bot update is already running.", "Busy"), ephemeral=True)
            return
        if file is not None:
            await inter.response.defer()
            try:
                script = (await file.read()).decode("utf-8")
            except (discord.HTTPException, UnicodeDecodeError):
                await inter.followup.send(embed=err_embed("Couldn't read that file.", "Update failed"))
                return
            m = re.search(r'^BOT_VERSION = "([\d.]+)"', script, re.M)
            if not m:
                await inter.followup.send(embed=err_embed("That doesn't look like this bot's `install.sh`.", "Wrong file"))
                return
            version = m.group(1)
            if version_tuple(version) <= version_tuple(BOT_VERSION):
                await inter.followup.send(embed=err_embed("That file is v%s and this bot is already v%s." % (
                    version, BOT_VERSION), "Not newer"))
                return
            try:
                await bot.install_bot_update(version, inter.channel_id or 0, script=script)
            except Exception as ex:
                log.exception("Bot update failed to start")
                await inter.followup.send(embed=err_embed("The update didn't start: `%s`" % ex, "Update failed"))
                return
            await inter.followup.send(embed=embed(
                "\U0001F504 Updating the bot: v%s → v%s" % (BOT_VERSION, version),
                "Installing the file you uploaded. The bot restarts in about a minute and posts here when it's back. "
                "If the new version doesn't start, the old one is put back automatically.", BLURPLE, footer=by(inter)))
            return
        if not bot.cfg.update_url:
            await inter.response.send_message(embed=err_embed(
                "No update address is set (`UPDATE_URL` in config.env).\n"
                "You can also upload a new `install.sh` with the `file` option.", "Not set up"), ephemeral=True)
            return
        await inter.response.defer()
        try:
            latest, notes = await bot.check_bot_update()
        except Exception as ex:
            await inter.followup.send(embed=err_embed("Couldn't check for updates: `%s`" % ex, "Check failed"))
            return
        if version_tuple(latest) <= version_tuple(BOT_VERSION):
            await inter.followup.send(embed=ok_embed("Bot is up to date", "Version **v%s**" % BOT_VERSION))
            return
        if check_only:
            await inter.followup.send(embed=embed("\U0001F916 Bot update available", "v%s → **v%s**\n\n%s\n\n"
                                                  "Run `/%s update` to install it." % (
                                                      BOT_VERSION, latest, notes or "*(no notes)*", B), TEAL))
            return
        if bot.updating:
            await inter.followup.send(embed=err_embed("The game is being updated; try again when that's done.", "Busy"))
            return
        try:
            await bot.install_bot_update(latest, inter.channel_id or 0)
        except Exception as ex:
            log.exception("Bot update failed to start")
            await inter.followup.send(embed=err_embed("The update didn't start: `%s`" % ex, "Update failed"))
            return
        await inter.followup.send(embed=embed(
            "\U0001F504 Updating the bot: v%s → v%s" % (BOT_VERSION, latest),
            "%s\n\nThe bot restarts in about a minute and posts here when it's back. "
            "If the new version doesn't start, the old one is put back automatically." % (notes or ""),
            BLURPLE, footer=by(inter)))

    # ---------------- world: repair, diagnose, backups, info
    @group.command(name="repair", description="Fix a server that's stuck while starting: repairs damaged world files (admin)")
    @app_commands.describe(allow_reset="Also reset map areas that have no good backup (anything built there is lost)")
    async def repair(inter: discord.Interaction, allow_reset: bool = False):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        msg = await inter.followup.send(embed=embed("\U0001F6E0 Repair starting…", "Checking the world files…", ORANGE,
                                                    footer=by(inter)), wait=True)

        async def progress(text):
            try:
                await msg.edit(embed=embed("\U0001F6E0 Repairing the world…", text, ORANGE, footer=by(inter)))
            except discord.HTTPException:
                pass
        await msg.edit(embed=await bot.run_repair(progress, allow_reset=allow_reset, by_text=by(inter)))

    @group.command(name="diagnose", description="Check the server and let Claude explain what's wrong (admin)")
    @app_commands.describe(question="Optional: what you want to know, e.g. 'why can't people join?'")
    async def diagnose(inter: discord.Interaction, question: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        e = await bot.claude_embed(question or "")
        e.set_author(name="asked by %s" % inter.user.display_name)
        await inter.followup.send(embed=e)

    @group.command(name="info", description="Server address, password, players and stats")
    async def info_cmd(inter: discord.Interaction):
        await inter.response.send_message(embed=bot.build_info_embed(), ephemeral=True)

    async def backup_autocomplete(inter, current):
        out = []
        for b in list_backups(bot.cfg):
            label = backup_label(b)
            if current.lower() in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=b["name"]))
        return out[:25]

    @backup.command(name="now", description="Make a world backup right now (admin)")
    async def backup_now(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        try:
            b = await bot.run_backup(by_text=by(inter))
        except Exception as ex:
            await inter.followup.send(embed=err_embed("Backup failed: `%s`" % ex, "Backup failed"))
            return
        text = "`%s` · %s" % (b["name"], human_size(b["size"]))
        if b["damaged"]:
            text += "\n⚠️ It contains damaged files: %s. Run `/%s repair`." % (", ".join("`%s`" % d for d in b["damaged"]), N)
        await inter.followup.send(embed=ok_embed("World backup made", text, footer=by(inter)))

    @backup.command(name="list", description="Show the world backups kept on the server (admin)")
    async def backup_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        items = list_backups(bot.cfg)
        if not items:
            await inter.response.send_message(embed=info_embed("\U0001F4BE World backups", "No backups yet. Make one with "
                                                               "`/%s backup now`." % N), ephemeral=True)
            return
        rows = [backup_label(b) for b in items[:25]]
        total = sum(b["size"] for b in items)
        await inter.response.send_message(embed=info_embed(
            "\U0001F4BE World backups (%d, %s)" % (len(items), human_size(total)), "\n".join(rows),
            footer="\U0001F4CC = kept forever · every %gh · newest %d kept + one per day for a week · %s" % (
                bot.cfg.backup_hours, bot.cfg.backup_keep, backup_folder(bot.cfg))), ephemeral=True)

    @backup.command(name="restore", description="Fix a broken world with a backup: only the damaged parts, or all of it")
    @app_commands.describe(backup="Which backup (\u2705 clean, \U0001F4CC kept; newest first)",
                           what="Only the damaged map parts (keeps all other progress), or the whole world",
                           allow_reset="Rebuild damaged parts fresh when this backup has no good copy of them")
    @app_commands.choices(what=[
        app_commands.Choice(name="only the damaged map parts (keeps other progress)", value="damaged"),
        app_commands.Choice(name="the whole world (everything goes back to then)", value="full"),
    ])
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_restore(inter: discord.Interaction, backup: str,
                             what: Optional[app_commands.Choice[str]] = None, allow_reset: bool = False):
        if not await require(inter, bot.is_owner, "to be the server owner"):
            return
        b = next((x for x in list_backups(bot.cfg) if x["name"] == backup), None)
        if not b:
            await inter.response.send_message(embed=err_embed("No backup called `%s`. Pick one from the list." % backup),
                                              ephemeral=True)
            return
        only_damaged = (what.value if what else "damaged") == "damaged"
        if not only_damaged and b["damaged"]:
            await inter.response.send_message(embed=err_embed(
                "That backup itself has damaged files (%s), so restoring it completely would bring the problem "
                "back. Pick a \u2705 clean backup." % ", ".join("`%s`" % d for d in b["damaged"]), "Not a clean backup"),
                ephemeral=True)
            return
        await inter.response.defer()
        msg = await inter.followup.send(embed=embed("\U0001F4E6 Restoring…", None, ORANGE, footer=by(inter)), wait=True)

        async def progress(text):
            try:
                await msg.edit(embed=embed("\U0001F4E6 Restoring the world…", text, ORANGE, footer=by(inter)))
            except discord.HTTPException:
                pass
        await msg.edit(embed=await bot.run_restore(b, progress, by(inter), only_damaged=only_damaged,
                                                   allow_reset=allow_reset))

    @backup.command(name="keep", description="Keep a backup forever (e.g. a known-good world), or stop keeping it")
    @app_commands.describe(backup="Which backup", keep="True = never delete it automatically")
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_keep(inter: discord.Interaction, backup: str, keep: bool = True):
        if not await require_admin(inter):
            return
        b = next((x for x in list_backups(bot.cfg) if x["name"] == backup), None)
        if not b:
            await inter.response.send_message(embed=err_embed("No backup called `%s`." % backup), ephemeral=True)
            return
        set_backup_keep(b, keep)
        if not keep:
            await inter.response.send_message(embed=ok_embed("Backup no longer kept forever", (
                "`%s` is cleaned up like the others again." % b["name"]), footer=by(inter)))
            return
        warn = ("\n\u26A0\uFE0F It has damaged files (%s): fine for restoring other map parts, but not as a whole "
                "world." % ", ".join("`%s`" % d for d in b["damaged"])) if b["damaged"] else ""
        await inter.response.send_message(embed=ok_embed("\U0001F4CC Backup kept forever", (
            "`%s` (%s ago) won't be deleted automatically. Use it any time with `/%s backup restore`.%s") % (
            b["name"], ago(time.time() - b["time"]), N, warn), footer=by(inter)))

    # ---------------- fun
    @group.command(name="slap", description="Slap a player in game chat with something random")
    @app_commands.autocomplete(player=player_autocomplete)
    async def slap(inter: discord.Interaction, player: str):
        if bot.cooldown(("slap", inter.user.id), 30) and not bot.is_admin(inter.user):
            await inter.response.send_message(embed=err_embed("Your arm is tired. Try again in a few seconds.", "Cooldown"),
                                              ephemeral=True)
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        thing = random.choice(SLAP_OBJECTS)
        text = "%s slaps %s around a bit with %s!" % (inter.user.display_name, player, thing)
        await bot.telnet.send('say "[ffaa00]%s[-]"' % text.replace('"', "''")[:300])
        await inter.followup.send(embed=embed("\U0001F44B *slap!*", esc(text), ORANGE))

    @group.command(name="spawn", description="Spawn creatures next to a player (admin). Try 10 chickens!")
    @app_commands.describe(player="Who gets the visitors", creature="What to spawn", amount="1-20")
    @app_commands.autocomplete(player=player_autocomplete, creature=creature_autocomplete)
    async def spawn(inter: discord.Interaction, player: str, creature: str,
                    amount: app_commands.Range[int, 1, 20] = 1):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        target, name = await bot.resolve_player(player)
        what = (await bot.creatures()).get(creature, creature)
        out = []
        for _ in range(amount):
            out = await bot.telnet.run_command("se %s %s" % (target, what), timeout=2, quiet=True)
            await asyncio.sleep(0.2)
        await bot.telnet.send('say "[ffaa00]%s sent %d x %s to %s![-]"' % (
            inter.user.display_name.replace('"', ""), amount, creature, name.replace('"', "")))
        icon = "\U0001F414" if "chicken" in creature.lower() else "\U0001F9DF" if "zombie" in creature.lower() else "\U0001F43E"
        await inter.followup.send(embed=embed("%s %d × %s sent to %s" % (icon, amount, creature, name), None, ORANGE,
                                              output=out, footer=by(inter)))

    @group.command(name="horde", description="Send a wandering horde (admin)")
    async def horde(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        out = await bot.telnet.run_command("spawnwanderinghorde", timeout=4)
        await bot.telnet.send('say "[ff3333]A wandering horde is coming... good luck![-]"')
        await inter.followup.send(embed=embed("\U0001F9DF Horde incoming!", "Good luck out there.", RED,
                                              output=out, footer=by(inter)))

    @group.command(name="airdrop", description="Drop a supply crate (admin)")
    async def airdrop(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        out = await bot.telnet.run_command("spawnairdrop", timeout=4)
        await bot.telnet.send('say "[33ff33]Supply plane incoming! Look up![-]"')
        await inter.followup.send(embed=embed("\U0001FA82 Airdrop on its way!", "Look up!", GREEN,
                                              output=out, footer=by(inter)))

    @group.command(name="time", description="Skip ahead to morning or night (admin)")
    @app_commands.choices(to=[
        app_commands.Choice(name="morning (07:00)", value="morning"),
        app_commands.Choice(name="night (22:00)", value="night"),
    ])
    async def settime(inter: discord.Interaction, to: app_commands.Choice[str]):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if not await need_server(inter):
            return
        day, clock = parse_time(await bot.telnet.run_command("gettime", quiet=True))
        if not day:
            await inter.followup.send(embed=err_embed("Couldn't read the game time.", "Hmm"))
            return
        hour = int(clock.split(":")[0])
        if to.value == "morning":  # only ever move forward in time
            new_day = day if hour < 7 else day + 1
            new_hour = 7
        else:
            if hour >= 22 or hour < 4:
                await inter.followup.send(embed=info_embed("\U0001F319 It's already night", "Day %d, %s" % (day, clock)))
                return
            new_day, new_hour = day, 22
        out = await bot.telnet.run_command("settime %d %d 0" % (new_day, new_hour), timeout=3)
        await bot.telnet.send('say "[ffaa00]%s skipped time to %s![-]"' % (inter.user.display_name.replace('"', ""), to.value))
        icon = "\U0001F305" if to.value == "morning" else "\U0001F319"
        await inter.followup.send(embed=embed("%s Skipped to %s" % (icon, to.value), "Now: **Day %d, %02d:00**" % (new_day, new_hour),
                                              YELLOW if to.value == "morning" else DARK, output=out, footer=by(inter)))

    # ---------------- setup (from Discord)
    def missing_perms(ch):
        perms = ch.permissions_for(ch.guild.me)
        missing = [n for n, ok in (("View Channel", perms.view_channel), ("Send Messages", perms.send_messages),
                                   ("Embed Links", perms.embed_links), ("Add Reactions", perms.add_reactions)) if not ok]
        return ("\n\n⚠️ I'm missing these permissions there: **%s**" % ", ".join(missing)) if missing else ""

    intros = {
        "console_channel": ("\U0001F4DF Server console", "The live server log appears here.\n"
                            "Admins can type any console command in this channel (e.g. `saveworld`, `say hi`). "
                            "✅ means it was sent.\n\nColours: \U0001F7E2 chat · \U0001F535 game events · "
                            "\U0001F7E3 commands · \U0001F7E1 warnings · \U0001F534 errors"),
        "chat_channel": ("\U0001F4AC Game chat", "In-game chat, joins, leaves and deaths show up here.\n"
                         "Type here to talk to the players in game."),
    }

    async def set_channel(inter, key, attr, channel, label):
        others = {"console_channel": "console", "chat_channel": "chat", "shell_channel": "shell"}
        if channel:
            for other_attr, other_label in others.items():
                if other_attr != attr and getattr(bot.cfg, other_attr) == channel.id:
                    await inter.response.send_message(embed=err_embed(
                        "%s is already the **%s** channel. Use a different channel." % (channel.mention, other_label)),
                        ephemeral=True)
                    return False
        value = channel.id if channel else 0
        setattr(bot.cfg, attr, value)
        bot.cfg.save(key, value or "")
        if channel:
            await inter.response.send_message(embed=ok_embed("%s channel set" % label, "Now using %s%s" % (
                channel.mention, missing_perms(channel))))
            if attr in intros:
                try:
                    await channel.send(embed=info_embed(*intros[attr]))
                except discord.HTTPException:
                    pass
        else:
            await inter.response.send_message(embed=ok_embed("%s channel turned off" % label))
        return True

    @setup.command(name="console", description="Choose the channel for the live server console (leave empty = off)")
    async def setup_console(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "CONSOLE_CHANNEL_ID", "console_channel", channel, "Console")

    @setup.command(name="chat", description="Choose the channel for game chat (leave empty = off)")
    async def setup_chat(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "CHAT_CHANNEL_ID", "chat_channel", channel, "Chat")

    @botg.command(name="shell", description="Choose the PRIVATE channel for the server shell (owner only, empty = off)")
    async def setup_shell(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if not await require(inter, bot.is_owner, "to be the owner of this Discord server"):
            return
        if channel and channel.permissions_for(channel.guild.default_role).view_channel:
            await inter.response.send_message(embed=err_embed(
                "%s can be seen by everyone. The shell gives full control of the server, so make the channel "
                "**private** first (Edit Channel → Permissions → Private Channel), then try again." % channel.mention,
                "Channel must be private"), ephemeral=True)
            return
        if await set_channel(inter, "SHELL_CHANNEL_ID", "shell_channel", channel, "Shell") and channel:
            await channel.send(embed=shell_help_embed())

    @botg.command(name="admin-role", description="Role that may use admin commands (leave empty = Manage Server permission)")
    async def setup_role(inter: discord.Interaction, role: Optional[discord.Role] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        bot.cfg.admin_role = role.id if role else 0
        bot.cfg.save("ADMIN_ROLE_ID", role.id if role else "")
        await inter.response.send_message(embed=ok_embed(
            "Admin role set", role.mention if role else "Anyone with the **Manage Server** permission"))

    @botg.command(name="shell-user", description="Allow or remove someone in the shell channel (owner only)")
    @app_commands.choices(action=[app_commands.Choice(name="allow", value="add"),
                                  app_commands.Choice(name="remove", value="remove")])
    async def setup_shell_user(inter: discord.Interaction, action: app_commands.Choice[str], user: discord.User):
        if not await require(inter, bot.is_owner, "to be the owner of this Discord server"):
            return
        if action.value == "add":
            bot.cfg.shell_users.add(user.id)
        else:
            bot.cfg.shell_users.discard(user.id)
        bot.cfg.save("SHELL_USER_IDS", ",".join(str(u) for u in sorted(bot.cfg.shell_users)))
        await inter.response.send_message(embed=ok_embed("Shell access updated", "%s %s use the shell channel." % (
            user.mention, "can now" if action.value == "add" else "can no longer")), ephemeral=True)

    @botg.command(name="settings", description="Show all current settings")
    async def setup_show(inter: discord.Interaction):
        def ch(cid):
            return "<#%d>" % cid if cid else "*off*"
        c = bot.cfg
        e = discord.Embed(title="⚙ Bot settings", color=BLURPLE)
        e.add_field(name="Console channel", value=ch(c.console_channel))
        e.add_field(name="Chat channel", value=ch(c.chat_channel))
        e.add_field(name="Shell channel", value=ch(c.shell_channel))
        e.add_field(name="Admin role", value="<@&%d>" % c.admin_role if c.admin_role else "Manage Server permission")
        e.add_field(name="Shell users", value=" ".join("<@%d>" % u for u in sorted(c.shell_users)) or "server owner only")
        e.add_field(name="Start from Discord", value="✅ set up" if c.start_cmd else "❌ not set up")
        e.add_field(name="Backups channel", value=ch(c.backup_channel))
        e.add_field(name="Info display", value=ch(c.info_channel))
        e.add_field(name="Status facts", value="every %d min" % c.status_minutes if c.status_facts else "off")
        e.add_field(name="World backups", value="every %sh · %d kept" % (c.backup_hours, len(list_backups(c)))
                    if c.backup_hours > 0 else "off")
        e.add_field(name="Auto repair", value="on" if c.auto_repair else "off")
        e.add_field(name="Claude", value="\u2705 set up" if c.anthropic_key else "not set up")
        e.add_field(name="Updates from Discord", value="\u2705 set up" if bot.updates_configured() else "\u274C not set up")
        e.add_field(name="Bot version", value="v%s%s" % (BOT_VERSION, " · auto-updates" if c.update_url and c.auto_update_bot else ""))
        e.add_field(name="Game server", inline=False, value=(
            "\U0001F7E2 connected" if bot.telnet.connected else "\U0001F534 not connected") + " · `%s:%s`" % (
            c.telnet_host, c.telnet_port))
        await inter.response.send_message(embed=e, ephemeral=True)

    @setup.command(name="backups", description="Choose the channel where world backups are posted (empty = off)")
    @app_commands.describe(channel="Channel for backup reports and files", upload="Also upload the backup files when they fit")
    async def setup_backups(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                            upload: Optional[bool] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        if upload is not None:
            bot.cfg.backup_upload = upload
            bot.cfg.save("BACKUP_UPLOAD", "true" if upload else "false")
        bot.cfg.backup_channel = channel.id if channel else 0
        bot.cfg.save("BACKUP_CHANNEL_ID", channel.id if channel else "")
        if not channel:
            await inter.response.send_message(embed=ok_embed("Backup channel turned off",
                                                             "Backups are still made and kept on the server."))
            return
        await inter.response.send_message(embed=ok_embed("Backup channel set", (
            "World backups are posted in %s%s.\nThe server keeps them too: every %sh (when someone played), "
            "the newest %d plus one per day for a week.%s") % (
            channel.mention, " with the files when they fit" if bot.cfg.backup_upload else "",
            bot.cfg.backup_hours, bot.cfg.backup_keep, missing_perms(channel))))

    @setup.command(name="info", description="Show a live server info display in a channel (empty = off)")
    @app_commands.describe(channel="Channel for the display (one message that updates every minute)",
                           address="The address players connect to, e.g. play.example.com",
                           show_password="Show the server password in the display")
    async def setup_info(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                         address: Optional[str] = None, show_password: Optional[bool] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        c = bot.cfg
        if address is not None:
            c.server_address = address.strip()
            c.save("SERVER_ADDRESS", c.server_address)
        if show_password is not None:
            c.show_password = show_password
            c.save("SHOW_PASSWORD", "true" if show_password else "false")
        if channel is None:
            if address is None and show_password is None:
                c.info_channel, c.info_message = 0, 0
                c.save("INFO_CHANNEL_ID", "")
                c.save("INFO_MESSAGE_ID", "")
                await inter.response.send_message(embed=ok_embed("Info display turned off"))
            else:
                await inter.response.send_message(embed=ok_embed("Info display updated"))
                await bot.refresh_info()
            return
        if channel.id != c.info_channel:
            c.info_channel, c.info_message = channel.id, 0
            c.save("INFO_CHANNEL_ID", channel.id)
            c.save("INFO_MESSAGE_ID", "")
        warn = ""
        if c.show_password and xml_props(find_server_config(c)).get("ServerPassword"):
            warn = "\n\n\U0001F511 The server password is shown there: everyone who can see %s can read it." % channel.mention
        await inter.response.send_message(embed=ok_embed("Info display set", "It's in %s and updates every minute.%s%s" % (
            channel.mention, warn, missing_perms(channel))))
        await bot.refresh_info()

    @botg.command(name="status-line", description="The bot's status line: a new server fact or stat every so often")
    @app_commands.describe(enabled="Show server facts and stats in the bot's status",
                           minutes="Minutes between new facts (5-1440, default 60)")
    async def setup_status(inter: discord.Interaction, enabled: Optional[bool] = None,
                           minutes: Optional[app_commands.Range[int, 5, 1440]] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        c = bot.cfg
        if enabled is not None:
            c.status_facts = enabled
            c.save("STATUS_FACTS", "true" if enabled else "false")
        if minutes is not None:
            c.status_minutes = float(minutes)
            c.save("STATUS_MINUTES", minutes)
        bot._status_text = ""            # pick a new fact right away
        await bot.refresh_status()
        if not c.status_facts:
            await inter.response.send_message(embed=ok_embed("Status facts turned off", "The bot's status is cleared."))
            return
        await inter.response.send_message(embed=ok_embed("Status facts on", (
            "The bot's status shows a new server fact or stat every **%d minutes**, "
            "and the server state when it's offline or starting.\nNow showing: *%s*") % (
            c.status_minutes, bot._status_text or "the server state")))


