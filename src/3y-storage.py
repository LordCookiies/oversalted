# --------------------------------------------------------------------------- how full the disk is, and cleaning up leftovers
# Works on the machine this runs on: the bot's own container, and (through the helper) the game's.
# A report: {"total", "free", "parts": [[label, bytes]], "junk": [[label, bytes, files]]}

import stat

DAY = 86400


def junk_kinds(cfg, game):
    """[(label, [patterns], minimum age in days)]: files nobody needs any more. NEVER worlds, finished backups or settings."""
    kinds = [
        ("Downloaded packages", ["/var/cache/apt/archives/*.deb", "/var/cache/apt/archives/partial/*"], 0.05),
        ("Old system logs", ["/var/log/*.gz", "/var/log/*.[0-9]", "/var/log/apt/*.gz", "/var/log/journal/*/*@*.journal"], 7),
    ]
    if game:
        if cfg.server_dir and not cfg.log_file:
            kinds.append(("Old game logs", [os.path.join(glob.escape(cfg.server_dir), "output_log*.txt")], 7))
        kinds.append(("Steam crash dumps", ["/tmp/dumps/*"], 7))
        kinds.append(("Unfinished backups", [os.path.join(glob.escape(cfg.backup_dir or os.path.join(APP_DIR, "world-backups")),
                                                          ".world-*.part")], 1))
    return kinds


def junk_files(cfg, game):
    """[(label, [(path, bytes)])]"""
    in_use = find_log_file(cfg) if game else None
    out = []
    for label, patterns, days in junk_kinds(cfg, game):
        files = []
        for path in sorted({p for pattern in patterns for p in glob.glob(pattern)}):
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_mtime < time.time() - days * DAY and path != in_use:
                files.append((path, st.st_blocks * 512))
        out.append((label, files))
    return out


def folder_size(path):
    total, todo = 0, [path] if path else []
    while todo:
        try:
            with os.scandir(todo.pop()) as items:
                for x in items:
                    try:
                        if x.is_dir(follow_symlinks=False):
                            todo.append(x.path)
                        else:
                            total += x.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def storage_report(cfg, game):
    def inside(path, folder):
        return bool(path and folder) and os.path.realpath(path).startswith(os.path.realpath(folder).rstrip("/") + "/")
    if game:
        save, backups, server = find_save_dir(cfg), backup_folder(cfg), cfg.server_dir
        world, kept, files = folder_size(save), folder_size(backups), folder_size(server)
        files -= (world if inside(save, server) else 0) + (kept if inside(backups, server) else 0)
        parts = [["World", world], ["Backups", kept], ["Game files", files]]
        du = shutil.disk_usage(save or server or "/")
    else:
        parts, du = [["The bot", folder_size(APP_DIR)]], shutil.disk_usage(APP_DIR)
    junk = [[label, sum(b for _, b in files), len(files)] for label, files in junk_files(cfg, game) if files]
    # "free" as programs see it; what is kept back for the system counts as used
    return {"total": du.total, "free": du.free, "parts": parts, "junk": junk}


def storage_clean(cfg, game):
    """Remove the leftovers. -> [bytes, files]"""
    freed = count = 0
    for label, files in junk_files(cfg, game):
        for path, size in files:
            try:
                os.remove(path)
            except OSError:
                continue
            freed, count = freed + size, count + 1
    log.info("Cleaned up %d leftover files (%d bytes)", count, freed)
    return [freed, count]
