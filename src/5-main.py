# --------------------------------------------------------------------------- shell command: 7dtd repair | scan | backup | diagnose

CLI_HELP = """Usage: 7dtd <command>

  repair     fix a server that's stuck while starting (damaged world files)
             add --yes to skip the question, --reset-ok to also reset areas without a good backup
  scan       only check the world files, change nothing
  backup     make a world backup now
  backups    list the world backups
  restore    put a backup back:  7dtd restore <backup name|newest>  (only the damaged map parts)
             add --whole-world to put the whole world back, --reset-ok, --yes
  diagnose   check the server; with ANTHROPIC_API_KEY set, Claude explains what's wrong
"""


def cli_print(title, text=""):
    plain = re.sub(r"\*\*|`|\*", "", text)
    print("\n== %s ==\n%s" % (re.sub(r"[^\x20-\x7e]", "", title).strip(), plain))


async def cli_watch(cfg):
    """A StartupWatch that has read the current game log."""
    watch, gamelog = StartupWatch(), GameLog(cfg)

    async def pump():
        lines, replay = gamelog.read_new()
        for line in lines:
            watch.feed(line, live=not replay)
    await pump()
    if not game_process_running():
        watch.state = "offline"
    return watch, pump


async def cli_main(cfg, cmd, flags):
    N = cfg.command_name
    if cmd == "scan":
        watch, _ = await cli_watch(cfg)
        save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
        if not save:
            print("Couldn't find the world's save folder (set SAVE_DIR= in %s)." % cfg.path)
            return 1
        damaged, leftovers = scan_save(save, watch.region_errors)
        print("World:  %s\nServer: %s" % (save, watch.state))
        if not damaged and not leftovers:
            print("All region files look healthy.")
            return 0
        plan = restore_plan(cfg, list(damaged), save)
        for n, why in damaged.items():
            print("  DAMAGED  %-20s %-28s %s" % (n, why, "good copy in " + plan[n]["name"] if plan[n] else "no good backup"))
        for n in leftovers:
            print("  LEFTOVER %s" % n)
        print("\nFix it with:  7dtd repair")
        return 2
    if cmd == "backup":
        save = find_save_dir(cfg)
        if not save:
            print("Couldn't find the world's save folder (set SAVE_DIR= in %s)." % cfg.path)
            return 1
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running.")
            return 1
        try:
            if game_process_running():
                await telnet_oneshot(cfg, ["saveworld"])
            b = await make_backup(cfg, save)
        finally:
            lock.release()
        print("Backup made: %s (%s)" % (b["path"], human_size(b["size"])))
        return 0
    if cmd == "backups":
        items = list_backups(cfg)
        if not items:
            print("No backups yet (folder: %s). Make one with: 7dtd backup" % backup_folder(cfg))
        for b in items:
            print("  %-45s %s" % (b["name"], re.sub(r"[^\x20-\x7e]", "", backup_label(b).replace("\U0001F4CC", "[kept]")).strip()))
        return 0
    if cmd == "restore":
        names = [a for a in flags if not a.startswith("--")]
        items = list_backups(cfg)
        whole = "--whole-world" in flags
        if not names:
            print("Which backup? Pick one from: 7dtd backups   (or use: 7dtd restore newest)")
            return 1
        if names[0] == "newest":
            b = next((x for x in items if not x["damaged"]), None)
        else:
            b = next((x for x in items if names[0] in (x["name"], x["name"][:-7], x["name"][6:21])), None)
        if not b:
            print("No such backup. See: 7dtd backups")
            return 1
        if whole and b["damaged"]:
            print("That backup has damaged files (%s); pick a clean one for the whole world." % ", ".join(b["damaged"]))
            return 1
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running (maybe from Discord).")
            return 1
        try:
            watch, pump = await cli_watch(cfg)
            if "--yes" not in flags and sys.stdin.isatty():
                print("Backup: %s\nI'll stop the game server, make a safety backup and put back %s." % (
                    b["name"], "the WHOLE world" if whole else "the damaged map parts"))
                if input("Continue? [Y/n] ").strip().lower() not in ("", "y", "yes"):
                    return 1

            async def progress(text):
                print("  " + re.sub(r"[^\x20-\x7e]", "", text).strip())
            rep = await restore_world(cfg, GameControl(cfg), watch, pump, progress, b,
                                      only_damaged=not whole, allow_reset="--reset-ok" in flags)
        finally:
            lock.release()
        title, text, _ = restore_summary(rep, N)
        cli_print(title, text.replace("`what: whole world`", "--whole-world").replace("`allow_reset:True`", "--reset-ok"))
        return 0 if rep.get("result") in ("ready", "clean", "not_started", "timeout") else 1
    if cmd == "diagnose":
        watch, _ = await cli_watch(cfg)
        report = diagnosis_report(cfg, watch, None)
        print(report)
        if cfg.anthropic_key:
            print("\nAsking Claude…")
            title, text = await ask_claude(cfg, report, " ".join(a for a in flags if not a.startswith("--")))
            cli_print(title, text)
        else:
            print("\n(Add ANTHROPIC_API_KEY to %s to also get Claude's explanation.)" % cfg.path)
        return 0
    if cmd == "repair":
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running (maybe from Discord).")
            return 1
        try:
            watch, pump = await cli_watch(cfg)
            allow_reset = "--reset-ok" in flags
            print("Server: %s" % watch.state)

            async def progress(text):
                print("  " + re.sub(r"[^\x20-\x7e]", "", text).strip())
            if "--yes" not in flags and sys.stdin.isatty():
                save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
                damaged, _ = scan_save(save, watch.region_errors) if save else ({}, [])
                if damaged:
                    print("Damaged world files: %s" % ", ".join(damaged))
                    print("I'll stop the game server, make a safety backup, fix these files and start it again.")
                    if input("Continue? [Y/n] ").strip().lower() not in ("", "y", "yes"):
                        return 1
            rep = await repair_world(cfg, GameControl(cfg), watch, pump, progress, allow_reset=allow_reset)
        finally:
            lock.release()
        title, text, _ = repair_summary(rep, N)
        text = text.replace("/%s repair allow_reset:True" % N, "7dtd repair --reset-ok")
        cli_print(title, text)
        return 0 if rep.get("result") in ("ready", "clean", "fixed_offline", "not_started") else 1
    print(CLI_HELP)
    return 0 if cmd in ("help", "--help", "-h") else 1


# --------------------------------------------------------------------------- main


async def amain(cfg):
    bot = Bridge(cfg)
    async with bot:
        await bot.start(cfg.token)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("discord").setLevel(logging.WARNING)
    args = sys.argv[1:]
    cli = None
    if args and args[0] == "--cli":
        cli = args[1] if len(args) > 1 else "help"
        args = args[2:]
    flags = [a for a in args if a.startswith("--") or not a.endswith(".env")]
    paths = [a for a in args if a.endswith(".env")]
    path = paths[0] if paths else os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.env")
    cfg = Config(path)
    if cli:
        logging.getLogger().setLevel(logging.WARNING)
        raise SystemExit(asyncio.run(cli_main(cfg, cli, flags)))
    if not cfg.token:
        raise SystemExit("DISCORD_TOKEN is not set in %s" % path)
    try:
        asyncio.run(amain(cfg))
    except discord.LoginFailure:
        raise SystemExit("Discord rejected the bot token. Check DISCORD_TOKEN in %s" % path)
    except discord.PrivilegedIntentsRequired:
        raise SystemExit(
            "Enable 'MESSAGE CONTENT INTENT' for your bot: Discord Developer Portal -> your app -> Bot -> "
            "Privileged Gateway Intents."
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
