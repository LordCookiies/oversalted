

# --------------------------------------------------------------------------- the game in ANOTHER container
# The bot can live in its own container, so it stays online while the game's container is switched off.
# Next to the game runs this same bot.py as a helper (`--agent`), started over SSH with a key that can start
# nothing else. They exchange one JSON message per line. The helper reads the game's log and files, and makes
# backups, repairs and updates there. The game console (telnet) goes through the same SSH connection.
#
# GAME is None when the game runs on this machine (then everything below is skipped).
import base64
import ssl
import urllib.parse
import urllib.request

GAME = None

# settings that belong to the game's machine: the helper has them in its own game.env and tells the bot
GAME_CFG = ("start_cmd", "stop_cmd", "restart_cmd", "update_cmd", "steamcmd", "server_dir", "server_config_file",
            "steam_branch", "backup_keep")
WATCH_FIELDS = ("state", "runs", "started_at", "ready_at", "region_errors", "init_kicks")
READ_SIZE = 1024 * 1024


class GameUnreachable(ConnectionError):
    pass


async def game_shell(cfg, which, timeout=900):
    """Run the configured start/stop/restart/update command, on the machine the game runs on."""
    if GAME:
        return tuple(await GAME.call("shell", which=which, timeout=timeout))
    return await run_shell(getattr(cfg, which + "_cmd"), timeout=timeout)


async def backup_chunks(b, part_size):
    """Yield (index, bytes) parts of a backup file, wherever it is."""
    if not GAME:
        for item in split_file(b["path"], part_size):
            yield item
        return
    i, pos = 0, 0
    while pos < b["size"]:
        data = b""
        while len(data) < part_size and pos < b["size"]:
            piece = base64.b64decode(await GAME.call("read", name=b["name"], pos=pos,
                                                     size=min(READ_SIZE, part_size - len(data))))
            if not piece:
                raise RuntimeError("the backup file ended early")
            data += piece
            pos += len(piece)
        i += 1
        yield i, data


# ---- the helper, next to the game

class Agent:
    def __init__(self, cfg):
        self.cfg = cfg
        self.since = time.time()
        self.watch = StartupWatch(self.on_event)
        self.gamelog = GameLog(cfg)
        self.jobs = set()
        self.gone = False
        self._write_lock = asyncio.Lock()
        self._sent_watch = None

    async def send(self, msg):
        if self.gone:
            return
        data = (json.dumps(msg) + "\n").encode()

        def write():
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        async with self._write_lock:
            try:
                await asyncio.get_running_loop().run_in_executor(None, write)
            except (OSError, ValueError):
                self.gone = True         # the bot is gone; running jobs still finish

    def on_event(self, kind, info, live):
        if live:
            self._events.append((kind, info))

    async def run(self):
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=4 * 1024 * 1024)
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
        try:
            hello = json.loads(await asyncio.wait_for(reader.readline(), 30))
            self.since = float(hello.get("since") or time.time())
        except (ValueError, AttributeError, asyncio.TimeoutError):
            print("This is the helper of the 7 Days to Die Discord bot; it only talks to the bot.", file=sys.stderr)
            return 1
        await self.send({"hello": BOT_VERSION})
        loops = [loop.create_task(self.log_loop()), loop.create_task(self.snap_loop())]
        while True:
            try:
                raw = await reader.readline()
            except (OSError, ValueError):
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            job = loop.create_task(self.handle(msg))
            self.jobs.add(job)
            job.add_done_callback(self.jobs.discard)
        self.gone = True
        for t in loops:
            t.cancel()
        if self.jobs:                    # never stop halfway a repair, restore or update
            await asyncio.wait(set(self.jobs))
        return 0

    async def log_loop(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                self._events = []
                lines, _ = await loop.run_in_executor(None, self.gamelog.read_new)
                for line in lines:
                    m = LOGLINE_RE.match(line)
                    # news = written since the bot last heard from us
                    self.watch.feed(line, live=ts_to_epoch(m.group(1)) >= self.since if m else False)
                if self.watch.state not in ("offline", "unknown") and not game_process_running():
                    self.watch.state = "offline"
                now = self.watch_state()
                if now != self._sent_watch:
                    self._sent_watch = now
                    await self.send({"watch": now})
                for kind, info in self._events:
                    await self.send({"event": kind, "info": info})
            except Exception as ex:
                await self.send({"warn": "reading the game log failed: %r" % ex})
            await asyncio.sleep(2)

    def watch_state(self):
        w = {k: getattr(self.watch, k) for k in WATCH_FIELDS}
        w["region_errors"] = list(w["region_errors"])
        w["log"] = self.gamelog.path
        return w

    def snapshot(self):
        cfg = self.cfg
        path = find_server_config(cfg)
        save = find_save_dir(cfg, self.watch.region_errors[0] if self.watch.region_errors else None)
        snap = {"running": game_process_running(), "config": path, "props": xml_props(path), "save": save,
                "backups": list_backups(cfg), "backup_folder": backup_folder(cfg),
                "cfg": {k: getattr(cfg, k) for k in GAME_CFG}}
        try:
            du = shutil.disk_usage(save or cfg.server_dir or "/")
            snap["disk"] = [du.total, du.free]
        except OSError:
            snap["disk"] = None
        return snap

    async def snap_loop(self):
        last, last_at = None, 0.0
        while True:
            try:
                snap = await asyncio.get_running_loop().run_in_executor(None, self.snapshot)
                key = {k: v for k, v in snap.items() if k != "disk"}
                if key != last or time.monotonic() - last_at > 60:
                    last, last_at = key, time.monotonic()
                    await self.send({"snap": snap})
            except Exception as ex:
                await self.send({"warn": "looking at the game's files failed: %r" % ex})
            await asyncio.sleep(3)

    async def handle(self, msg):
        rid, what, args = msg.get("id"), str(msg.get("do")), msg.get("args") or {}
        try:
            fn = getattr(self, "do_" + what, None)
            if fn is None:
                raise RuntimeError("the helper next to the game doesn't know '%s' (it's v%s)" % (what, BOT_VERSION))

            async def progress(text):
                await self.send({"id": rid, "progress": text})
            result = await fn(progress, **args)
            if what in ("backup", "keep", "repair", "restore", "shell", "steam"):
                await self.send({"snap": await asyncio.get_running_loop().run_in_executor(None, self.snapshot)})
            await self.send({"id": rid, "ok": result})
        except Exception as ex:
            await self.send({"id": rid, "error": str(ex) or repr(ex)})

    async def locked(self, make):
        lock = RepairLock()
        if not lock.acquire():
            raise RuntimeError("a repair, restore, backup or update is already running")
        try:
            return await make()
        finally:
            lock.release()

    def backup_named(self, name):
        b = next((x for x in list_backups(self.cfg) if x["name"] == name), None)
        if not b:
            raise RuntimeError("there is no backup called %s" % name)
        return b

    async def pump(self):
        await asyncio.sleep(0)           # log_loop feeds the watch

    # ---- what the bot may ask for
    async def do_shell(self, progress, which, timeout=900):
        if which not in ("start", "stop", "restart", "update"):
            raise RuntimeError("not allowed")
        cmd = getattr(self.cfg, which + "_cmd")
        if not cmd:
            return 1, "%s_CMD isn't set in %s" % (which.upper(), self.cfg.path)
        return await run_shell(cmd, timeout=min(float(timeout), 3600))

    async def do_backup(self, progress, tag="", prune=True):
        save = find_save_dir(self.cfg)
        if not save:
            raise RuntimeError("couldn't find the world's save folder (SAVE_DIR in %s)" % self.cfg.path)
        if not re.fullmatch(r"[a-z-]{0,30}", tag):
            raise RuntimeError("wrong tag")
        return await self.locked(lambda: make_backup(self.cfg, save, tag, prune))

    async def do_keep(self, progress, name, keep):
        set_backup_keep(self.backup_named(name), keep)

    async def do_delete(self, progress, name):
        b = self.backup_named(name)

        async def make():
            remove_backup(b)
        await self.locked(make)

    async def do_read(self, progress, name, pos, size):
        path = self.backup_named(name)["path"]

        def read():
            with open(path, "rb") as f:
                f.seek(int(pos))
                return base64.b64encode(f.read(min(int(size), READ_SIZE))).decode()
        return await asyncio.get_running_loop().run_in_executor(None, read)

    async def do_repair(self, progress, allow_reset=False, only_restorable=False):
        return await self.locked(lambda: repair_world(
            self.cfg, GameControl(self.cfg), self.watch, self.pump, progress, allow_reset, only_restorable))

    async def do_restore(self, progress, name, only_damaged=False, allow_reset=False):
        b = self.backup_named(name)
        return await self.locked(lambda: restore_world(
            self.cfg, GameControl(self.cfg), self.watch, self.pump, progress, b, only_damaged, allow_reset))

    async def do_storage(self, progress):
        return await asyncio.get_running_loop().run_in_executor(None, storage_report, self.cfg, True)

    async def do_cleanup(self, progress):
        return await asyncio.get_running_loop().run_in_executor(None, storage_clean, self.cfg, True)

    async def do_diagnose(self, progress, telnet_up=None):
        return await asyncio.get_running_loop().run_in_executor(
            None, diagnosis_report, self.cfg, self.watch, telnet_up)

    async def do_manifest(self, progress):
        return read_manifest(self.cfg.server_dir)

    async def do_latest_build(self, progress, branch):
        return await latest_build(self.cfg, self.good_branch(branch))

    @staticmethod
    def good_branch(branch):
        if not re.fullmatch(r"[\w.-]{1,60}", branch or "") or branch.startswith("-"):
            raise RuntimeError("wrong branch name")
        return branch

    async def do_steam(self, progress, branch, force=False):
        loop, last = asyncio.get_running_loop(), [0.0]

        def on_line(line):
            if PROGRESS_RE.search(line) and time.monotonic() - last[0] > 3:
                last[0] = time.monotonic()
                loop.create_task(progress(line))
        return await self.locked(lambda: steam_update(self.cfg, self.good_branch(branch), force, on_line))

    async def do_config_backup(self, progress):
        return backup_server_config(self.cfg)

    async def do_config_restore(self, progress, name):
        path = os.path.join(config_backup_folder(self.cfg), os.path.basename(str(name)))
        return restore_server_config(self.cfg, path)

    async def do_self_update(self, progress, version):
        """Bring this helper to the bot's version. It downloads from its OWN address (UPDATE_URL in game.env)."""
        script = await http_get(self.cfg.update_url + "/install.sh", timeout=120)
        if ('BOT_VERSION = "%s"' % version) not in script or ("__7DTD_" + "BOT_PY__") not in script:
            raise RuntimeError("v%s isn't at the update address" % version)
        os.makedirs(UPD_DIR, exist_ok=True)
        path = os.path.join(UPD_DIR, "install.sh")
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        rc, lines = await stream_process(["/bin/bash", path, "--update"], timeout=900)
        if rc:
            raise RuntimeError("the installer failed: %s" % " / ".join(lines[-3:]))
        return True


# ---- the bot's side

class RemoteGame:
    CACHE = "game-last.json"             # what we last knew, for while the game's container is off

    def __init__(self, cfg, on_watch=None, on_event=None, power=None):
        self.cfg, self.on_watch, self.on_event, self.power = cfg, on_watch, on_event, power
        self.connected = False
        self.version = None
        self.error = ""
        self.host = cfg.game_host
        self.last_heard = time.time() - 5
        self.last_snap = {}
        self.watching = False            # has the helper found the game's log
        self._proc = None
        self._calls = {}
        self._next = 0
        self._tried_update = None
        self._ready = asyncio.Event()
        try:
            with open(os.path.join(APP_DIR, self.CACHE), encoding="utf-8") as f:
                self.last_snap = json.load(f)
            self.apply_cfg()
        except (OSError, ValueError):
            pass

    @property
    def running(self):
        return bool(self.connected and self.last_snap.get("running"))

    @property
    def off(self):
        """The game's container is switched off."""
        return not self.connected and self.power is not None and self.power.is_off("game")

    def get(self, key, default=None):
        value = self.last_snap.get(key)
        return default if value is None else value

    def why(self):
        if self.off:
            return "The 7 Days to Die container is switched off. Start it with `/%s server start`." % self.cfg.command_name
        return "Can't reach the 7 Days to Die container%s." % (" (%s)" % self.error if self.error else "")

    def apply_cfg(self):
        for k, v in self.get("cfg", {}).items():
            if k in GAME_CFG:
                setattr(self.cfg, k, v)

    def ssh_args(self):
        c = self.cfg
        return ["ssh", "-T", "-i", c.game_ssh_key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlias=7dtd-game",
                "-o", "UserKnownHostsFile=%s" % os.path.join(APP_DIR, "game_known_hosts"),
                "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
                "-o", "LogLevel=ERROR", "-o", "ExitOnForwardFailure=no",
                "-L", "127.0.0.1:%d:127.0.0.1:%d" % (c.game_tunnel_port, c.game_telnet_port),
                "%s@%s" % (c.game_ssh_user, self.host), "agent"]

    async def run(self):
        delay, said = 5, None
        while True:
            if self.power is not None and self.power.is_off("game"):
                await asyncio.sleep(3)
                delay = 5
                continue
            begun = time.monotonic()
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                self.error = str(ex) or repr(ex)
            finally:
                self._closed()
            delay = 5 if time.monotonic() - begun > 60 else min(delay * 2, 30)
            if self.error != said:       # say it once, not every 30 seconds for months
                said = self.error
                log.warning("Game container: not connected (%s); I keep trying", self.error or "connection closed")
            await self.find_new_address()
            await asyncio.sleep(delay)

    async def find_new_address(self):
        """The game's container got another IP address (DHCP): ask Proxmox. The host key stays the same."""
        if self.power is None:
            return
        ip = await self.power.address("game", self.host)
        if ip and ip != self.host:
            log.info("The game's container moved from %s to %s", self.host, ip)
            self.host = self.cfg.game_host = ip
            self.cfg.save("GAME_HOST", ip)

    async def _session(self):
        self.error = ""
        proc = self._proc = await asyncio.create_subprocess_exec(
            *self.ssh_args(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=32 * 1024 * 1024)
        errors = asyncio.get_running_loop().create_task(self._read_errors(proc))
        try:
            await self._send({"hello": BOT_VERSION, "since": self.last_heard})
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                self.last_heard = time.time()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                try:
                    self._handle(msg)
                except Exception:
                    log.exception("Message from the game container failed")
            await proc.wait()
            await asyncio.wait_for(errors, 5)
        finally:
            errors.cancel()
            if proc.returncode is None:
                proc.kill()

    async def _read_errors(self, proc):
        while True:
            raw = await proc.stderr.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").strip()
            if line and not line.startswith("channel "):   # "channel 3: open failed" = game console not up (yet)
                self.error = line[:300]

    async def _send(self, msg):
        self._proc.stdin.write((json.dumps(msg) + "\n").encode())
        await self._proc.stdin.drain()

    def _closed(self):
        if self.connected:
            log.info("Game container: disconnected")
        self.connected = False
        self._ready.clear()
        calls, self._calls = self._calls, {}
        for fut, _ in calls.values():
            if not fut.done():
                fut.set_exception(GameUnreachable(
                    "The connection to the 7 Days to Die container was lost. What was running there is still being "
                    "finished; check with `/%s status`." % self.cfg.command_name))

    def _handle(self, msg):
        if "hello" in msg:
            self.version = msg["hello"]
            log.info("Game container: connected (helper v%s)", self.version)
            if self.version != BOT_VERSION and self._tried_update != BOT_VERSION:
                self._tried_update = BOT_VERSION
                asyncio.get_running_loop().create_task(self._update_helper())
        elif "snap" in msg:
            old = self.last_snap
            self.last_snap = msg["snap"]
            self.apply_cfg()
            self.connected = True
            self._ready.set()
            if any(old.get(k) != self.last_snap.get(k) for k in ("props", "backups", "cfg", "save")):
                try:
                    write_small(os.path.join(APP_DIR, self.CACHE), json.dumps(dict(self.last_snap, running=False)))
                    os.chmod(os.path.join(APP_DIR, self.CACHE), 0o600)
                except OSError:
                    pass
        elif "watch" in msg:
            self.watching = bool(msg["watch"].get("log"))
            if self.on_watch:
                self.on_watch(msg["watch"])
        elif "event" in msg:
            if self.on_event:
                self.on_event(msg["event"], msg.get("info") or {}, True)
        elif "warn" in msg:
            log.warning("Game container: %s", msg["warn"])
        elif msg.get("id") in self._calls:
            fut, progress = self._calls[msg["id"]]
            if "progress" in msg:
                if progress:
                    asyncio.get_running_loop().create_task(progress(msg["progress"]))
                return
            del self._calls[msg["id"]]
            if not fut.done():
                if "error" in msg:
                    fut.set_exception(RuntimeError(msg["error"]))
                else:
                    fut.set_result(msg.get("ok"))

    def drop(self):
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()

    async def _update_helper(self):
        try:
            await self.wait_ready(30)
            log.info("Updating the helper next to the game: v%s -> v%s", self.version, BOT_VERSION)
            await self.call("self_update", version=BOT_VERSION)
            self.drop()                  # connect again: that starts the new version
        except Exception as ex:
            log.warning("The helper next to the game stays v%s: %s", self.version, ex)

    async def wait_ready(self, seconds):
        try:
            await asyncio.wait_for(self._ready.wait(), seconds)
            return True
        except asyncio.TimeoutError:
            return False

    async def call(self, what, progress=None, **args):
        if not self.connected:
            raise GameUnreachable(self.why())
        self._next += 1
        rid, fut = self._next, asyncio.get_running_loop().create_future()
        self._calls[rid] = (fut, progress)
        try:
            await self._send({"id": rid, "do": what, "args": args})
        except (OSError, AttributeError):
            self._calls.pop(rid, None)
            raise GameUnreachable(self.why())
        return await fut


# ---- switching the game containers on and off (Proxmox)

class Power:
    """Start and shut down the game containers through Proxmox's API. The token may do that for these containers
    only: no other containers, no settings, no console."""
    POLL = 20

    def __init__(self, cfg):
        self.cfg = cfg
        self.ids = {k: v for k, v in (("game", cfg.game_ct), ("mc", cfg.mc_ct)) if v}
        self.states = {}                 # which -> running | stopped | None (unknown)
        self.error = ""
        # Proxmox signs its own certificate: trust exactly that authority, which the installer copied here.
        # The name isn't checked (we connect by IP address).
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls.check_hostname = False
        self.tls.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0x80000)
        self.tls.load_verify_locations(cfg.pve_ca)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPSHandler(context=self.tls))

    @classmethod
    def make(cls, cfg):
        if not (cfg.pve_host and cfg.pve_token and cfg.pve_node and (cfg.game_ct or cfg.mc_ct)):
            return None
        try:
            return cls(cfg)
        except (OSError, ssl.SSLError) as ex:
            log.warning("Switching containers on/off is not available: %s", ex)
            return None

    def can(self, which):
        return which in self.ids

    def is_off(self, which):
        return self.states.get(which) == "stopped"

    def _request(self, method, which, path, data=None):
        c = self.cfg
        req = urllib.request.Request(
            "https://%s:%d/api2/json/nodes/%s/lxc/%d/%s" % (c.pve_host, c.pve_port, c.pve_node, self.ids[which], path),
            method=method, data=urllib.parse.urlencode(data or {}).encode() if method == "POST" else None,
            headers={"Authorization": "PVEAPIToken=" + c.pve_token})
        with self.opener.open(req, timeout=10) as r:
            return json.load(r).get("data")

    async def request(self, *args):
        return await asyncio.get_running_loop().run_in_executor(None, self._request, *args)

    async def refresh(self, which):
        try:
            state = (await self.request("GET", which, "status/current")).get("status")
            self.error = ""
        except Exception as ex:
            state = None
            if str(ex) != self.error:
                self.error = str(ex)
                log.warning("Proxmox: can't read container %s: %s", self.ids[which], ex)
        self.states[which] = state
        if state == "stopped" and which == "game" and GAME and GAME.connected:
            GAME.drop()                  # don't wait until SSH notices
        return state

    async def run(self):
        while True:
            for which in self.ids:
                await self.refresh(which)
            await asyncio.sleep(self.POLL)

    async def address(self, which, current):
        """The container's IPv4 address, or None. The current one wins when the container still has it."""
        if not self.can(which) or self.states.get(which) != "running":
            return None
        try:
            found = [i["inet"].split("/")[0] for i in await self.request("GET", which, "interfaces") or []
                     if i.get("inet") and i.get("name") != "lo"]
        except Exception:
            return None
        return current if current in found else found[0] if found else None

    async def _wait(self, which, state, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if await self.refresh(which) == state:
                return True
            await asyncio.sleep(2)
        return False

    async def switch_on(self, which):
        """-> error text or None"""
        try:
            await self.request("POST", which, "status/start")
        except Exception as ex:
            return "Proxmox said: %s" % ex
        return None if await self._wait(which, "running", 60) else \
            "Container %d didn't start. Look in Proxmox, under the container's Task History." % self.ids[which]

    async def switch_off(self, which):
        """A clean shutdown: never forced, so nothing is cut off while it saves. -> error text or None"""
        try:
            await self.request("POST", which, "status/shutdown", {"timeout": 300, "forceStop": 0})
        except Exception as ex:
            return "Proxmox said: %s" % ex
        return None if await self._wait(which, "stopped", 310) else \
            "Container %d is still running after 5 minutes. Look at it in Proxmox." % self.ids[which]
