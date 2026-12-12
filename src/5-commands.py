# --------------------------------------------------------------------------- slash commands
# Command groups: /7dtd (the game server), /bot (the bot itself), /help, /lol (League of Legends).
# Each area registers its own commands (files 6-9); the shared helpers live in the "kit" built here.


def register_commands(bot):
    group = app_commands.Group(name=bot.cfg.command_name, description="Manage the 7 Days to Die server")
    setup = app_commands.Group(name="setup", description="Set up channels and permissions", parent=group)
    backup = app_commands.Group(name="backup", description="World backups", parent=group)
    botg = app_commands.Group(name=bot.cfg.bot_command, description="Bot settings, permissions and updates",
                              default_permissions=discord.Permissions(manage_guild=True), guild_only=True)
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

    k = types.SimpleNamespace(
        group=group, setup=setup, backup=backup, botg=botg, N=N, B=B, require=require, require_admin=require_admin,
        need_server=need_server, by=by, player_autocomplete=player_autocomplete,
        creature_autocomplete=creature_autocomplete, banned_autocomplete=banned_autocomplete,
        set_channel=set_channel, missing_perms=missing_perms)
    register_7dtd(bot, k)
    register_bot(bot, k)
    register_lol(bot, k)
    register_help(bot, k)     # last: it lists the commands registered above


def register_help(bot, k):
    N, B = k.N, k.B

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
    LC = bot.cfg.lol_command
    LOL_CMDS = ["%s %s" % (LC, x) for x in ("champion", "item", "random", "teams", "patch", "profile", "live",
                                             "rotation", "link", "leaderboard", "unlink-user")]
    if bot.cfg.lol_enabled:
        HELP_CATEGORIES.append(("lol", "\u2694", "League of Legends",
                                "Champions, items, custom teams, ranks, live games, leaderboard", LOL_CMDS))
    OWNER_CMDS = set(g("backup restore"))
    EVERYONE_CMDS = {H, "%s settings" % B} | set(g("status", "players", "info", "slap")) | set(LOL_CMDS[:-1])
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
        added = []

        def game_extras():        # the two 7DTD pages without commands, at the end of the 7DTD section
            if added:
                return
            added.append(1)
            e.add_field(name="\U0001F4BB Game console", value="Handy game commands for `/%s cmd`\n*%d commands*" % (
                N, len(GAME_CONSOLE)))
            e.add_field(name="\U0001F4E1 Channels & automatic", value="What the bot posts and does by itself")
        for key, emoji, title, summary, paths in HELP_CATEGORIES:
            if key == "info":
                e.add_field(name="\u2501\u2501 \U0001F9DF 7 Days to Die server \u2501\u2501", inline=False,
                            value="Everything for the game server, under `/%s`" % N)
            if key == "lol":
                game_extras()
                e.add_field(name="\u2501\u2501 \u2694 League of Legends \u2501\u2501", inline=False,
                            value="Champions, teams and ranks, under `/%s`" % LC)
            have = [p for p in paths if p in cmds]
            mine = sum(1 for p in have if help_allowed(user, help_level(p)))
            e.add_field(name="%s %s" % (emoji, title),
                        value="%s\n*%d command%s%s*" % (summary, len(have), "" if len(have) == 1 else "s",
                                                       "" if mine == len(have) else ", %d for you" % mine))
        game_extras()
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
                if not cid:
                    return "*not set*"
                chan, here = bot.get_channel(cid), getattr(user, "guild", None)
                there = getattr(chan, "guild", None)
                if there is not None and here is not None and there.id != here.id:
                    return "*(in %s)*" % esc(there.name)
                return "<#%d>" % cid
            c = bot.cfg
            e = discord.Embed(title="\U0001F4E1 Channels & automatic messages", color=TEAL)
            rows = [(c.console_channel, "console", "live server log; admins type game commands here"),
                    (c.chat_channel, "chat", "talk with players in game"),
                    (c.shell_channel, "shell", "a shell on the server (owner only)"),
                    (c.info_channel, "info", "live display: address, password, players, stats"),
                    (c.backup_channel, "backups", "world backup reports and files")]
            if not bot.can_shell(user):
                rows = [r for r in rows if r[1] != "shell"]
            e.add_field(name="Channels", inline=False, value="\n".join(
                "%s **%s** · %s" % (ch(cid), name, what) for cid, name, what in rows))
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

    class TrustView(discord.ui.View):
        def __init__(self, owner_id):
            super().__init__(timeout=600)
            self.owner_id = owner_id

        @discord.ui.button(label="Turn on all commands here", emoji="\U0001F513", style=discord.ButtonStyle.primary)
        async def trust(self, inter: discord.Interaction, button: discord.ui.Button):
            if inter.user.id != self.owner_id or inter.user.id not in bot.owner_ids or not inter.guild:
                await inter.response.send_message(embed=err_embed("Only the bot's owner can do this."), ephemeral=True)
                return
            await inter.response.defer(ephemeral=True)
            await bot.set_trusted(inter.guild, True)
            button.disabled = True
            await inter.edit_original_response(view=self)
            await inter.followup.send(embed=trust_embed(inter.guild, True), ephemeral=True)

    def trust_embed(guild, trusted):
        if not trusted:
            return ok_embed("Public commands only in %s" % guild.name, "Only `/%s` and `/%s` stay here." % (
                bot.cfg.lol_command, H))
        return ok_embed("All commands on in %s" % guild.name, (
            "Press **Ctrl+R** if you don't see `/%s` yet.\n\nPeople with *Manage Server* here can use the admin "
            "commands. Setup, restores, `/%s` and the shell stay yours.\n\nWant the game chat or the info display "
            "in this server? Run `/%s setup chat` or `/%s setup info` here (each channel lives in one server).") % (
            N, B, N, N))

    k.trust_embed = trust_embed

    @bot.tree.command(name=H, description="All commands of this bot by category, with a menu to browse them")
    @app_commands.describe(category="Jump straight to a category")
    @app_commands.choices(category=[app_commands.Choice(name=t, value=k) for k, _, t, _, _ in HELP_CATEGORIES] + [
        app_commands.Choice(name="Game console commands", value="console"),
        app_commands.Choice(name="Channels & automatic", value="auto")])
    async def help_cmd(inter: discord.Interaction, category: Optional[app_commands.Choice[str]] = None):
        if not bot.is_trusted(inter.guild):
            # another Discord server: only the public commands exist there
            e = help_category(inter.user, "lol") if bot.cfg.lol_enabled else info_embed(
                "\U0001F916 Help", "This bot's commands work in its own server.")
            if inter.user.id in bot.owner_ids and inter.guild:     # only the bot's owner sees this
                home = bot.get_guild(bot.cfg.home_guild)
                e.add_field(name="\U0001F451 Only you see this", inline=False, value=(
                    "Here the bot only has the public commands. Press the button to turn on **all** commands in "
                    "**%s** too, like in %s:\n"
                    "• players get `/%s status`, `players`, `info`, `slap`…\n"
                    "• people with *Manage Server* here get the admin commands (kick, ban, restart, announce…)\n"
                    "• setup, restoring backups, `/%s` and the shell stay **only yours**\n"
                    "Undo any time with `/%s trust-server trusted:False`.") % (
                    esc(inter.guild.name), "**%s**" % esc(home.name) if home else "your own server", N, B, B))
                await inter.response.send_message(embed=e, view=TrustView(inter.user.id), ephemeral=True)
                return
            await inter.response.send_message(embed=e, ephemeral=True)
            return
        e = help_category(inter.user, category.value) if category else help_overview(inter.user)
        await inter.response.send_message(embed=e, view=HelpMenu(inter.user), ephemeral=True)

    bot.help_commands = help_commands
    bot.help_categories = HELP_CATEGORIES
