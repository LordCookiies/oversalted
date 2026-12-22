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
    if GAME:
        return await GAME.call("latest_build", branch=branch)
    args = as_game_user(cfg, [cfg.steamcmd, "+login", "anonymous", "+app_info_update", "1",
                              "+app_info_print", APP_ID, "+quit"])
    _, lines = await stream_process(args, timeout=300, keep=100000)
    text = "\n".join(lines)
    i = text.rfind('"branches"')
    if i < 0:
        return None
    m = re.search(r'"%s"\s*\{[^{}]*?"buildid"\s+"(\d+)"' % re.escape(branch), text[i:])
    return m.group(1) if m else None


async def game_manifest(cfg):
    """-> (installed build id or None, installed branch), wherever the game is"""
    return tuple(await GAME.call("manifest")) if GAME else read_manifest(cfg.server_dir)


async def steam_update(cfg, branch, force, on_line):
    """Let SteamCMD install the newest build. on_line gets its output. -> (exit code, last lines)"""
    if GAME:
        async def progress(line):
            on_line(line)
        return tuple(await GAME.call("steam", progress=progress, branch=branch, force=force))
    args = [cfg.steamcmd, "+force_install_dir", cfg.server_dir, "+login", "anonymous", "+app_update", APP_ID]
    if branch and branch != "public":
        args += ["-beta", branch]
    if force:
        args.append("validate")
    args.append("+quit")
    return await stream_process(as_game_user(cfg, args), on_line, timeout=3600)


def config_backup_folder(cfg):
    return os.path.join(os.path.dirname(os.path.abspath(cfg.path)), "backups")


def backup_server_config(cfg):
    path = cfg.server_config_file
    if not path or not os.path.isfile(path):
        return None
    folder = config_backup_folder(cfg)
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), os.path.basename(path)))
    shutil.copy2(path, dst)
    for old in sorted(os.listdir(folder))[:-15]:  # keep the last 15
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    return dst


def restore_server_config(cfg, backup):
    """Steam may replace serverconfig.xml with the default one: put the user's version back."""
    path = cfg.server_config_file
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
            pw = pwd.getpwnam(cfg.game_user)
            os.chown(path, pw.pw_uid, pw.pw_gid)
        except (KeyError, OSError):
            pass
        return True
    except OSError:
        log.exception("Could not restore %s", path)
        return False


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


def changelog_embeds(since=""):
    """What's new in this version (and in the ones skipped since `since`), as embeds."""
    versions = re.findall(r"(?m)^## (\d+(?:\.\d+)+)", CHANGELOG)
    if not since:                        # not known: only this version
        since = versions[1] if len(versions) > 1 else "0"
    text = changes_since(CHANGELOG, since, limit=9000)
    if version_tuple(since) >= version_tuple(BOT_VERSION) or not text:
        return []
    first = "**v%s**\n" % BOT_VERSION
    if text.startswith(first) and text.count("\n**v") == 0:
        text = text[len(first):]         # one version: it's in the title already
    out = [embed("\U0001F195 Bot updated to v%s" % BOT_VERSION if i == 0 else None, part, TEAL)
           for i, part in enumerate(chunk_lines(text.split("\n"), EMBED_TEXT_LIMIT))]
    out[-1].set_footer(text="Everything the bot can do: /help")
    return out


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
        self._on_text("[new shell on %s: user %s, folder %s]\n" % (os.uname().nodename, getpass.getuser(), home))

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


class GuildSettings:
    """Channels and admin role of one Discord server other than the home server (the home server's are in
    config.env). Same attribute names and save() as Config, so code can use either."""
    KEYS = {"CONSOLE_CHANNEL_ID": "console_channel", "CHAT_CHANNEL_ID": "chat_channel",
            "INFO_CHANNEL_ID": "info_channel", "INFO_MESSAGE_ID": "info_message", "SHELL_CHANNEL_ID": "shell_channel",
            "BACKUP_CHANNEL_ID": "backup_channel", "CHANGELOG_CHANNEL_ID": "changelog_channel", "ADMIN_ROLE_ID": "admin_role",
            "MC_CONSOLE_CHANNEL_ID": "mc_console_channel", "MC_CHAT_CHANNEL_ID": "mc_chat_channel",
            "MC_INFO_CHANNEL_ID": "mc_info_channel", "MC_INFO_MESSAGE_ID": "mc_info_message",
            "MC_BACKUP_CHANNEL_ID": "mc_backup_channel"}
    FILE = "guilds.json"

    def __init__(self, gid, data, write):
        self.gid, self._write = gid, write
        for attr in self.KEYS.values():
            try:
                setattr(self, attr, int(data.get(attr) or 0))
            except (TypeError, ValueError):
                setattr(self, attr, 0)

    def as_dict(self):
        return {attr: getattr(self, attr) for attr in self.KEYS.values() if getattr(self, attr)}

    def save(self, key, value):
        attr = self.KEYS.get(key)
        if attr is None:
            return
        try:
            setattr(self, attr, int(value or 0))
        except (TypeError, ValueError):
            setattr(self, attr, 0)
        self._write()


class Bridge(discord.Client):
    MAX_BUFFER = 5000

    def __init__(self, cfg):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.cfg = cfg
        self.power = Power.make(cfg)          # switches the game containers on/off through Proxmox, or None
        if GAME:                              # the game runs in another container: its console comes through SSH
            cfg.telnet_host, cfg.telnet_port = "127.0.0.1", cfg.game_tunnel_port
            GAME.power, GAME.on_watch, GAME.on_event = self.power, self.on_game_watch, self.on_watch_event
        self.tree = app_commands.CommandTree(self)
        self.tree.on_error = self.on_command_error
        self.tree.interaction_check = self.check_guild
        self._cache = {}             # key -> (time, value): shared answers so many players don't flood the console
        self._chat_times = {}        # user id -> recent chat message times (spam limit for the chat relay)
        self.telnet = TelnetClient(
            cfg.telnet_host, cfg.telnet_port, cfg.telnet_password, self.on_game_line, self.on_telnet_state
        )
        if GAME:
            self.telnet.tunnel = True
            self.telnet.gate = lambda: GAME.running
        self.shell = ShellSession(self.on_shell_text)
        self.exclude = re.compile(cfg.console_exclude) if cfg.console_exclude else None
        self.console_lines = collections.deque()
        self.chat_events = collections.deque(maxlen=500)   # (kind, text)
        self.notes = collections.deque(maxlen=50)           # embeds for the console channel
        self.shell_buf = ""
        self.shell_last = 0.0
        self.dropped = 0
        self.owner_ids = set(cfg.extra_owners)
        self.shell_out = 0              # channel the running shell command came from
        self._announced = None
        self.command_ids = {}         # Discord server -> {command: its ID there}
        self._warned = set()
        self.guild_settings = {}
        try:
            with open(os.path.join(APP_DIR, GuildSettings.FILE), encoding="utf-8") as f:
                for gid, data in json.load(f).items():
                    self.guild_settings[int(gid)] = GuildSettings(int(gid), data, self.write_guild_settings)
        except (OSError, ValueError, AttributeError):
            pass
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
        self.mc = Minecraft(self) if cfg.mc_enabled else None

    # ---- lifecycle
    async def setup_hook(self):
        register_commands(self)
        if self.power is not None:
            self.loop.create_task(self.power.run())
        if GAME:
            self.loop.create_task(GAME.run())
        self.loop.create_task(self.telnet.run())
        self.loop.create_task(self.flusher())
        self.loop.create_task(self.status_loop())
        self.loop.create_task(self.command_watchdog())
        self.loop.create_task(self.update_check_loop())
        self.loop.create_task(self.bot_update_loop())
        self.loop.create_task(self.log_loop())
        self.loop.create_task(self.health_loop())
        self.loop.create_task(self.info_loop())
        if self.mc is not None:
            self.mc.start(self.loop)

    async def on_ready(self):
        log.info("Logged in to Discord as %s (id %s), bot version %s", self.user, self.user.id, BOT_VERSION)
        await self.report_self_update()
        try:
            info = await self.application_info()
            if info.team:
                self.owner_ids = {m.id for m in info.team.members} | self.cfg.extra_owners
            elif info.owner:
                self.owner_ids = {info.owner.id} | self.cfg.extra_owners
        except Exception:
            log.warning("Could not read the bot's owner", exc_info=True)
        try:
            await self.post_changelog()
        except Exception:
            log.warning("Could not post the changelog", exc_info=True)
        if not (self.cfg.console_channel or self.cfg.chat_channel):
            log.warning("No channels configured yet: use /%s setup in Discord", self.cfg.command_name)
        for name, cid in (("console", self.cfg.console_channel), ("chat", self.cfg.chat_channel),
                          ("shell", self.cfg.shell_channel)):
            if cid and self.get_channel(cid) is None:
                log.error("%s channel %s not found or the bot cannot see it", name, cid)

    async def on_guild_join(self, guild):
        await self.auto_trust(guild)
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

    @staticmethod
    def is_leftover(c):
        """A command of an older version of this bot (/lol), recognised by its description."""
        return str(c.get("description", "")).startswith("League of Legends: champions, teams, ranks")

    async def sync_guild(self, guild, only_if_missing=False):
        """Add/update OUR commands in this guild without removing any other commands
        (a bulk sync would delete the commands of another program using the same bot).
        A top-level name that another program already uses (e.g. its own /help) is left alone."""
        try:
            existing = await self.http.get_guild_commands(self.application_id, guild.id)
            names = {c.get("name") for c in existing}
            ids = {c.get("name"): c.get("id") for c in existing}
            if not hasattr(self, "_global_names"):
                try:
                    everywhere = await self.http.get_global_commands(self.application_id)
                    for c in [c for c in everywhere if self.is_leftover(c)]:
                        await self.http.delete_global_command(self.application_id, c["id"])
                        everywhere.remove(c)
                    self._global_names = {c.get("name") for c in everywhere}
                except Exception:
                    self._global_names = set()
            owned = self.owned_commands()
            mine = []
            home = self.is_trusted(guild)
            # remove commands we added before: all of them where the bot has no business, else those that no longer exist
            now = {c.name for c in self.tree.get_commands()} if home else set()
            for c in list(existing):
                if (c.get("name") in owned or self.is_leftover(c)) and c.get("name") not in now:
                    await self.http.delete_guild_command(self.application_id, guild.id, c["id"])
                    names.discard(c.get("name"))
                    log.info("Removed the old command /%s from %s", c.get("name"), guild.name)
            for command in self.tree.get_commands():
                if not home:
                    continue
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
            self.command_ids[guild.id] = {c.name: ids[c.name] for c in mine if ids.get(c.name)}   # for clickable commands
            if only_if_missing and all(c.name in names for c in mine):
                return True
            for command in mine:
                made = await self.http.upsert_guild_command(self.application_id, guild.id, command.to_dict(self.tree))
                if made and made.get("id"):
                    self.command_ids[guild.id][command.name] = made["id"]
            if not owned.issuperset(c.name for c in mine):
                self.save_owned(owned | {c.name for c in mine})
            log.info("Slash commands (%s) registered in %s", " ".join("/" + c.name for c in mine), guild.name)
            return True
        except Exception:
            log.exception("Could not register slash commands in %s", guild.name)
            return False

    async def command_watchdog(self):
        """Register commands at start, then re-add them if something removed them."""
        await self.wait_until_ready()
        self.find_home_guild()
        first = True
        while not self.is_closed():
            done = True
            for guild in list(self.guilds):
                if first:
                    await self.auto_trust(guild)
                done = await self.sync_guild(guild, only_if_missing=not first) and done
            gone = self.owned_commands() - {c.name for c in self.tree.get_commands()}
            if first and done and gone:      # removed everywhere: those names aren't ours any more
                self.save_owned(self.owned_commands() - gone)
            first = False
            await asyncio.sleep(600)

    # ---- permissions
    def is_home(self, guild):
        """Is this the bot's own Discord server? Owners and admins of any OTHER server the bot is in get
        no power over the game server or the container: there only the public commands exist."""
        gid = getattr(guild, "id", guild)
        return bool(gid) and gid == self.cfg.home_guild

    def find_home_guild(self):
        """HOME_GUILD_ID not set yet: it's the server with the bot's channels, or the only server it is in."""
        if self.cfg.home_guild:
            return
        home = None
        c = self.cfg
        for cid in (c.console_channel, c.chat_channel, c.shell_channel, c.info_channel, c.backup_channel,
                    c.mc_console_channel, c.mc_chat_channel, c.mc_info_channel, c.mc_backup_channel):
            channel = self.get_channel(cid) if cid else None
            if channel is not None and getattr(channel, "guild", None):
                home = channel.guild
                break
        if home is None and len(self.guilds) == 1:
            home = self.guilds[0]
        if home is None:
            log.warning("The bot is in %d Discord servers and HOME_GUILD_ID is not set: game and bot commands are "
                        "off until you set HOME_GUILD_ID in config.env", len(self.guilds))
            return
        c.home_guild = home.id
        c.save("HOME_GUILD_ID", home.id)
        log.info("Home Discord server: %s (%s)", home.name, home.id)

    def write_guild_settings(self):
        data = {str(g): s.as_dict() for g, s in self.guild_settings.items() if s.as_dict()}
        try:
            write_small(os.path.join(APP_DIR, GuildSettings.FILE), json.dumps(data, indent=1))
        except OSError:
            log.warning("Could not save the server settings", exc_info=True)

    def gs(self, guild):
        """Settings (channels, admin role) of this Discord server: config.env for the home server."""
        gid = getattr(guild, "id", guild)
        if not gid or self.is_home(gid):
            return self.cfg
        if gid not in self.guild_settings:
            self.guild_settings[gid] = GuildSettings(gid, {}, self.write_guild_settings)
        return self.guild_settings[gid]

    def all_settings(self):
        """Settings of every server where all commands work: the home server first."""
        out = [self.cfg]
        for gid in sorted(self.cfg.allowed_guilds or self.cfg.trusted_guilds):
            if not self.is_home(gid) and self.get_guild(gid) is not None:
                out.append(self.gs(gid))
        return out

    def channels(self, attr, name):
        """This kind of channel (console, chat…) in every server that has one."""
        out, seen = [], set()
        for st in self.all_settings():
            cid = getattr(st, attr, 0)
            if cid and cid not in seen:
                seen.add(cid)
                ch = self.channel(cid, name)
                if ch is not None:
                    out.append(ch)
        return out

    async def auto_trust(self, guild):
        """All commands in a server the bot's owner is a member of; elsewhere only the public ones."""
        if self.cfg.allowed_guilds or self.is_trusted(guild) or not self.owner_ids:
            return
        for uid in self.owner_ids:
            try:
                await guild.fetch_member(uid)
            except discord.HTTPException:
                continue
            self.cfg.trusted_guilds.add(guild.id)
            self.cfg.save("TRUSTED_GUILD_IDS", ",".join(str(g) for g in sorted(self.cfg.trusted_guilds)))
            log.info("All commands on in %s (%s): the bot's owner is a member", guild.name, guild.id)
            return

    def is_trusted(self, guild):
        """The home server, or another server the bot's owner opened up: all commands work there."""
        gid = getattr(guild, "id", guild)
        if self.cfg.allowed_guilds:
            return gid in self.cfg.allowed_guilds
        return self.is_home(gid) or (bool(gid) and gid in self.cfg.trusted_guilds)

    def is_owner(self, user):
        """The bot's owner, or the owner of the bot's home Discord server."""
        if user.id in self.owner_ids:
            return True
        return isinstance(user, discord.Member) and self.is_home(user.guild) and user.guild.owner_id == user.id

    def is_setup_admin(self, user):
        """May set up THIS server's channels and admin role: its owner or an Administrator."""
        if self.is_owner(user):
            return True
        return isinstance(user, discord.Member) and self.is_trusted(user.guild) and (
            user.guild.owner_id == user.id or user.guild_permissions.administrator)

    def is_home_admin(self, user):
        """May change things that affect every server (status line…): Administrator in the home server."""
        return self.is_owner(user) or (isinstance(user, discord.Member) and self.is_home(user.guild)
                                       and user.guild_permissions.administrator)

    def is_admin(self, member):
        if self.is_setup_admin(member):
            return True
        if not isinstance(member, discord.Member) or not self.is_trusted(member.guild):
            return False
        role = self.gs(member.guild).admin_role
        if role:
            return any(r.id == role for r in member.roles)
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
        relay = any(st.chat_channel for st in self.all_settings())
        m = CHAT_RE.search(line)
        if m:
            if m.group("src") == "-non-player-" or m.group("eid") == "-1":
                return  # server messages, including our own relayed Discord chat
            self.stats.event("chat", m.group("name"))
            if not relay or (m.group("to").lower() != "global" and not self.cfg.relay_all_chat):
                return
            tag = "" if m.group("to").lower() == "global" else "*(%s)* " % m.group("to")
            self.chat_events.append(("chat", "%s**%s**: %s" % (tag, esc(m.group("name")), esc(m.group("msg")))))
            return
        m = GMSG_RE.search(line)
        if m:
            d = PLAYER_EVENT_RE.match(m.group("msg"))
            if d and d.group(2) not in ("joined the game", "left the game"):
                self.stats.event("death", d.group(1), d.group(3) or None)
            if relay:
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
        consoles = self.channels("console_channel", "console")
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
        for console in consoles if embeds else ():
            try:
                await send_embeds(console, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the console channel %s", console.id, exc_info=True)

    async def flush_chat(self):
        if not self.chat_events:
            return
        events = list(self.chat_events)
        self.chat_events.clear()
        chats = self.channels("chat_channel", "chat")
        if not chats:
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
        for chat in chats:
            try:
                await send_embeds(chat, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the chat channel %s", chat.id, exc_info=True)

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
        ch = self.channel(self.shell_out or self.cfg.shell_channel, "shell")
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
        "offline": ("\U0001F534 7 Days: offline", "dnd"),
        "starting": ("\U0001F7E1 7 Days: starting…", "idle"),
        "stuck": ("\U0001F534 7 Days: stuck while starting", "dnd"),
        "repairing": ("\U0001F6E0 7 Days: repairing the world…", "idle"),
        "updating": ("\u2B07 7 Days: updating…", "idle"),
    }

    def taking_a_break(self):
        """7 Days to Die is off on purpose (its container is off), or off while people play Minecraft:
        then its status isn't the bot's status."""
        state = self.server_state()
        return state == "off" or (state == "offline" and self.mc is not None and self.mc.state == "ready")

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
        """[(kind, text)]: short facts for the status line. Every text starts with the game it's about."""
        props = xml_props(find_server_config(self.cfg))
        out, get, stats = [], props.get, self.stats
        resting = self.taking_a_break()

        def add(kind, text):
            out.append(("7dtd " + kind, "\U0001F9DF 7 Days: " + text))
        total, _ = parse_players(self._lp_cache) if self._lp_cache else (0, [])
        if total:
            add("online", "%d/%s online now" % (total, get("ServerMaxPlayerCount", "?")))
        day, clock = self._game_time
        if day and not resting:
            freq = int(get("BloodMoonFrequency") or 7) or 7
            left = (freq - day % freq) % freq
            add("day", "blood moon TONIGHT" if left == 0 else "day %d, blood moon in %d day%s" % (
                day, left, "" if left == 1 else "s"))
        if not resting:
            if self.cfg.server_address:
                add("join", "join at %s" % self.cfg.server_address)
            if self.watch.ready_at and self.server_state() == "ready" and time.time() - self.watch.ready_at > 3600:
                add("up", "up for %s" % ago(time.time() - self.watch.ready_at))
            if get("LootRespawnDays"):
                add("loot", "loot respawns every %s days" % get("LootRespawnDays"))
            if get("DayNightLength"):
                add("length", "a day lasts %s minutes" % get("DayNightLength"))
        players = stats.data.get("players", {}).values()
        for key, text in (("zombies", "%s zombies killed"), ("deaths", "%s deaths")):
            n = sum(p.get(key, 0) for p in players)
            if n:
                add(key, text % format(n, ","))
        played = sum(p.get("time", 0) for p in players)
        if played > 3600:
            add("time", "%s played in total" % ago(played))
        for key, text, show in (("zombies", "most kills: %s (%s)", lambda v: format(v, ",")),
                                ("time", "most time: %s (%s)", ago), ("deaths", "most deaths: %s (%s)", str)):
            for who in stats.top(key, 1):
                add("top " + key, text % (who["name"], show(who[key])))
        if stats.data.get("peak"):
            add("peak", "record of %d online" % stats.data["peak"])
        if self.mc is not None:
            out.extend(("mc " + kind, "⛏ Minecraft: " + text) for kind, text in self.mc.status_facts())
        return [(kind, text[:128]) for kind, text in out]

    def pick_status_fact(self):
        cands = self.status_candidates()
        if not cands:
            return "\U0001F44B /%s shows what I can do" % self.cfg.help_command
        fresh = [c for c in cands if c[0] not in self._status_recent] or cands
        kind, text = random.choice(fresh)
        self._status_recent.append(kind)     # don't repeat the same fact soon
        return text

    async def refresh_status(self):
        if not self.is_ready():
            return
        if not self.cfg.status_facts:
            if self._status_shown is not None:
                self._status_shown = None
                await self.change_presence(status=discord.Status.online, activity=None)
            return
        state = "ready" if self.taking_a_break() else self.server_state()
        if state == "ready":
            if (self._status_state != "ready" or not self._status_text
                    or time.time() - self._status_at >= self.cfg.status_minutes * 60):
                self._status_text, self._status_at = self.pick_status_fact(), time.time()
            text, status = self._status_text, "online"
        else:
            text, status = self.STATUS_BY_STATE.get(state, ("\u2754 7 Days: status unknown", "idle"))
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
        installed, branch = await game_manifest(self.cfg)
        branch = self.cfg.steam_branch or branch
        async with self.steam_lock:
            latest = await latest_build(self.cfg, branch)
        return installed, latest, branch

    async def update_check_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(180)
        while not self.is_closed():
            hours = self.cfg.update_check_hours
            if hours > 0 and self.cfg.steamcmd and self.cfg.server_dir and not self.updating \
                    and not (GAME and not GAME.connected):
                try:
                    installed, latest, branch = await self.check_for_update()
                    if latest and installed and int(latest) > int(installed) and latest != self._notified_build:
                        self._notified_build = latest
                        for ch in self.channels("console_channel", "console"):
                            await ch.send(embed=embed(
                                "\U0001F195 Game update available",
                                "A new version of 7 Days to Die is out (branch `%s`).\n"
                                "Installed build **%s** → new build **%s**\n\n"
                                "Run `/%s update` to install it." % (branch, installed, latest, self.cfg.command_name),
                                TEAL))
                except Exception:
                    log.warning("Update check failed", exc_info=True)
            await asyncio.sleep(max(hours, 0.5) * 3600)

    async def cached(self, key, max_age, make):
        """Reuse a recent answer: with 100+ users, the same question shouldn't hit the game console 100 times."""
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        value = await make()
        self._cache[key] = (time.monotonic(), value)
        return value

    async def console_lines_cached(self, command, max_age=10):
        return await self.cached(("console", command), max_age,
                                 lambda: self.telnet.run_command(command, quiet=True))

    async def check_guild(self, inter):
        """Second lock (the commands aren't even registered there): game and bot commands only in the home server."""
        root = inter.command.root_parent or inter.command if inter.command else None
        if root is None or self.is_trusted(inter.guild):
            return True
        if inter.user.id in self.owner_ids and not self.cfg.allowed_guilds:
            return True
        await inter.response.send_message(embed=err_embed("This bot doesn't work in this server."), ephemeral=True)
        return False

    async def on_command_error(self, inter, error):
        """One friendly answer for any command that fails, instead of Discord's 'The application did not respond'."""
        if isinstance(error, app_commands.CommandOnCooldown):
            text, title = "Slow down a bit: try again in %d seconds." % (error.retry_after + 1), "Cooldown"
        elif isinstance(error, app_commands.CheckFailure):
            text, title = "You can't use this command here.", "No permission"
        else:
            original = getattr(error, "original", error)
            log.error("Command /%s failed", getattr(inter.command, "qualified_name", "?"), exc_info=original)
            text, title = "Something went wrong while running that command. The admins can see the details in " \
                          "the bot's log.", "Command failed"
        try:
            if inter.response.is_done():
                await inter.followup.send(embed=err_embed(text, title), ephemeral=True)
            else:
                await inter.response.send_message(embed=err_embed(text, title), ephemeral=True)
        except discord.HTTPException:
            pass

    async def game_version(self):
        if not self.telnet.connected:
            return None
        hit = self._cache.get("version")
        if hit and time.monotonic() - hit[0] < 600:
            return hit[1]
        version = await self._read_version()
        self._cache["version"] = (time.monotonic(), version)
        return version

    async def _read_version(self):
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
            await game_shell(self.cfg, "stop")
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
            rc, out = await game_shell(c, "update", timeout=3600)
            lines = out.splitlines()[-15:]
            started = None
            if was_running and c.start_cmd and not self.telnet.connected:
                await game_shell(c, "start")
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

        backup = await GAME.call("config_backup") if GAME else backup_server_config(c)
        await self.backup_before_update(report)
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
            rc, lines = await steam_update(c, branch, force, on_line)
        ok = any("Success! App '%s'" % APP_ID in l for l in lines)
        restored = await GAME.call("config_restore", name=os.path.basename(backup or "-")) if GAME \
            else restore_server_config(c, backup)
        new_build, _ = await game_manifest(c)
        if not ok:
            hint = ""
            joined = " ".join(lines).lower()
            if "0x202" in joined or "disk" in joined:
                hint = "\n\U0001F4A1 Probably not enough disk space in the container."
            elif "0x6" in joined or "timeout" in joined or "network" in joined:
                hint = "\n\U0001F4A1 Looks like a network problem. Try again in a few minutes."
            if was_running and c.start_cmd:
                await game_shell(c, "start")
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
                await game_shell(c, "start")
                details += "\n\n▶ The server is starting again. It needs 1-3 minutes; the console channel says when it's online."
            else:
                details += "\n\n⚠️ Start the server yourself (starting from Discord isn't set up)."
        for chat in self.channels("chat_channel", "chat"):
            try:
                await chat.send(embed=embed("\U0001F195 Server updated", "The server was updated to the newest version "
                                            "of 7 Days to Die%s." % (" and is starting again" if was_running else ""), TEAL))
            except discord.HTTPException:
                pass
        return embed("✅ Update installed", details, GREEN, footer=by_text)

    # ---- what's new
    CHANGELOG_FILE = "changelog-posted"  # the version whose changelog was posted last

    def changelog_channel_id(self, st):
        """Where a server gets what's new: the channel picked there. Not picked: the console channel in the home
        server, the chat channel in other servers (their members read that one)."""
        if st.changelog_channel:
            return st.changelog_channel
        return st.console_channel if st is self.cfg else st.chat_channel or st.console_channel

    def changelog_channels(self):
        out = {}
        for st in self.all_settings():
            ch = self.channel(self.changelog_channel_id(st), "changelog") or self.channel(st.console_channel, "console")
            if ch is not None:
                out[ch.id] = ch
        return list(out.values())

    def changelog_due(self):
        return read_small(os.path.join(APP_DIR, self.CHANGELOG_FILE)) != BOT_VERSION

    async def post_changelog(self):
        """After every update: say what's new, once."""
        if not self.changelog_due() or getattr(self, "_posting_changelog", False):
            return
        self._posting_changelog = True
        try:
            path = os.path.join(APP_DIR, self.CHANGELOG_FILE)
            embeds = changelog_embeds(read_small(path))
            sent = not embeds            # e.g. back on an older version: nothing to tell
            for ch in self.changelog_channels() if embeds else ():
                try:
                    await send_embeds(ch, embeds)
                    sent = True
                except discord.HTTPException:
                    log.warning("Could not post the changelog in channel %s", ch.id, exc_info=True)
            if sent:                     # no channel yet: try again at the next start
                write_small(path, BOT_VERSION)
        finally:
            self._posting_changelog = False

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
        if version == BOT_VERSION and self.changelog_due() and ch in self.changelog_channels():
            return      # the changelog, posted there in a moment, says the same and more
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
                                "The bot restarts in a moment and then posts what's new." if auto else
                                "%s\n\nRun `/%s update` to install it." % (notes or "*(no notes)*", self.cfg.bot_command),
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
        return GAME.watching if GAME else self.gamelog.path is not None

    def on_game_watch(self, data):
        """The helper next to the game follows the log: take over what it knows (first message = after connecting)."""
        w = self.watch
        if data.get("started_at") != w.started_at:
            w.slow_warned = False
        for k in WATCH_FIELDS:
            if k in data:
                setattr(w, k, data[k])
        if w.state == "stuck":           # also when it got stuck while we weren't looking; reported only once
            self.on_watch_event("stuck", {"why": "region", "files": list(w.region_errors)} if w.region_errors
                                else {"why": "kicks"}, True)
        elif w.state == "offline":
            asyncio.get_running_loop().create_task(self.refresh_info())

    def ctl(self):
        return GameControl(self.cfg, self.telnet)

    def server_state(self):
        if self.repairing:
            return "repairing"
        if self.updating:
            return "updating"
        if GAME and not GAME.connected:
            return "ready" if self.telnet.connected else "off" if GAME.off else "offline"
        if self.watch_active() and self.watch.state != "unknown":
            return self.watch.state
        return "ready" if self.telnet.connected else "offline"

    async def post_console(self, e):
        """Post in every console channel; returns the home server's message (for later edits)."""
        first = None
        for ch in self.channels("console_channel", "console"):
            try:
                msg = await ch.send(embed=e)
                first = first or msg
            except discord.HTTPException:
                log.warning("Could not post to the console channel", exc_info=True)
        return first

    async def log_loop(self):
        if GAME:
            return                       # the helper next to the game follows the log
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
            if not self.repairing:
                addr = self.cfg.server_address
                port = xml_props(find_server_config(self.cfg)).get("ServerPort", "26900")
                for chat in self.channels("chat_channel", "chat"):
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
            key = (self.watch.started_at, tuple(info.get("files", ())))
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
            if GAME:
                rep = await GAME.call("repair", progress=progress, allow_reset=allow_reset,
                                      only_restorable=only_restorable)
            else:
                rep = await repair_world(self.cfg, self.ctl(), self.watch, pump, progress, allow_reset,
                                         only_restorable)
        except GameUnreachable as ex:
            rep = {"error": str(ex)}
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
            if GAME:
                rep = await GAME.call("restore", progress=progress, name=backup["name"], only_damaged=only_damaged,
                                      allow_reset=allow_reset)
            else:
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
        if GAME and not GAME.connected:
            raise GameUnreachable(GAME.why())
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
        for ch in self.channels("backup_channel", "backups"):
            await self.publish_backup_in(ch, b, by_text, True)

    async def publish_backup_in(self, ch, b, by_text, may_upload):
        n = len(list_backups(self.cfg))
        text = "Size **%s** · %d backup(s) kept on the server" % (human_size(b["size"]), n)
        if b["damaged"]:
            text += "\n⚠️ Damaged files in this backup (not used for repairs): %s" % ", ".join(
                "`%s`" % d for d in b["damaged"])
        limit = getattr(getattr(ch, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024
        part = max(limit - 512 * 1024, 1024 * 1024)
        parts = -(-b["size"] // part)
        upload = may_upload and self.cfg.backup_upload and parts <= self.cfg.backup_upload_max_parts
        if may_upload and self.cfg.backup_upload and not upload:
            text += ("\n\U0001F4E6 Too big to upload here (%d files of %s; the limit is %d). It's kept on the server."
                     % (parts, human_size(part), self.cfg.backup_upload_max_parts))
        elif upload and parts > 1:
            text += "\n\U0001F4E6 Uploaded in %d parts. To use it: download all parts and join them (`cat %s.part* > %s`)." % (
                parts, b["name"], b["name"])
        try:
            await ch.send(embed=embed("\U0001F4BE World backup", "`%s`\n%s" % (b["name"], text), TEAL,
                                      footer=by_text or "automatic backup"))
            if upload:
                async for i, data in backup_chunks(b, part):
                    fname = b["name"] if parts == 1 else "%s.part%d" % (b["name"], i)
                    await ch.send(file=discord.File(io.BytesIO(data), filename=fname))
        except (discord.HTTPException, OSError, RuntimeError) as ex:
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
                if GAME and not GAME.connected:      # switched off or unreachable: nothing to check
                    await asyncio.sleep(30)
                    continue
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
        try:
            if GAME:
                total, free = GAME.last_snap["disk"]
            else:
                du = shutil.disk_usage(find_save_dir(self.cfg) or self.cfg.server_dir or "/")
                total, free = du.total, du.free
        except (OSError, KeyError, TypeError):
            return
        used = 100.0 * (total - free) / total
        if used >= self.cfg.disk_warn_percent and time.time() - self._disk_warned_at > 12 * 3600:
            self._disk_warned_at = time.time()
            await self.post_console(embed("\U0001F4BD Disk almost full", (
                "The game's disk is **%.0f%%** full (%s free).\nA full disk can damage the world while it saves. "
                "Make the container's disk bigger: Proxmox → the container → Resources → Root Disk → Volume Action → "
                "Resize.") % (used, human_size(free)), ORANGE))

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
        day, hour = self._game_time[0], None
        try:
            hour = int(str(self._game_time[1]).split(":")[0])
        except ValueError:
            pass
        bloodmoon = False
        if day and hour is not None:
            freq = int(xml_props(find_server_config(self.cfg)).get("BloodMoonFrequency") or 7) or 7
            bloodmoon = (day % freq == 0 and hour >= 22) or (day > 1 and (day - 1) % freq == 0 and hour < 4)
        if self.stats.update(self._lp_cache, day, hour, bloodmoon):
            self.players_since_backup = True
        if time.time() - self._version_at > 1800:
            self._version_at = time.time()
            self._version = await self.game_version()

    def state_look(self):
        """(label, colour) of the 7 Days to Die server right now"""
        return {
            "ready": ("\U0001F7E2 Online", GREEN), "starting": ("\U0001F7E1 Starting…", YELLOW),
            "stuck": ("\U0001F534 Stuck while starting", RED), "offline": ("⚫ Offline", SLATE),
            "off": ("\U0001F4A4 Switched off", SLATE),
            "repairing": ("\U0001F6E0 Being repaired", ORANGE), "updating": ("⬇ Updating", BLURPLE),
        }.get(self.server_state(), ("❔ Unknown", SLATE))

    def build_info_embed(self):
        c = self.cfg
        props = xml_props(find_server_config(c))
        state = self.server_state()
        label, colour = self.state_look()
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
        e = None
        for c in self.all_settings():
            if not c.info_channel:
                continue
            ch = self.get_channel(c.info_channel)
            if ch is None:
                continue
            e = e or self.build_info_embed()
            try:
                await self.refresh_info_in(c, ch, e)
            except discord.HTTPException:
                log.warning("Could not update the info display", exc_info=True)

    async def refresh_info_in(self, c, ch, e):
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
        if GAME and not GAME.connected:
            return err_embed(GAME.why(), "Can't check the server")
        if GAME:
            report = await GAME.call("diagnose", telnet_up=self.telnet.connected)
        else:
            report = await asyncio.get_running_loop().run_in_executor(
                None, diagnosis_report, self.cfg, self.watch, self.telnet.connected)
        if not self.cfg.anthropic_key:
            return embed("\U0001FA7A Server check", "Add `ANTHROPIC_API_KEY` to the settings to also get Claude's "
                         "explanation (see the guide).", BLURPLE, output=report.splitlines()[-25:])
        title, text = await ask_claude(self.cfg, report, question)
        return embed(title, text[:EMBED_TEXT_LIMIT], TEAL,
                     footer="Claude can make mistakes · logs are sent without IPs, player IDs or passwords")

    # ---- switching the containers on and off
    async def wake_game(self):
        """Make sure the game's container is on and the helper there answers. -> error text or None"""
        if not GAME or GAME.connected:
            return None
        if self.power is not None and self.power.can("game") and await self.power.refresh("game") == "stopped":
            err = await self.power.switch_on("game")
            if err:
                return err
        return None if await GAME.wait_ready(120) else GAME.why()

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
        if not message.guild or not self.is_trusted(message.guild):
            return
        st = self.gs(message.guild)
        if cid == st.shell_channel:
            await self.handle_shell_input(message)
        elif cid == st.console_channel:
            await self.handle_console_input(message)
        elif cid == st.chat_channel:
            await self.handle_chat_input(message)
        elif self.mc is not None and cid == st.mc_console_channel:
            await self.mc.handle_console_input(message)
        elif self.mc is not None and cid == st.mc_chat_channel:
            await self.mc.handle_chat_input(message)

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

    CHAT_LIMIT = (5, 15)          # at most 5 messages per 15 seconds per person into the game
    GAME_TAGS_RE = re.compile(r"\[[^\[\]]{0,24}\]")   # [ff0000] colours, [-], [b], [url=…] … in game chat

    def chat_allowed(self, user_id):
        n, seconds = self.CHAT_LIMIT
        now = time.monotonic()
        recent = [t for t in self._chat_times.get(user_id, []) if now - t < seconds]
        if len(recent) >= n:
            self._chat_times[user_id] = recent
            return False
        recent.append(now)
        self._chat_times[user_id] = recent
        if len(self._chat_times) > 2000:            # forget people who stopped chatting
            self._chat_times = {k: v for k, v in self._chat_times.items() if v and now - v[-1] < seconds}
        return True

    async def handle_chat_input(self, message):
        text = " ".join(self.GAME_TAGS_RE.sub("", message.clean_content).split())
        if message.attachments:
            text = (text + " (attachment)").strip()
        if not text:
            return
        if not self.chat_allowed(message.author.id):
            try:
                await message.add_reaction("\u23F3")      # too fast: not sent to the game
            except discord.HTTPException:
                pass
            return
        name = " ".join(self.GAME_TAGS_RE.sub("", message.author.display_name).split())[:32] or "someone"
        line = self.cfg.chat_format.replace("{name}", name).replace("{message}", text[:300])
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
        self.shell_out = message.channel.id       # the output goes back to this server's shell channel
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
