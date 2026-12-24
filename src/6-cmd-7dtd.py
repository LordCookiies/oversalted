# --------------------------------------------------------------------------- /7dtd: the game server


def register_7dtd(bot, k):
    group, setup, backup, N = k.group, k.setup, k.backup, k.N
    require, require_admin, need_server, by = k.require, k.require_admin, k.need_server, k.by
    player_autocomplete, creature_autocomplete, banned_autocomplete, set_channel = k.player_autocomplete, k.creature_autocomplete, k.banned_autocomplete, k.set_channel
    missing_perms = k.missing_perms

    # ---------------- info
    @group.command(name="status", description="Server status, in-game time and players online")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def status(inter: discord.Interaction):
        await inter.response.defer()
        if not await need_server(inter):
            return
        total, names = parse_players(await bot.console_lines_cached("lp"))
        day, clock = parse_time(await bot.console_lines_cached("gettime"))
        freq = int(xml_props(find_server_config(bot.cfg)).get("BloodMoonFrequency") or 7) or 7
        e = discord.Embed(title="\U0001F9DF 7 Days to Die server", color=GREEN)
        e.add_field(name="Status", value="\U0001F7E2 Online")
        e.add_field(name="Game time", value="\U0001F552 Day %s, %s" % (day, clock) if day else "unknown")
        if day:
            left = (freq - day % freq) % freq
            e.add_field(name="Blood moon", value="\U0001F315 **TONIGHT!**" if left == 0
                        else "in %d day%s" % (left, "" if left == 1 else "s"))
        version = await bot.game_version()
        if version:
            e.add_field(name="Version", value=esc(version))
        e.add_field(name="Players (%d)" % total, value=esc(", ".join(names))[:1000] or "nobody online", inline=False)
        if bot.cfg.server_address:
            e.set_footer(text="Join: %s" % bot.cfg.server_address)
        await inter.followup.send(embed=e)

    @group.command(name="players", description="List the players that are online")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def players(inter: discord.Interaction):
        await inter.response.defer()
        if not await need_server(inter):
            return
        total, names = parse_players(await bot.console_lines_cached("lp"))
        body = "\n".join("• " + esc(n) for n in names)[:EMBED_TEXT_LIMIT] or "Nobody is online right now."
        await inter.followup.send(embed=info_embed("\U0001F465 %d player(s) online" % total, body))

    # ---------------- player stats
    def known_players():
        """Everyone the bot has seen, most recently seen first."""
        ps = list(bot.stats.data.get("players", {}).items())
        return sorted(ps, key=lambda kp: kp[1].get("last", 0), reverse=True)

    async def known_player_autocomplete(inter, current):
        cur = current.lower()
        names = [p["name"] for _, p in known_players() if cur in p.get("name", "").lower()]
        return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names[:25]]

    def find_player(name, exact=False):
        ps = known_players()
        low = name.strip().lower()
        for k, p in ps:
            if p.get("name", "").lower() == low:
                return k, p
        if exact:
            return None, None
        hits = [(k, p) for k, p in ps if low in p.get("name", "").lower()]
        return hits[0] if len(hits) == 1 else (None, None)

    def kd(p):
        return p.get("zombies", 0) / max(p.get("deaths", 0), 1)

    STAT_VALUES = {   # key: (label, emoji, value of a player, shown as)
        "kills": ("Zombie kills", "\U0001F9DF", lambda p: p.get("zombies", 0), lambda v: format(int(v), ",")),
        "playtime": ("Time played", "⏱", lambda p: p.get("time", 0), ago),
        "deaths": ("Deaths", "\U0001F480", lambda p: p.get("deaths", 0), lambda v: format(int(v), ",")),
        "kd": ("Kills per death", "⚖", kd, lambda v: "%.1f" % v),
        "distance": ("Distance travelled", "\U0001F3C3", lambda p: p.get("dist", 0), lambda v: "%.1f km" % (v / 1000)),
        "level": ("Level", "⭐", lambda p: p.get("level", 0), lambda v: str(int(v))),
        "pvp": ("Player kills", "⚔", lambda p: p.get("pvp", 0), lambda v: format(int(v), ",")),
        "bloodmoon": ("Blood moon time", "\U0001F315", lambda p: p.get("bm_time", 0), ago),
        "chat": ("Chat messages", "\U0001F4AC", lambda p: p.get("chats", 0), lambda v: format(int(v), ",")),
    }

    def rank_of(key, what):
        value = STAT_VALUES[what][2]
        ps = sorted(bot.stats.data.get("players", {}).items(), key=lambda kp: value(kp[1]), reverse=True)
        for i, (k, p) in enumerate(ps, 1):
            if k == key:
                return i, len(ps)
        return None, len(ps)

    STAT_TITLES = [(5000, "\U0001F451 Apocalypse Legend"), (1500, "☠ Undead Slayer"), (500, "\U0001F9DF Zombie Hunter"),
                   (100, "\U0001FA93 Survivor"), (25, "\U0001F52A Scavenger"), (0, "\U0001F423 Fresh Meat")]

    def badges(p):
        h = p.get("time", 0) / 3600
        out = []
        for need, text in ((1000, "\U0001F5E1 1,000 kills"), (100, "\U0001FA78 100 kills")):
            if p.get("zombies", 0) >= need:
                out.append(text)
                break
        if p.get("dist", 0) >= 42195:
            out.append("\U0001F3C5 Ran a marathon (42 km)")
        if p.get("bm_time", 0) >= 3 * 3600 and not p.get("bm_deaths"):
            out.append("\U0001F315 Blood moon veteran, never died in one")
        elif p.get("bm_time", 0) >= 1800:
            out.append("\U0001F315 Survived a blood moon")
        if h >= 2 and p.get("night", 0) / max(p.get("time", 1), 1) > 0.5:
            out.append("\U0001F989 Night owl")
        if h >= 100:
            out.append("⌛ 100 hours in")
        elif h >= 24:
            out.append("⌛ A full day of play")
        if p.get("deaths", 0) >= 50:
            out.append("⚰ Professional corpse (50 deaths)")
        if h >= 5 and p.get("deaths", 0) == 0:
            out.append("\U0001F6E1 Never died")
        if p.get("chats", 0) >= 500:
            out.append("\U0001F4AC Chatterbox")
        if p.get("max_y", 0) >= 200:
            out.append("\U0001F3D4 Sky high")
        if p.get("min_y", 255) <= 5:
            out.append("⛏ Dug to bedrock")
        if p.get("longest", 0) >= 6 * 3600:
            out.append("\U0001FAAB No sleep (6h session)")
        return out

    def fun_facts(p):
        h = p.get("time", 0) / 3600
        z, d = p.get("zombies", 0), p.get("deaths", 0)
        out = []
        if z and h >= 0.5:
            out.append("Kills a zombie every **%s** of play time." % ago(p["time"] / z))
        if d and h >= 1:
            out.append("Dies about every **%s**. Stay safe out there." % ago(p["time"] / d))
        if p.get("dist", 0) >= 1000:
            out.append("Has travelled **%.1f km**: that's %d football pitches." % (p["dist"] / 1000, p["dist"] // 105))
        if p.get("killed_by"):
            who, n = max(p["killed_by"].items(), key=lambda kv: kv[1])
            out.append("Nemesis: **%s**, who killed them %d time%s." % (esc(who), n, "" if n == 1 else "s"))
        if p.get("victims"):
            who, n = max(p["victims"].items(), key=lambda kv: kv[1])
            out.append("Favourite victim: **%s** (%d kill%s)." % (esc(who), n, "" if n == 1 else "s"))
        if z >= 100:
            out.append("That's **%d** zombie heads. A small horde of their own." % z)
        if p.get("night", 0) > 3600:
            out.append("Spent **%s** outside at night, when the zombies run." % ago(p["night"]))
        if d and z:
            out.append("For every death, **%.1f** zombies paid the price." % (z / d))
        return out

    @group.command(name="stats", description="Stats of a player: kills, deaths, play time, distance, badges and more")
    @app_commands.describe(player="Player name (empty = you, if your Discord name matches)")
    @app_commands.autocomplete(player=known_player_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def player_stats(inter: discord.Interaction, player: Optional[str] = None):
        if not bot.stats.data.get("players"):
            await inter.response.send_message(embed=info_embed("\U0001F4CA No stats yet", (
                "The bot collects stats while people play. Check back after someone has been online.")), ephemeral=True)
            return
        names = [player] if player else [getattr(inter.user, "display_name", ""), getattr(inter.user, "global_name", ""),
                                         inter.user.name]
        key = p = None
        for n in names:
            if n:
                key, p = find_player(n, exact=not player)
                if key:
                    break
        if not key:
            recent = ", ".join("`%s`" % esc(q["name"]) for _, q in known_players()[:8])
            await inter.response.send_message(embed=err_embed((
                "I don't know a player called **%s**. Pick one from the list while typing.\nRecent players: %s" % (
                    esc(player), recent)) if player else (
                "Type a player name: `/%s stats player:` (names are suggested while you type).\nRecent players: %s" % (
                    N, recent)), "Who?"), ephemeral=True)
            return
        title = next(t for need, t in STAT_TITLES if p.get("zombies", 0) >= need)
        online = key in bot.stats.online
        e = discord.Embed(title="\U0001F4CA %s" % esc(p["name"]), color=GREEN if online else BLURPLE,
                          description="**%s**\n%s" % (title, "\U0001F7E2 Online now" if online else
                                                      "Last seen %s ago" % ago(time.time() - p.get("last", time.time()))))
        r, total = rank_of(key, "kills")
        e.add_field(name="\U0001F9DF Zombie kills", value="**%s**\n#%d of %d" % (format(p.get("zombies", 0), ","), r, total))
        e.add_field(name="\U0001F480 Deaths", value="**%s**\n%.1f kills per death" % (format(p.get("deaths", 0), ","), kd(p)))
        r, _ = rank_of(key, "playtime")
        e.add_field(name="⏱ Time played", value="**%s**\n#%d · %d session%s" % (
            ago(p.get("time", 0)), r, p.get("sessions", 0), "" if p.get("sessions", 0) == 1 else "s"))
        e.add_field(name="⭐ Level", value="**%d**%s" % (p.get("level", 0), "\nscore %s" % format(p["score"], ",")
                                                            if p.get("score") else ""))
        e.add_field(name="\U0001F3C3 Travelled", value="**%.1f km**" % (p.get("dist", 0) / 1000))
        if p.get("longest"):
            e.add_field(name="\U0001FAAB Longest session", value="**%s**" % ago(p["longest"]))
        if p.get("pvp") or p.get("killed_by"):
            pk = "**%d** player kill%s" % (p.get("pvp", 0), "" if p.get("pvp", 0) == 1 else "s")
            if p.get("killed_by"):
                pk += "\nkilled by players %d×" % sum(p["killed_by"].values())
            e.add_field(name="⚔ PvP", value=pk)
        if p.get("bm_time"):
            e.add_field(name="\U0001F315 Blood moons", value="**%s** in the horde\n%d death%s there" % (
                ago(p["bm_time"]), p.get("bm_deaths", 0), "" if p.get("bm_deaths", 0) == 1 else "s"))
        if "max_y" in p:
            e.add_field(name="\U0001F3D4 Height records", value="highest **%d** · deepest **%d**" % (
                p["max_y"], p["min_y"]))
        if p.get("chats"):
            e.add_field(name="\U0001F4AC Chat", value="**%s** messages" % format(p["chats"], ","))
        b = badges(p)
        if b:
            e.add_field(name="\U0001F3C5 Badges", value="\n".join(b)[:1024], inline=False)
        facts = fun_facts(p)
        if facts:
            e.add_field(name="\U0001F3B2 Fun fact", value=random.choice(facts), inline=False)
        e.set_footer(text="First seen %s ago · /%s top for leaderboards" % (ago(time.time() - p.get("first", time.time())), N))
        await inter.response.send_message(embed=e)

    @group.command(name="top", description="Leaderboards: most kills, play time, deaths, distance and more")
    @app_commands.describe(what="What to rank by (default: zombie kills)")
    @app_commands.choices(what=[app_commands.Choice(name=v[0], value=k) for k, v in STAT_VALUES.items()])
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def top(inter: discord.Interaction, what: Optional[app_commands.Choice[str]] = None):
        key = what.value if what else "kills"
        label, emoji, value, show = STAT_VALUES[key]
        ps = [p for p in bot.stats.data.get("players", {}).values() if value(p)]
        ps.sort(key=value, reverse=True)
        if not ps:
            await inter.response.send_message(embed=info_embed("%s %s" % (emoji, label), "Nobody on this list yet."))
            return
        medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
        online_names = {q.get("name") for k, q in bot.stats.data["players"].items() if k in bot.stats.online}
        rows = ["%s **%s** · %s%s" % (medals[i] if i < 3 else "`%2d.`" % (i + 1), esc(p["name"]), show(value(p)),
                                      " \U0001F7E2" if p["name"] in online_names else "")
                for i, p in enumerate(ps[:10])]
        e = discord.Embed(title="%s Top %s" % (emoji, label.lower()), color=BLURPLE, description="\n".join(rows))
        e.set_footer(text="%d players · /%s stats <player> for details" % (len(bot.stats.data["players"]), N))
        await inter.response.send_message(embed=e)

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
    ] + ([app_commands.Choice(name="off: stop it and switch its whole container off", value="off")]
         if GAME and bot.power is not None and bot.power.can("game") else []))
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
                return await game_shell(cfg, "stop")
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
        if a == "off":
            await switch_off(inter, stop)
            return
        if GAME and not GAME.connected:
            if a == "stop":
                await inter.followup.send(embed=embed("\U0001F4A4 Already off" if GAME.off else "Can't stop it", GAME.why(), SLATE))
                return
            a = "start"
            note = await inter.followup.send(embed=embed("\U0001F50C Switching the container on…", (
                "This takes about a minute."), YELLOW, footer=by(inter)), wait=True)
            err = await bot.wake_game()
            if err:
                await note.edit(embed=err_embed(err, "Couldn't switch it on"))
                return
            await note.edit(embed=ok_embed("Container is on", None, footer=by(inter)))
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
            rc, out = await game_shell(cfg, "start")
        elif a == "stop":
            rc, out = await stop()
        elif cfg.restart_cmd:
            await warn_players("Server is restarting in 5 seconds (requested from Discord)")
            rc, out = await game_shell(cfg, "restart")
        else:
            rc, out = await stop()
            await asyncio.sleep(10)
            rc2, out2 = await game_shell(cfg, "start")
            rc, out = rc or rc2, (out + "\n" + out2).strip()
        lines = [l for l in out.splitlines() if l.strip()] if out else None
        if rc == 0:
            done = {"start": ("\U0001F7E2 Server is starting", "It needs 1-3 minutes to load. The console channel says when it's online."),
                    "stop": ("\U0001F534 Server stopped", "The world was saved." + (
                        "\nNot playing for a while? `/%s server off` also frees its memory." % N
                        if GAME and bot.power is not None and bot.power.can("game") else "")),
                    "restart": ("\U0001F504 Server restarting", "Back online in 1-3 minutes.")}[a]
            e = embed(done[0], done[1], GREEN, output=lines, footer=by(inter))
        else:
            e = embed("⚠️ %s failed" % a.capitalize(), None, RED, output=lines or ["exit code %s" % rc], footer=by(inter))
        await msg.edit(embed=e)

    async def switch_off(inter, stop):
        """Stop the game the normal way, then shut its container down."""
        if bot.repairing or bot.backing_up:
            await inter.followup.send(embed=err_embed("A repair, restore or backup is running. Try again when it's done.", "Busy"))
            return
        if GAME.off:
            await inter.followup.send(embed=embed("\U0001F4A4 Already off", GAME.why(), SLATE))
            return
        msg = await inter.followup.send(embed=embed("⏹ Stopping the game…", "Players get a 5 second warning.", YELLOW,
                                                    footer=by(inter)), wait=True)
        if game_process_running():
            await stop()
            for _ in range(180):
                if not game_process_running():
                    break
                await asyncio.sleep(1)
            else:
                await msg.edit(embed=err_embed("The game didn't stop within 3 minutes, so I left the container on.",
                                               "Not switched off"))
                return
        await msg.edit(embed=embed("\U0001F50C Switching the container off…", None, YELLOW, footer=by(inter)))
        err = await bot.power.switch_off("game")
        await bot.refresh_info()
        await msg.edit(embed=err_embed(err, "Couldn't switch it off") if err else embed(
            "\U0001F4A4 7 Days to Die is switched off", "The world was saved and the container's memory is free again.\n"
            "Play again with `/%s server start`." % N, GREEN, footer=by(inter)))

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
        if GAME and not GAME.connected:
            await inter.followup.send(embed=err_embed(GAME.why(), "Can't update now"))
            return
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

    async def world_backups(fresh):
        return [{"name": b["name"], "time": b["time"], "size": b["size"], "keep": b.get("keep"), "path": b.get("path"),
                 "extra": " · ".join(x for x in (b["tag"], "\u26A0 %d damaged" % len(b["damaged"]) if b["damaged"] else
                                                 "\u2705 clean" if b.get("checked", True) else "") if x)}
                for b in list_backups(bot.cfg) if b["name"] not in gone]

    gone = set()        # just deleted: the helper's next report still has to leave them out

    async def world_delete(b):
        if not GAME and not bot.world_lock.acquire():
            raise RuntimeError("a repair, restore or backup is running.")
        try:
            await delete_backup(b)
            gone.add(b["name"])
        finally:
            if not GAME:
                bot.world_lock.release()

    backups = BackupSource(
        "7 Days to Die backups", world_backups, lambda b: backup_chunks(b, SHARE_PIECE), world_delete,
        lambda: "a repair, restore or backup is running." if bot.repairing or bot.backing_up or bot.updating else "",
        lambda: "every %gh, the newest %d and one per day for a week" % (bot.cfg.backup_hours, bot.cfg.backup_keep))

    @backup.command(name="list", description="All 7 Days world backups, with download and delete buttons (admin)")
    async def backup_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer(ephemeral=True)
        await send_backup_list(bot, inter, backups, by)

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
        try:
            await keep_backup(b, keep)
        except (OSError, RuntimeError) as ex:
            await inter.response.send_message(embed=err_embed(str(ex)), ephemeral=True)
            return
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

    @setup.command(name="console", description="Choose the channel for the live server console (leave empty = off)")
    async def setup_console(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "CONSOLE_CHANNEL_ID", "console_channel", channel, "Console")

    @setup.command(name="chat", description="Choose the channel for game chat (leave empty = off)")
    async def setup_chat(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "CHAT_CHANNEL_ID", "chat_channel", channel, "Chat")

    @setup.command(name="backups", description="Choose the channel where world backups are posted (empty = off)")
    @app_commands.describe(channel="Channel for backup reports and files", upload="Also upload the backup files when they fit")
    async def setup_backups(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                            upload: Optional[bool] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        if upload is not None and bot.is_home_admin(inter.user):      # uploads only happen in the home server
            bot.cfg.backup_upload = upload
            bot.cfg.save("BACKUP_UPLOAD", "true" if upload else "false")
        here = bot.gs(inter.guild)
        here.backup_channel = channel.id if channel else 0
        here.save("BACKUP_CHANNEL_ID", channel.id if channel else "")
        uploads = bot.cfg.backup_upload
        if not channel:
            await inter.response.send_message(embed=ok_embed("Backup channel turned off",
                                                             "Backups are still made and kept on the server."))
            return
        await inter.response.send_message(embed=ok_embed("Backup channel set", (
            "World backups are posted in %s%s.\nThe server keeps them too: every %sh (when someone played), "
            "the newest %d plus one per day for a week.%s") % (
            channel.mention, " with the files when they fit" if uploads else "",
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
        here = bot.gs(inter.guild)          # each Discord server has its own display
        if (address is not None or show_password is not None) and not bot.is_home_admin(inter.user):
            address = show_password = None   # address and password visibility are set in the home server
        if address is not None:
            c.server_address = address.strip()
            c.save("SERVER_ADDRESS", c.server_address)
        if show_password is not None:
            c.show_password = show_password
            c.save("SHOW_PASSWORD", "true" if show_password else "false")
        if channel is None:
            if address is None and show_password is None:
                here.info_channel, here.info_message = 0, 0
                here.save("INFO_CHANNEL_ID", "")
                here.save("INFO_MESSAGE_ID", "")
                await inter.response.send_message(embed=ok_embed("Info display turned off"))
            else:
                await inter.response.send_message(embed=ok_embed("Info display updated"))
                await bot.refresh_info()
            return
        if channel.id != here.info_channel:
            here.info_channel, here.info_message = channel.id, 0
            here.save("INFO_CHANNEL_ID", channel.id)
            here.save("INFO_MESSAGE_ID", "")
        warn = ""
        if c.show_password and xml_props(find_server_config(c)).get("ServerPassword"):
            warn = "\n\n\U0001F511 The server password is shown there: everyone who can see %s can read it." % channel.mention
        await inter.response.send_message(embed=ok_embed("Info display set", "It's in %s and updates every minute.%s%s" % (
            channel.mention, warn, missing_perms(channel))))
        await bot.refresh_info()
