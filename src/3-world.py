# --------------------------------------------------------------------------- world: startup watch, backups, repair
import fcntl
import glob
import hashlib
import io
import json
import tarfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
UPD_DIR = os.path.join(APP_DIR, "updates")

GAME_BINARY = b"7DaysToDieServer.x86_64"
LOGLINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+[\d.]+\s+([A-Z]{3})\s?(.*)$")
REGION_NAME_RE = re.compile(r"^r\.-?\d+\.-?\d+\.7rg$")
REGION_ERR_RE = re.compile(r"Incorrect region file header!?\s*(\S+\.7rg)")
INIT_KICK_RE = re.compile(r"Kicking player \(Server is still initializing\)")
LEFTOVER_RE = re.compile(r"^error_backup_.*|.*\.bak$")
BACKUP_RE = re.compile(r"^world-(\d{8}-\d{6})(?:-([a-z-]+))?\.tar\.gz$")
LP_LINE_RE = re.compile(r"^\s*\d+\. id=(\d+), (.*?), pos=\((.*?)\), rot=\(.*?\), (.*)$")
PRIVATE_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def ts_to_epoch(ts):
    try:
        return time.mktime(time.strptime(ts, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return time.time()


def ago(seconds):
    seconds = int(max(seconds, 0))
    if seconds < 90:
        return "%ds" % seconds
    if seconds < 5400:
        return "%dm" % (seconds // 60)
    if seconds < 172800:
        return "%dh %dm" % (seconds // 3600, seconds % 3600 // 60)
    return "%dd %dh" % (seconds // 86400, seconds % 86400 // 3600)


# ---- game process / files

def game_pids():
    pids = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == str(os.getpid()):
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                if GAME_BINARY in f.read().split(b"\0")[0]:
                    pids.append(int(pid))
        except OSError:
            pass
    return pids


def game_process_running():
    """True if the 7 Days to Die server process runs (here, or in the game's own container)."""
    if GAME:
        return GAME.running
    return bool(game_pids())


def game_user_ids(cfg):
    try:
        pw = pwd.getpwnam(cfg.game_user or "root")
        return pw.pw_uid, pw.pw_gid, pw.pw_dir
    except KeyError:
        return 0, 0, "/root"


def chown_tree(cfg, path):
    """Give restored files the owner of the folder they're in (the game's user)."""
    if os.geteuid() != 0:
        return
    try:
        st = os.stat(os.path.dirname(path.rstrip("/")))
        uid, gid = st.st_uid, st.st_gid
    except OSError:
        uid, gid, _ = game_user_ids(cfg)
    for root, dirs, files in os.walk(path):
        for n in [root] + [os.path.join(root, x) for x in dirs + files]:
            try:
                os.lchown(n, uid, gid)
            except OSError:
                pass


def find_server_config(cfg):
    if GAME:
        return GAME.get("config")
    for p in (cfg.server_config_file, os.path.join(cfg.server_dir, "serverconfig.xml") if cfg.server_dir else ""):
        if p and os.path.isfile(p):
            return p
    return None


def xml_props(path):
    """All <property name=".." value=".."/> of serverconfig.xml (commented-out ones skipped)."""
    if GAME:
        return GAME.get("props", {})
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
    except OSError:
        return {}
    return {m.group(1): m.group(2) for m in re.finditer(r'<property\s+name="([^"]+)"\s+value="([^"]*)"', text)}


def find_save_dir(cfg, hint=None):
    """The folder of the world save (…/Saves/<World>/<GameName>), which holds Region/."""
    if GAME:
        return GAME.get("save")
    if cfg.save_dir:
        return cfg.save_dir
    if hint:
        d = os.path.dirname(os.path.dirname(hint))
        if os.path.isdir(os.path.join(d, "Region")):
            return d
    props = xml_props(find_server_config(cfg))
    name = props.get("GameName") or "MyGame"
    world = props.get("GameWorld") or ""
    bases = []

    def absolute(p):
        return p if os.path.isabs(p) else os.path.join(cfg.server_dir or "/", p)
    if props.get("SaveGameFolder"):
        bases.append(absolute(props["SaveGameFolder"]))
    if props.get("UserDataFolder"):
        bases.append(os.path.join(absolute(props["UserDataFolder"]), "Saves"))
    homes = [game_user_ids(cfg)[2]]
    for owned in (find_server_config(cfg), cfg.server_dir):
        try:
            homes.append(pwd.getpwuid(os.stat(owned).st_uid).pw_dir)
        except (TypeError, OSError, KeyError):
            pass
    for h in dict.fromkeys(homes):
        bases.append(os.path.join(h, ".local", "share", "7DaysToDie", "Saves"))
    for b in bases:
        if world and world.upper() != "RWG" and os.path.isdir(os.path.join(b, world, name, "Region")):
            return os.path.join(b, world, name)
        found = [d for d in glob.glob(os.path.join(glob.escape(b), "*", glob.escape(name)))
                 if os.path.isdir(os.path.join(d, "Region"))]
        if found:
            return max(found, key=os.path.getmtime)
    return None


def find_log_file(cfg):
    if cfg.log_file:
        return cfg.log_file
    for pid in game_pids():
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                args = [a.decode(errors="replace") for a in f.read().split(b"\0")]
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            continue
        for i, a in enumerate(args):
            if a == "-logfile" and i + 1 < len(args):
                return args[i + 1] if os.path.isabs(args[i + 1]) else os.path.join(cwd, args[i + 1])
    if cfg.server_dir:
        logs = glob.glob(os.path.join(glob.escape(cfg.server_dir), "output_log*.txt"))
        if logs:
            return max(logs, key=os.path.getmtime)
    return None


# ---- damaged world files

def region_problem(path):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:
        return "can't be read"
    if size == 0:
        return "empty"
    if not head.startswith(b"7rg"):
        return "damaged header"
    return None


def scan_save(save_dir, reported=()):
    """-> ({file: why}, [leftover files]) for the world's Region folder."""
    region = os.path.join(save_dir, "Region")
    damaged, leftovers = {}, []
    try:
        names = sorted(os.listdir(region))
    except OSError:
        return damaged, leftovers
    for f in names:
        p = os.path.join(region, f)
        if not os.path.isfile(p):
            continue
        if REGION_NAME_RE.match(f):
            why = region_problem(p)
            if why:
                damaged[f] = why
        elif LEFTOVER_RE.match(f):
            leftovers.append(f)
    for path in reported:
        f = os.path.basename(path)
        if f not in damaged and os.path.exists(os.path.join(region, f)):
            damaged[f] = "the game said it's damaged"
    return damaged, leftovers


class RepairLock:
    """One repair/restore at a time, also between the bot and `7dtd repair` in a shell."""

    def __init__(self):
        self.f = None

    def acquire(self):
        os.makedirs(UPD_DIR, exist_ok=True)
        self.f = open(os.path.join(UPD_DIR, ".world-lock"), "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def release(self):
        if self.f:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
            self.f = None


# ---- backups

def backup_folder(cfg):
    if GAME:
        return GAME.get("backup_folder", "")
    return cfg.backup_dir or os.path.join(APP_DIR, "world-backups")


def list_backups(cfg):
    """Newest first: [{'path','name','time','size','tag','damaged'}]"""
    if GAME:
        return list(GAME.get("backups", []))
    folder = backup_folder(cfg)
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        m = BACKUP_RE.match(n)
        if not m:
            continue
        p = os.path.join(folder, n)
        info = {}
        try:
            with open(p + ".json", encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            pass
        try:
            size = os.path.getsize(p)
        except OSError:
            continue
        out.append({"path": p, "name": n, "time": ts_to_epoch(time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.strptime(m.group(1), "%Y%m%d-%H%M%S"))),
            "size": size, "tag": m.group(2) or "", "damaged": info.get("damaged", []),
            "keep": bool(info.get("keep")), "checked": "damaged" in info})
    return sorted(out, key=lambda b: b["name"][7:22], reverse=True)


async def make_backup(cfg, save_dir, tag="", prune=True):
    """tar.gz of the whole save folder. -> backup dict"""
    if GAME:
        return await GAME.call("backup", tag=tag, prune=prune)
    folder = backup_folder(cfg)
    os.makedirs(folder, exist_ok=True)
    damaged, _ = scan_save(save_dir)
    name = "world-%s%s.tar.gz" % (time.strftime("%Y%m%d-%H%M%S"), "-" + tag if tag else "")
    final = os.path.join(folder, name)
    tmp = os.path.join(folder, "." + name + ".part")
    parent, base = os.path.split(save_dir.rstrip("/"))
    args = ["tar", "-C", parent, "-I", "gzip -1", "-cf", tmp, base]
    if shutil.which("ionice"):
        args = ["ionice", "-c3"] + args
    if shutil.which("nice"):
        args = ["nice", "-n", "10"] + args
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    # tar exits 1 when a file changed while it was read (the game saving): the archive is still usable
    if proc.returncode not in (0, 1) or not os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("tar failed: %s" % err.decode(errors="replace").strip()[-300:])
    os.replace(tmp, final)
    with open(final + ".json", "w", encoding="utf-8") as f:
        json.dump({"save_dir": save_dir, "damaged": sorted(damaged), "made": time.time()}, f)
    if prune:
        prune_backups(cfg)
    return {"path": final, "name": name, "size": os.path.getsize(final), "damaged": sorted(damaged),
            "time": time.time(), "tag": tag}


async def keep_backup(backup, keep):
    if GAME:
        await GAME.call("keep", name=backup["name"], keep=bool(keep))
    else:
        set_backup_keep(backup, keep)


async def delete_backup(backup):
    if GAME:
        await GAME.call("delete", name=backup["name"])
    else:
        remove_backup(backup)


def remove_backup(backup):
    os.remove(backup["path"])
    try:
        os.remove(backup["path"] + ".json")
    except OSError:
        pass


def set_backup_keep(backup, keep):
    """Mark a backup as one to keep forever (a known-good world), or not."""
    p = backup["path"] + ".json"
    try:
        with open(p, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        info = {}
    info["keep"] = bool(keep)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(p + ".tmp", p)


def backup_label(b):
    """Short one-line description for lists and menus."""
    return "%s%s · %s ago · %s%s · %s" % (
        "\U0001F4CC " if b.get("keep") else "", time.strftime("%d %b %H:%M", time.localtime(b["time"])),
        ago(time.time() - b["time"]), human_size(b["size"]), " · " + b["tag"] if b["tag"] else "",
        "\u26A0 %d damaged" % len(b["damaged"]) if b["damaged"] else "\u2705 clean" if b.get("checked", True) else "?")


def prune_backups(cfg):
    """Keep the newest BACKUP_KEEP, plus one per day for a week, plus the newest 3 safety backups,
    plus every backup marked to keep."""
    items = [b for b in list_backups(cfg) if not b.get("keep")]
    plain = [b for b in items if not b["tag"]]
    safety = [b for b in items if b["tag"]]
    keep = {b["path"] for b in plain[:max(cfg.backup_keep, 1)]}
    days = set()
    for b in plain:
        day = time.strftime("%Y%m%d", time.localtime(b["time"]))
        if day not in days and len(days) < 7:
            days.add(day)
            keep.add(b["path"])
    keep |= {b["path"] for b in safety[:3]}
    for b in items:
        if b["path"] not in keep:
            for p in (b["path"], b["path"] + ".json"):
                try:
                    os.remove(p)
                except OSError:
                    pass


def file_hash(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def restore_plan(cfg, names, save_dir=None, backups=None):
    """For each damaged region file: the newest backup with a healthy copy (or None).
    backups: only look in these (default: all, newest first).
    A copy identical to the damaged file is skipped (damage deeper than the header looks healthy otherwise)."""
    plan = {n: None for n in names}
    wanted = set(names)
    current = {n: file_hash(os.path.join(save_dir, "Region", n)) for n in names} if save_dir else {}
    for b in (list_backups(cfg) if backups is None else backups):
        if not wanted:
            break
        todo = wanted - set(b["damaged"])
        if not todo:
            continue
        try:
            with tarfile.open(b["path"], "r:gz") as t:
                for m in t:
                    base = os.path.basename(m.name)
                    if base in todo and m.isfile() and m.name.split("/")[-2:-1] == ["Region"] and m.size > 0:
                        f = t.extractfile(m)
                        data = f.read() if f else b""
                        if data.startswith(b"7rg") and hashlib.sha256(data).hexdigest() != current.get(base):
                            plan[base] = b
                            todo.discard(base)
                            wanted.discard(base)
        except (OSError, tarfile.TarError, EOFError):
            log.warning("Backup %s can't be read", b["name"])
    return plan


def restore_region_files(save_dir, plan):
    """Write the healthy copies from `plan` ({name: backup}) into the Region folder."""
    region = os.path.join(save_dir, "Region")
    by_backup = collections.defaultdict(set)
    for name, b in plan.items():
        if b:
            by_backup[b["path"]].add(name)
    done = []
    for path, names in by_backup.items():
        with tarfile.open(path, "r:gz") as t:
            for m in t:
                base = os.path.basename(m.name)
                if base in names and m.isfile() and m.name.split("/")[-2:-1] == ["Region"]:
                    tmp = os.path.join(region, "." + base + ".restore")
                    with t.extractfile(m) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(tmp, os.path.join(region, base))
                    names.discard(base)
                    done.append(base)
    return done


def move_aside(cfg, save_dir, names):
    """Move damaged/leftover files out of the world (kept in the backup folder, never deleted)."""
    if not names:
        return None
    dst = os.path.join(backup_folder(cfg), "damaged-files", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(dst, exist_ok=True)
    for n in names:
        try:
            shutil.move(os.path.join(save_dir, "Region", n), os.path.join(dst, n))
        except OSError:
            log.warning("Could not move %s", n, exc_info=True)
    return dst


async def restore_full(cfg, save_dir, backup):
    """Replace the whole save folder with the one in `backup`."""
    parent = os.path.dirname(save_dir.rstrip("/"))
    tmpd = os.path.join(parent, ".7dtd-restore-%d" % int(time.time()))
    os.makedirs(tmpd)
    try:
        proc = await asyncio.create_subprocess_exec("tar", "-xzf", backup["path"], "-C", tmpd,
                                                    stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError("tar failed: %s" % err.decode(errors="replace").strip()[-300:])
        tops = os.listdir(tmpd)
        if len(tops) != 1 or not os.path.isdir(os.path.join(tmpd, tops[0], "Region")):
            raise RuntimeError("that backup doesn't contain a world folder")
        old = save_dir.rstrip("/") + ".old-%d" % int(time.time())
        os.rename(save_dir, old)
        os.rename(os.path.join(tmpd, tops[0]), save_dir)
        chown_tree(cfg, save_dir)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def split_file(path, part_size):
    """Yield (index, bytes) chunks of a file."""
    with open(path, "rb") as f:
        i = 0
        while True:
            data = f.read(part_size)
            if not data:
                return
            i += 1
            yield i, data


# ---- watching the game log: starting / ready / stuck

class StartupWatch:
    """Reads game log lines and works out whether the server is starting, ready or stuck."""

    def __init__(self, on_event=None):
        self.on_event = on_event or (lambda kind, info, live: None)
        self.state = "unknown"      # unknown, starting, ready, stuck, offline
        self.runs = 0
        self.started_at = None
        self.ready_at = None
        self.region_errors = []
        self.init_kicks = 0
        self.errors = collections.deque(maxlen=40)
        self.slow_warned = False

    def _emit(self, kind, info, live):
        try:
            self.on_event(kind, info, live)
        except Exception:
            log.exception("watch event failed")

    def feed(self, line, live=True):
        m = LOGLINE_RE.match(line)
        msg = m.group(3).strip() if m else line.strip()
        when = ts_to_epoch(m.group(1)) if m else time.time()
        if m and msg == "StartGame":
            self.state, self.runs, self.started_at, self.ready_at = "starting", self.runs + 1, when, None
            self.region_errors, self.init_kicks, self.slow_warned = [], 0, False
            self.errors.clear()
            self._emit("starting", {}, live)
            return
        if m and msg.startswith("StartGame done"):
            if self.state in ("starting", "unknown"):
                self.state, self.ready_at = "ready", when
                self._emit("ready", {"took": when - (self.started_at or when)}, live)
            return
        if (m and m.group(2) in ("ERR", "EXC")) or msg.startswith("Exception"):
            self.errors.append(line.strip()[:400])
        r = REGION_ERR_RE.search(line)
        if r:
            if r.group(1) not in self.region_errors:
                self.region_errors.append(r.group(1))
                if self.state in ("starting", "unknown", "stuck"):
                    self.state = "stuck"
                    self._emit("stuck", {"why": "region", "files": list(self.region_errors)}, live)
            return
        if INIT_KICK_RE.search(line):
            self.init_kicks += 1
            if self.state == "starting" and when - (self.started_at or when) > 300:
                self.state = "stuck"
                self._emit("stuck", {"why": "kicks"}, live)

    def check_slow(self, minutes):
        if self.state == "starting" and not self.slow_warned and self.started_at \
                and time.time() - self.started_at > minutes * 60:
            self.slow_warned = True
            self._emit("slow", {"minutes": int((time.time() - self.started_at) // 60)}, True)


class GameLog:
    """Follows the game's log file (also across restarts, which start a new file)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.path = None
        self.ident = None
        self.pos = 0
        self.partial = b""
        self.head = b""
        self._found_at = 0.0

    def read_new(self):
        """-> (lines, replay). replay=True when a file is read from the start for the first time."""
        if self.path is None or time.monotonic() - self._found_at > 15:
            self.path, self._found_at = find_log_file(self.cfg), time.monotonic()
        if not self.path:
            return [], False
        try:
            st = os.stat(self.path)
        except OSError:
            return [], False
        replay = False
        ident = (self.path, st.st_ino)
        try:
            with open(self.path, "rb") as f:
                head = f.read(64)          # a rewritten file (same name, same inode) starts differently
        except OSError:
            return [], False
        if ident != self.ident or st.st_size < self.pos or (self.pos and head != self.head[:len(head)]):
            replay = self.ident is None        # first file we see: catch up quietly
            self.ident, self.pos, self.partial = ident, 0, b""
        self.head = head
        if st.st_size == self.pos:
            return [], replay
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(64 * 1024 * 1024 if replay else 4 * 1024 * 1024)
        self.pos += len(data)
        data = self.partial + data
        lines = data.split(b"\n")
        self.partial = lines.pop()
        return [l.decode("utf-8", "replace").rstrip("\r") for l in lines], replay


# ---- stopping / starting the game (shared by the bot and the `7dtd` shell command)

def game_unit(cfg):
    m = re.match(r"^\s*systemctl\s+start\s+(\S+)\s*$", cfg.start_cmd or "")
    return m.group(1) if m else None


async def telnet_oneshot(cfg, commands, wait=5):
    """Send console commands without the bot (used by the shell command)."""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(cfg.telnet_host, cfg.telnet_port), 5)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        await asyncio.sleep(1)
        if cfg.telnet_password:
            w.write((cfg.telnet_password + "\r\n").encode())
            await asyncio.sleep(1)
        for c in commands:
            w.write((c + "\r\n").encode())
            await w.drain()
            await asyncio.sleep(wait)
        return True
    except OSError:
        return False
    finally:
        w.close()


class GameControl:
    def __init__(self, cfg, telnet=None):
        self.cfg = cfg
        self.telnet = telnet

    async def wait_gone(self, seconds):
        for _ in range(seconds):
            if not game_process_running():
                return True
            await asyncio.sleep(1)
        return not game_process_running()

    async def stop(self, save=True):
        """save=True: save + clean shutdown. save=False (stuck start): stop it without letting it save."""
        if not game_process_running():
            return True
        unit = game_unit(self.cfg)
        if save:
            sent = False
            if self.telnet is not None and self.telnet.connected:
                try:
                    await self.telnet.run_command("saveworld", timeout=20)
                    await self.telnet.send("shutdown")
                    sent = True
                except Exception:
                    pass
            elif self.telnet is None:
                sent = await telnet_oneshot(self.cfg, ["saveworld", "shutdown"])
            if sent and await self.wait_gone(120):
                if unit:
                    await run_shell("systemctl stop %s" % unit, timeout=30)
                return True
            if self.cfg.stop_cmd:
                await run_shell(self.cfg.stop_cmd, timeout=240)
            elif unit:
                await run_shell("systemctl stop %s" % unit, timeout=240)
            if await self.wait_gone(30):
                return True
        # hard stop: for a server that is stuck (or ignores the shutdown)
        if unit:
            await run_shell("systemctl kill --signal=SIGKILL %s; systemctl stop %s" % (unit, unit), timeout=60)
        for pid in game_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        return await self.wait_gone(30)

    async def start(self):
        if not self.cfg.start_cmd:
            return 1, "START_CMD isn't set"
        return await run_shell(self.cfg.start_cmd)


async def wait_for_start(watch, runs_before, pump, timeout=1800):
    """After starting the game: -> 'ready' | 'stuck' | 'crashed' | 'timeout'"""
    end = time.monotonic() + timeout
    begun = time.monotonic()
    while time.monotonic() < end:
        await pump()
        if watch.runs > runs_before and watch.state in ("ready", "stuck"):
            return watch.state
        if time.monotonic() - begun > 90 and not game_process_running():
            return "crashed"
        await asyncio.sleep(2)
    return "timeout"


async def repair_world(cfg, ctl, watch, pump, progress, allow_reset=False, only_restorable=False):
    """The all-in-one fix. Returns a dict describing what happened (see repair_embed)."""
    rep = {"save": None, "found": {}, "restored": {}, "reset": [], "leftovers": [], "moved_to": None,
           "safety_backup": None, "result": None, "error": None, "needs_ok": [], "rounds": 0}
    hint = watch.region_errors[0] if watch.region_errors else None
    save = find_save_dir(cfg, hint)
    rep["save"] = save
    if not save:
        rep["error"] = "Couldn't find the world's save folder. Set `SAVE_DIR=` in config.env."
        return rep
    was_running = game_process_running()
    for round_ in range(3):
        rep["rounds"] = round_ + 1
        damaged, leftovers = scan_save(save, watch.region_errors if (round_ or watch.state == "stuck") else ())
        if not damaged and not leftovers:
            if round_ == 0:
                rep["result"] = "clean"
            break
        rep["found"].update(damaged)
        await progress("\U0001F50E Found %d damaged file(s). Looking for good copies in the backups…" % len(damaged))
        plan = await asyncio.get_running_loop().run_in_executor(None, restore_plan, cfg, list(damaged), save)
        missing = [n for n, b in plan.items() if not b]
        if missing and (only_restorable or not allow_reset):
            rep["needs_ok"] = missing
            rep["result"] = "needs_ok"
            return rep
        await progress("\U0001F6D1 Stopping the game server…")
        if not await ctl.stop(save=watch.state == "ready"):
            rep["error"] = "The game server didn't stop, so I didn't touch any files."
            return rep
        if round_ == 0:
            await progress("\U0001F4BE Safety backup of the world as it is now…")
            try:
                rep["safety_backup"] = (await make_backup(cfg, save, "before-repair"))["name"]
            except Exception as ex:
                rep["error"] = "Safety backup failed (%s), so I didn't touch any files." % ex
                return rep
        await progress("\U0001FA79 Fixing %d file(s)…" % len(damaged))
        moved = move_aside(cfg, save, [n for n in damaged] + leftovers)
        rep["moved_to"] = rep["moved_to"] or moved
        done = await asyncio.get_running_loop().run_in_executor(None, restore_region_files, save, plan)
        for n in done:
            rep["restored"][n] = plan[n]["name"]
        rep["reset"] += [n for n in damaged if n not in done]
        rep["leftovers"] += leftovers
        chown_tree(cfg, os.path.join(save, "Region"))
        if not cfg.start_cmd:
            rep["result"] = "not_started"
            return rep
        if not was_running and round_ == 0 and watch.state not in ("stuck",):
            rep["result"] = "fixed_offline"
            return rep
        await progress("▶ Starting the game server and watching it load…")
        runs = watch.runs
        rc, out = await ctl.start()
        if rc != 0:
            rep["error"] = "Start command failed: %s" % out[-300:]
            return rep
        rep["result"] = await wait_for_start(watch, runs, pump)
        if rep["result"] != "stuck" or not watch.region_errors:
            break
    return rep


async def restore_world(cfg, ctl, watch, pump, progress, backup, only_damaged=False, allow_reset=False):
    """Put a backup back: the whole world, or only the damaged map parts (the rest of the world keeps
    everything that happened since the backup). Returns a dict (see restore_summary)."""
    rep = {"mode": "damaged" if only_damaged else "full", "backup": backup, "save": None, "found": {},
           "restored": [], "reset": [], "missing": [], "leftovers": [], "moved_to": None,
           "safety_backup": None, "result": None, "error": None}
    hint = watch.region_errors[0] if watch.region_errors else None
    save = find_save_dir(cfg, hint)
    rep["save"] = save
    if not save:
        rep["error"] = "Couldn't find the world's save folder. Set `SAVE_DIR=` in config.env."
        return rep
    loop = asyncio.get_running_loop()
    plan = {}
    if only_damaged:
        await progress("\U0001F50E Checking the world for damaged map parts…")
        damaged, leftovers = await loop.run_in_executor(None, scan_save, save, watch.region_errors)
        rep["found"], rep["leftovers"] = damaged, leftovers
        if not damaged and not leftovers:
            rep["result"] = "clean"
            return rep
        await progress("\U0001F50E Found %d damaged file(s). Looking for good copies in `%s`…" % (
            len(damaged), backup["name"]))
        plan = await loop.run_in_executor(None, restore_plan, cfg, list(damaged), save, [backup])
        rep["missing"] = [n for n, b in plan.items() if not b]
        if rep["missing"] and not allow_reset:
            rep["result"] = "needs_ok"
            return rep
    was_running = game_process_running()
    await progress("\U0001F6D1 Stopping the game server…")
    if not await ctl.stop(save=watch.state == "ready"):
        rep["error"] = "The game server didn't stop, so I didn't touch any files."
        return rep
    await progress("\U0001F4BE Safety backup of the world as it is now…")
    safety = await make_backup(cfg, save, "before-restore", prune=False)
    rep["safety_backup"] = safety["name"]
    if only_damaged:
        await progress("\U0001F4E6 Putting back the damaged map parts from `%s`…" % backup["name"])
        rep["restored"] = await loop.run_in_executor(None, restore_region_files, save, plan)
        aside = list(rep["leftovers"]) + (list(rep["missing"]) if allow_reset else [])
        rep["reset"] = list(rep["missing"]) if allow_reset else []
        rep["moved_to"] = await loop.run_in_executor(None, move_aside, cfg, save, aside)
        await loop.run_in_executor(None, chown_tree, cfg, os.path.join(save, "Region"))
    else:
        await progress("\U0001F4E6 Putting back the whole world from `%s`…" % backup["name"])
        await restore_full(cfg, save, backup)
    if was_running and cfg.start_cmd:
        await progress("\u25B6 Starting the game server and watching it load…")
        runs = watch.runs
        await ctl.start()
        rep["result"] = await wait_for_start(watch, runs, pump)
    else:
        rep["result"] = "not_started"
    return rep


def restore_summary(rep, N):
    """-> (title, text, colour) for a restore_world() result."""
    b = rep["backup"]
    when = "%s (%s ago)" % (time.strftime("%d %b %H:%M", time.localtime(b["time"])), ago(time.time() - b["time"]))
    if rep.get("error"):
        return "\u26A0\uFE0F Restore stopped", rep["error"], RED
    if rep["result"] == "clean":
        return "\u2705 No damaged map parts found", (
            "Every region file of the world looks healthy, so I didn't change anything.\n"
            "To go back to that backup completely, use `what: whole world`."), GREEN
    if rep["result"] == "needs_ok":
        text = ("The backup from %s has **no good copy** of:\n%s\n\nPick an older backup, or add `allow_reset:True` "
                "to rebuild those areas fresh (anything built there is lost)." % (
                    when, "\n".join("\u2022 `%s`" % n for n in rep["missing"][:15])))
        ok = [n for n in rep["found"] if n not in rep["missing"]]
        if ok:
            text += "\n\nThese would be restored from it: %s" % ", ".join("`%s`" % n for n in ok)
        return "\u270B I need your OK", text, ORANGE
    if rep["mode"] == "full":
        text = "The whole world is back to how it was on **%s**." % when
    else:
        text = "Fixed the damaged map parts with the backup from **%s**. The rest of the world kept everything " \
               "since then." % when
        if rep["restored"]:
            text += "\n**Restored:** %s" % ", ".join("`%s`" % n for n in rep["restored"][:20])
        if rep["reset"]:
            text += "\n**Reset** (rebuilt fresh): %s" % ", ".join("`%s`" % n for n in rep["reset"][:20])
        if rep["leftovers"]:
            text += "\nRemoved %d leftover file(s) the game left behind." % len(rep["leftovers"])
        if rep["moved_to"]:
            text += "\nThe removed files are kept in `%s`." % rep["moved_to"]
    text += "\nSafety backup of the world before this: `%s`" % rep["safety_backup"]
    text += "\n\n" + {
        "ready": "\U0001F7E2 **The server is up.** Players can join.",
        "stuck": "\U0001F534 The server got stuck while loading. Try `/%s repair` or an older backup." % N,
        "crashed": "\U0001F534 The server stopped while loading. Check the console, or try `/%s diagnose`." % N,
        "timeout": "\U0001F7E1 The server is still loading; watch the console.",
        "not_started": "The server was not running, so I left it stopped. Start it with `/%s server start`." % N,
    }.get(rep["result"], "")
    colour = GREEN if rep["result"] in ("ready", "not_started", "timeout") else RED
    return "\u2705 World restored" if colour == GREEN else "\u26A0\uFE0F World restored, but…", text, colour


# ---- player statistics (for the info display)

class Stats:
    def __init__(self, path):
        self.path = path
        self.data = {"players": {}, "peak": 0, "peak_at": 0, "joins": 0, "since": time.time(), "max_day": 0}
        try:
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.online = set()
        self.last_poll = 0.0

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError:
            log.warning("Could not save stats", exc_info=True)

    MAX_SPEED = 45          # m/s; faster than any vehicle = a teleport or respawn, not counted as travel

    def player_key(self, name):
        """Stats key of the player with this name (names come from the game log)."""
        best = None
        for key, p in self.data["players"].items():
            if p.get("name") == name and (best is None or p.get("last", 0) > self.data["players"][best].get("last", 0)):
                best = key
        return best

    def event(self, kind, name, other=None):
        """Something from the game log: a death (other = the killer, for PvP) or a chat message."""
        key = self.player_key(name)
        if key is None:
            return
        p = self.data["players"][key]
        if kind == "chat":
            p["chats"] = p.get("chats", 0) + 1
        elif kind == "death":
            if self.data.get("bloodmoon_now"):
                p["bm_deaths"] = p.get("bm_deaths", 0) + 1
            if other:
                killed_by = p.setdefault("killed_by", {})
                killed_by[other] = killed_by.get(other, 0) + 1
                k = self.player_key(other)
                if k is not None:
                    victims = self.data["players"][k].setdefault("victims", {})
                    victims[name] = victims.get(name, 0) + 1
        # saved with the next player poll (every minute), not on every chat line

    def update(self, lp_lines, day=None, hour=None, bloodmoon=False):
        now = time.time()
        step = now - self.last_poll if self.last_poll and now - self.last_poll < 600 else 0
        self.last_poll = now
        seen = set()
        for line in lp_lines:
            m = LP_LINE_RE.match(line)
            if not m:
                continue
            kv = dict(re.findall(r"(\w+)=([^,]*)", m.group(3)))
            kv = dict(re.findall(r"(\w+)=([^,]*)", m.group(4)))
            key = kv.get("pltfmid") or kv.get("crossid") or m.group(2)
            seen.add(key)
            p = self.data["players"].setdefault(key, {"name": m.group(2), "time": 0, "zombies": 0, "deaths": 0,
                                                      "level": 0, "first": now, "sessions": 0})
            p["name"] = m.group(2)
            p["last"] = now
            try:
                pos = [float(x) for x in m.group(3).split(",")]
            except ValueError:
                pos = None
            if key in self.online:
                p["time"] += step
                if hour is not None and (hour >= 22 or hour < 4):
                    p["night"] = p.get("night", 0) + step
                if bloodmoon:
                    p["bm_time"] = p.get("bm_time", 0) + step
                old = p.get("pos")
                if pos and old and step:
                    moved = math.dist(pos, old)
                    if moved / step < self.MAX_SPEED:
                        p["dist"] = p.get("dist", 0) + moved
                p["longest"] = max(p.get("longest", 0), now - p.get("session_start", now))
            else:
                p["sessions"] += 1
                p["session_start"] = now
                self.data["joins"] += 1
            if pos and len(pos) == 3:
                p["pos"] = pos
                p["max_y"] = max(p.get("max_y", pos[1]), pos[1])
                p["min_y"] = min(p.get("min_y", pos[1]), pos[1])
            for k, field in (("zombies", "zombies"), ("deaths", "deaths"), ("level", "level"),
                             ("players", "pvp"), ("score", "score")):
                try:
                    p[field] = max(p.get(field, 0), int(kv.get(k, 0)))
                except ValueError:
                    pass
        self.online = seen
        self.data["bloodmoon_now"] = bool(bloodmoon)
        if len(seen) > self.data["peak"]:
            self.data["peak"], self.data["peak_at"] = len(seen), now
        if day and day > self.data.get("max_day", 0):
            self.data["max_day"] = day
        self.save()
        return len(seen)

    def top(self, key, n=3):
        ps = [p for p in self.data["players"].values() if p.get(key)]
        return sorted(ps, key=lambda p: p[key], reverse=True)[:n]


ZOMBIE_SPEED = {"0": "walk", "1": "jog", "2": "run", "3": "sprint", "4": "go nightmare-fast"}
DROP_ON_DEATH = {"0": "keep everything", "1": "drop everything", "2": "drop your toolbelt",
                 "3": "drop your backpack", "4": "lose everything (deleted!)"}
PVP_MODE = {"0": "no player killing", "1": "only allies can hurt each other", "2": "only strangers can hurt each other",
            "3": "everyone can kill everyone"}


def server_facts(props, stats):
    f = []
    p = props.get
    if p("BloodMoonFrequency"):
        f.append("\U0001F315 Blood moon hordes come every **%s** days here." % p("BloodMoonFrequency"))
    if p("ZombieMoveNight") in ZOMBIE_SPEED:
        f.append("\U0001F319 At night zombies **%s**. By day they **%s**." % (
            ZOMBIE_SPEED[p("ZombieMoveNight")], ZOMBIE_SPEED.get(p("ZombieMove"), "move")))
    if p("DropOnDeath") in DROP_ON_DEATH:
        f.append("\U0001F480 When you die you **%s**." % DROP_ON_DEATH[p("DropOnDeath")])
    if p("LootRespawnDays"):
        f.append("\U0001F4E6 Loot respawns every **%s** days." % p("LootRespawnDays"))
    if p("DayNightLength"):
        f.append("⏱ One in-game day lasts **%s real minutes**." % p("DayNightLength"))
    if p("AirDropFrequency") and p("AirDropFrequency") != "0":
        f.append("\U0001FA82 Supply drops arrive every **%s** in-game hours." % p("AirDropFrequency"))
    if p("PlayerKillingMode") in PVP_MODE:
        f.append("⚔ PvP: **%s**." % PVP_MODE[p("PlayerKillingMode")])
    if p("MaxSpawnedZombies"):
        f.append("\U0001F9DF Up to **%s** zombies can be alive at once." % p("MaxSpawnedZombies"))
    d = stats.data
    for who in stats.top("zombies", 1):
        f.append("\U0001F3C6 Top zombie slayer: **%s** with **%d** kills." % (esc(who["name"]), who["zombies"]))
    for who in stats.top("time", 1):
        f.append("⌛ Most time survived: **%s**, %s on the server." % (esc(who["name"]), ago(who["time"])))
    for who in stats.top("deaths", 1):
        f.append("\U0001FAA6 Most deaths: **%s** (%d). Stay strong." % (esc(who["name"]), who["deaths"]))
    if d.get("peak"):
        f.append("\U0001F4C8 Busiest moment: **%d** players online at once." % d["peak"])
    if d.get("players"):
        f.append("\U0001F465 **%d** different survivors have played here." % len(d["players"]))
    if d.get("max_day"):
        f.append("\U0001F4C5 This world has reached **day %d**." % d["max_day"])
    return f


# ---- Claude: explain what's wrong (optional, needs ANTHROPIC_API_KEY)

DIAGNOSE_SYSTEM = (
    "You help the owner of a 7 Days to Die dedicated server. It runs in a Linux container (LXC) on Proxmox and is "
    "managed through a Discord bot. You get a status report and the newest errors from the game log; IP addresses "
    "and player IDs are removed. Explain in plain language what is wrong and exactly what to do about it. "
    "When one of the bot's commands fixes it, say which: /7dtd repair (finds damaged world region files, restores "
    "them from backups or resets those areas, restarts the server and checks it loads), /7dtd backup restore "
    "(puts back a whole world backup), /7dtd server restart, /7dtd update (game update via SteamCMD). If shell "
    "commands are needed, give the exact commands for the container. If nothing in the evidence points to a "
    "problem, say so. Don't guess beyond the evidence; say what information would settle it. "
    "Write at most 1500 characters in Discord markdown with two short sections: **What's wrong** and **Fix**."
)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}


def redact(text, secrets=()):
    text = PRIVATE_IP_RE.sub("<ip>", text)
    text = re.sub(r"\b(Steam|EOS|XBL|PSN)_[0-9A-Za-z]+", r"\1_<id>", text)
    text = re.sub(r"\b[0-9a-f]{32}\b", "<id>", text)
    for s in secrets:
        if s and len(s) >= 3:
            text = text.replace(s, "<secret>")
    return text


def diagnosis_report(cfg, watch, telnet_up):
    props = xml_props(find_server_config(cfg))
    save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
    lines = ["Server state (from the game log): %s" % watch.state,
             "Game process running: %s" % game_process_running(),
             "Console (telnet) connected: %s" % telnet_up]
    if watch.started_at:
        lines.append("Last start: %s ago" % ago(time.time() - watch.started_at))
    if watch.ready_at:
        lines.append("Finished loading: %s ago" % ago(time.time() - watch.ready_at))
    if watch.init_kicks:
        lines.append("Players kicked with 'Server is still initializing' since that start: %d" % watch.init_kicks)
    if watch.region_errors:
        lines.append("Region files the game reported as damaged: %s" % ", ".join(
            os.path.basename(p) for p in watch.region_errors))
    if save:
        damaged, leftovers = scan_save(save)
        lines.append("Header check of the world's region files: %s" % (
            ", ".join("%s (%s)" % kv for kv in damaged.items()) or "all fine"))
        if leftovers:
            lines.append("Leftover files in Region/: %s" % ", ".join(leftovers))
        du = shutil.disk_usage(save)
        lines.append("Disk: %.1f GB free of %.1f GB" % (du.free / 1e9, du.total / 1e9))
    backups = list_backups(cfg)
    lines.append("World backups: %d%s" % (len(backups), ", newest %s ago" % ago(time.time() - backups[0]["time"])
                                          if backups else ""))
    for k in ("GameWorld", "GameName", "ServerMaxPlayerCount"):
        if props.get(k):
            lines.append("%s: %s" % (k, props[k]))
    lines.append("\nNewest errors from the game log (oldest first):")
    lines += list(watch.errors)[-30:] or ["(none)"]
    return redact("\n".join(lines), (cfg.telnet_password, props.get("ServerPassword", "")))


async def ask_claude(cfg, report, question="", system=None):
    """-> (title, text). Never raises."""
    try:
        import anthropic
    except ImportError:
        return "Claude isn't installed", "Run the installer again (it installs the `anthropic` package)."
    client = anthropic.AsyncAnthropic(api_key=cfg.anthropic_key)
    prompt = "Status report:\n```\n%s\n```" % report
    if question:
        prompt += "\n\nThe owner asks: %s" % question
    kw = dict(model=cfg.claude_model, max_tokens=16000, system=system or DIAGNOSE_SYSTEM, thinking={"type": "adaptive"},
              output_config={"effort": "high"}, messages=[{"role": "user", "content": prompt}])
    try:
        if cfg.claude_model in FALLBACK_MODELS:
            resp = await client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            resp = await client.messages.create(**kw)
    except anthropic.AuthenticationError:
        return "Claude: API key rejected", "Check `ANTHROPIC_API_KEY` in config.env."
    except anthropic.RateLimitError:
        return "Claude is busy", "Rate limited. Try again in a minute."
    except anthropic.APIStatusError as ex:
        return "Claude error", "The API answered %s: %s" % (ex.status_code, str(ex.message)[:300])
    except anthropic.APIConnectionError:
        return "Can't reach Claude", "No connection to api.anthropic.com from this container."
    finally:
        await client.close()
    if resp.stop_reason == "refusal":
        return "Claude declined", "Claude didn't answer this one. Try `/%s diagnose` with a question." % cfg.command_name
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return "\U0001F916 Claude's diagnosis", text or "(no answer)"


def repair_summary(rep, N):
    """-> (title, text, colour) for a repair_world() result."""
    def files(names, extra=None):
        return "\n".join("• `%s`%s" % (n, extra(n) if extra else "") for n in names[:15]) + (
            "\n• … and %d more" % (len(names) - 15) if len(names) > 15 else "")
    if rep.get("error") and not rep.get("restored") and not rep.get("reset"):
        return "⚠️ Repair stopped", rep["error"], RED
    if rep.get("result") == "clean":
        return "✅ No damaged world files found", (
            "Every region file of the world looks healthy, so I didn't change anything.\n"
            "If the server still misbehaves, try `/%s diagnose`." % N), GREEN
    if rep.get("result") == "needs_ok":
        ok = [n for n in rep["found"] if n not in rep["needs_ok"]]
        text = ("These damaged files have **no good copy in any backup**:\n%s\n\n"
                "To fix them I have to **reset those areas** of the map: they're rebuilt fresh, and anything "
                "built there is lost. The rest of the world stays as it is, and I make a full safety backup first.\n\n"
                "Run `/%s repair allow_reset:True` to go ahead." % (files(rep["needs_ok"]), N))
        if ok:
            text += "\n\nThese will be restored from backups: %s" % ", ".join("`%s`" % n for n in ok)
        return "✋ I need your OK", text, ORANGE
    parts = []
    if rep.get("restored"):
        parts.append("**Restored from backup** (nothing lost there):\n" + files(
            list(rep["restored"]), lambda n: " ← %s" % rep["restored"][n].replace("world-", "").replace(".tar.gz", "")))
    if rep.get("reset"):
        parts.append("**Reset** (rebuilt fresh, buildings there are gone):\n" + files(rep["reset"]))
    if rep.get("leftovers"):
        parts.append("Removed %d leftover file(s) the game left behind." % len(rep["leftovers"]))
    if rep.get("moved_to"):
        parts.append("The damaged files are kept in `%s`." % rep["moved_to"])
    if rep.get("safety_backup"):
        parts.append("\U0001F4BE Safety backup first: `%s`" % rep["safety_backup"])
    result = rep.get("result")
    end = {
        "ready": ("\U0001F7E2 **The server is up and players can join.**", GREEN, "✅ World repaired"),
        "stuck": ("\U0001F534 **The server is still stuck.** Try `/%s diagnose`." % N, RED, "⚠️ Repaired, but still stuck"),
        "crashed": ("\U0001F534 **The server stopped while loading.** Try `/%s diagnose`." % N, RED, "⚠️ Server stopped"),
        "timeout": ("\U0001F7E1 The server is still loading after 30 minutes. Keep an eye on the console.", YELLOW,
                    "\U0001F7E1 Repaired, still loading"),
        "fixed_offline": ("The server was off. Start it with `/%s server start`." % N, GREEN, "✅ World repaired"),
        "not_started": ("Start the server yourself (starting from Discord isn't set up).", GREEN, "✅ World repaired"),
    }.get(result, (rep.get("error") or "", RED, "⚠️ Repair stopped"))
    if rep.get("error"):
        parts.append("⚠️ " + rep["error"])
    parts.append(end[0])
    if rep.get("rounds", 1) > 1:
        parts.append("(took %d rounds: more damaged files showed up while loading)" % rep["rounds"])
    return end[2], "\n\n".join(parts), end[1]
