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
        if GAME and GAME.off:
            await inter.followup.send(embed=embed("\U0001F4A4 7 Days to Die is switched off", (
                "Its container is off. An admin can start it with `/%s server start`.") % N, SLATE))
            return False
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
        "mc_console_channel": ("⛏ Minecraft console", "The live Minecraft server log appears here.\n"
                               "Admins can type any Minecraft command in this channel (e.g. `list`, `time set day`, "
                               "`whitelist add Steve`); the answer is shown below it."),
        "mc_chat_channel": ("⛏ Minecraft chat", "Minecraft chat, joins, leaves, deaths and advancements show up here.\n"
                            "Type here to talk to the players in game."),
    }

    async def set_channel(inter, key, attr, channel, label):
        # the shell channel is one for the whole bot; the others belong to this Discord server
        st = here = bot.gs(inter.guild)      # every Discord server has its own channels
        if channel:
            for other_attr, other_label, other in (("console_channel", "console", here), ("chat_channel", "chat", here),
                                                   ("shell_channel", "shell", here),
                                                   ("mc_console_channel", "Minecraft console", here),
                                                   ("mc_chat_channel", "Minecraft chat", here)):
                if other_attr != attr and getattr(other, other_attr) == channel.id:
                    await inter.response.send_message(embed=err_embed(
                        "%s is already the **%s** channel. Use a different channel." % (channel.mention, other_label)),
                        ephemeral=True)
                    return False
        value = channel.id if channel else 0
        setattr(st, attr, value)
        st.save(key, value or "")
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
    register_mc(bot, k)
    register_help(bot, k)     # last: it lists the commands registered above


def register_help(bot, k):
    """/help: a start page and one page per game, with buttons. Everyone sees only what they can use."""
    N, B = k.N, k.B
    H, MC, LC = bot.cfg.help_command, bot.cfg.mc_command, bot.cfg.lol_command
    EVERYONE, ADMIN, OWNER = "", " \U0001F512", " \U0001F451"

    # Both games have the same sections in the same order.
    # page: (key, emoji, button, colour, [(section, who, [(command(s), what it does)])])
    # "a|b|c" = several commands on one line; "group: a b c" = the parts of one command group
    def game_page(key, emoji, label, colour, c, extra_all, server_extra, players_extra, middle, problems):
        return (key, emoji, label, colour, [
            ("\U0001F44B For everyone", EVERYONE, [
                (c + " status", "Is the server online, and who's playing?"),
                (c + " players", "Everyone who is online"),
                (c + " info", "How to join: address and more"),
                (c + " stats", "Your stats card, or someone else's"),
                (c + " top", "Leaderboards")] + extra_all),
            ("\U0001F5A5 Server", ADMIN, [
                (c + " server", "Start, stop, restart or switch off" if bot.power is not None and bot.power.can(key.replace("7dtd", "game"))
                 else "Start, stop or restart it"),
                (c + " update", "Install the newest game version"),
                (c + " announce", "Big message to everyone in game")] + server_extra + [
                (c + " cmd", "Run any console command")]),
            ("\U0001F465 Players", ADMIN, [
                ("%s kick|%s ban|%s unban" % (c, c, c), "Remove someone, or let them back in")] + players_extra)] + middle + [
            ("\U0001F4BE World backups", ADMIN, [
                (c + " backup now", "Make one right now"),
                (c + " backup list", "See all backups"),
                (c + " backup keep", "Never delete this one"),
                (c + " backup restore", "Put a backup back")]),
            ("\U0001F6E0 Something wrong?", ADMIN, [
                (c + " diagnose", "Check the server and explain what's wrong")] + problems),
            ("\U0001F4E1 Channels", OWNER, [
                (c + " setup: console chat info backups", "Choose where the bot posts what")]),
        ])

    PAGES = [game_page(
        "7dtd", "\U0001F9DF", "7 Days to Die", RED, N,
        [(N + " slap", "Slap someone in game chat")], [], [],
        [("\U0001F3AE Fun", ADMIN, [
            (N + " spawn", "Send creatures to someone"), (N + " horde", "Send a wandering horde"),
            (N + " airdrop", "Drop a supply crate"), (N + " time", "Skip to morning or night")])],
        [(N + " repair", "Fix a server that hangs while starting")])]
    if bot.mc is not None:
        PAGES.append(game_page(
            "mc", "⛏", "Minecraft", GREEN, MC, [], [],
            [(MC + " whitelist: add remove list on off", "Who may join"), (MC + " op", "Make someone an operator")],
            [("\U0001F30D World", ADMIN, [
                (MC + " world difficulty", "Peaceful, easy, normal or hard"),
                (MC + " world rule", "PvP, sleeping, death messages"),
                (MC + " world save", "Save the world now")])], []))
    if bot.cfg.lol_enabled:
        PAGES.append(("lol", "⚔", "League of Legends", BLURPLE, [
            ("\U0001F3B2 Play", EVERYONE, [
                (LC + " random", "Get a random champion"),
                (LC + " teams", "Split your voice channel into two teams"),
                (LC + " champion", "Abilities, tips and builds"),
                (LC + " item", "What an item does"),
                (LC + " rotation", "This week's free champions"),
                (LC + " patch", "The current patch")]),
            ("\U0001F4CA Players", EVERYONE, [
                (LC + " link", "Link your Riot account (do this first)"),
                (LC + " profile", "Rank, best champions, recent games"),
                (LC + " live", "Is someone in a game right now?"),
                (LC + " leaderboard", "Ranking of everyone here")]),
            ("\U0001F527 Manage", ADMIN, [(LC + " unlink-user", "Remove someone's Riot account")])]))
    PAGES.append(("bot", "\U0001F916", "Bot", SLATE, [
        ("\U0001F4CB See", ADMIN, [
            (B + " settings", "All settings and connections"),
            (B + " changelog", "What's new, or choose its channel")]),
        ("⚙ Change", OWNER, [
            (B + " admin-role", "Who may use the " + ADMIN.strip() + " commands"),
            (B + " status-line", "The changing text under the bot's name"),
            (B + " update", "Install the newest bot version"),
            (B + " shell|%s shell-user" % B, "A private channel with a server shell")])]))
    CONSOLE = {"7dtd": ("console_channel", ("lp", "saveworld", "gettime", "help")),
               "mc": ("mc_console_channel", ("list", "save-all", "say hello", "help"))}

    def paths_of(text):
        """The full command names on a line."""
        if ": " in text:
            group, parts = text.split(": ")
            return ["%s %s" % (group, p) for p in parts.split()]
        return text.split("|")

    # who may use what (the commands check this themselves; this decides what is shown)
    WHO = {p: who for page in PAGES for _, who, rows in page[4] for text, _ in rows for p in paths_of(text)}
    WHO.update({N + " backup restore": OWNER, MC + " backup restore": OWNER, MC + " op": OWNER, H: EVERYONE})
    BOT_OWNER = {N + " backup restore", MC + " backup restore"} | {"%s %s" % (B, x) for x in ("update", "shell", "shell-user")}

    def allowed(user, path):
        if path in BOT_OWNER:
            return bot.is_owner(user)
        if path == B + " status-line":
            return bot.is_home_admin(user)
        who = WHO.get(path, ADMIN)
        return who == EVERYONE or (bot.is_admin(user) if who == ADMIN else bot.is_setup_admin(user))

    def help_commands():
        """{path: description} of every command that exists, read from the real commands."""
        return {c.qualified_name: re.sub(r"\s*\((admin|owner|everyone)[^)]*\)", "", c.description)
                for c in bot.tree.walk_commands() if not isinstance(c, app_commands.Group)}

    def link(guild, path):
        """A command you can click (Discord fills it in), or plain text when its ID isn't known yet."""
        cid = bot.command_ids.get(getattr(guild, "id", 0), {}).get(path.split(" ")[0])
        return "</%s:%s>" % (path, cid) if cid else "`/%s`" % path

    def page_fields(user, guild, page):
        """[(section title, text)] with only what this user can use."""
        have, out = help_commands(), []
        shown = {p for pg in PAGES for _, _, rows in pg[4] for text, _ in rows for p in paths_of(text)}
        sections = list(page[4])
        root = {"7dtd": N, "mc": MC, "lol": LC, "bot": B}[page[0]]
        forgotten = [p for p in have if p not in shown and p.split(" ")[0] == root]
        if forgotten:                  # a new command without its own line here is still listed
            sections.append(("➕ More", ADMIN, [(p, have[p]) for p in forgotten]))
        for title, who, rows in sections:
            lines = []
            for text, what in rows:
                mine = [p for p in paths_of(text) if p in have and allowed(user, p)]
                if not mine:
                    continue
                if ": " in text:
                    group = text.split(":")[0]
                    cmd = "`/%s` %s" % (group, " · ".join("**%s**" % p[len(group) + 1:] for p in mine))
                else:
                    cmd = " ".join(link(guild, p) for p in mine)
                lines.append("%s\u2003%s%s" % (cmd, what, OWNER if WHO.get(mine[0]) == OWNER and who != OWNER else ""))
            if lines:
                out.append((title + who, "\n".join(lines)[:1024]))
        return out

    def my_pages(user, guild):
        if not bot.is_trusted(guild):  # a Discord server without the bot's owner: only the public commands exist there
            return [p for p in PAGES if p[0] == "lol"] if not bot.cfg.allowed_guilds else []
        return [p for p in PAGES if page_fields(user, guild, p)]

    def state_of(key):
        if key == "7dtd":
            return bot.state_look()[0]
        return MC_STATE_LOOK.get(bot.mc.state, MC_STATE_LOOK["unknown"])[0]

    def home_page(user, guild):
        e = discord.Embed(title="\U0001F44B What can this bot do?", color=BLURPLE, description=(
            "**Press a button below** to see the commands.\nYou only see what you can use yourself."))
        for key, emoji, label, _, _ in my_pages(user, guild):
            if key in CONSOLE:
                c = N if key == "7dtd" else MC
                text = "%s\nJoin: %s\nStats: %s" % (state_of(key), link(guild, c + " info"), link(guild, c + " stats"))
            elif key == "lol":
                text = "Random teams, champions, ranks and live games"
            else:
                text = "Settings, permissions and updates"
            e.add_field(name="%s %s" % (emoji, label), value=text, inline=key in CONSOLE)
        return e

    def game_help(user, guild, key):
        page = next((p for p in my_pages(user, guild) if p[0] == key), None)
        if page is None:
            return home_page(user, guild)
        _, emoji, label, colour, _ = page
        clickable = guild is not None and bot.command_ids.get(guild.id)
        e = discord.Embed(title="%s %s" % (emoji, label), color=colour, description="%s%s" % (
            state_of(key) + "\n" if key in CONSOLE else "", "Click a command to use it." if clickable else ""))
        for title, text in page_fields(user, guild, page):
            e.add_field(name=title, value=text, inline=False)
        if key in CONSOLE and bot.is_admin(user):
            attr, examples = CONSOLE[key]
            cid = getattr(bot.gs(guild), attr, 0)
            if cid:
                e.add_field(name="\U0001F4BB Console" + ADMIN, inline=False, value="Type game commands straight into <#%d>, like %s" % (
                    cid, ", ".join("`%s`" % x for x in examples)))
        if key == "bot":
            c = bot.cfg
            auto = ["Says when a server is ready, stops or crashes",
                    "Backs up the 7 Days world every %g hours" % c.backup_hours if c.backup_hours > 0 else "",
                    "Backs up the Minecraft world every %g hours when someone played" % c.mc_backup_hours
                    if bot.mc is not None and c.mc_backup_hours > 0 else "",
                    "Repairs damaged 7 Days world files" if c.auto_repair else "",
                    "Warns when the 7 Days disk is almost full",
                    "Updates itself and posts what's new" if c.update_url and c.auto_update_bot else ""]
            e.add_field(name="✨ Happens by itself", inline=False, value="\n".join("• " + x for x in auto if x))
        if bot.is_admin(user):
            e.set_footer(text="\U0001F512 admins   \U0001F451 owner or Discord administrator   ·   bot v%s" % BOT_VERSION)
        return e

    class HelpMenu(discord.ui.View):
        def __init__(self, inter, current):
            super().__init__(timeout=840)      # Discord lets the bot change this message for 15 minutes
            self.inter = inter
            pages = [("home", "\U0001F3E0", "Start")] + [p[:3] for p in my_pages(inter.user, inter.guild)]
            for key, emoji, label in pages:
                b = discord.ui.Button(label=label, emoji=emoji, disabled=key == current, custom_id="help-" + key,
                                      style=discord.ButtonStyle.primary if key == current else discord.ButtonStyle.secondary)
                b.callback = self.go(key)
                self.add_item(b)

        def go(self, key):
            async def pressed(inter: discord.Interaction):
                self.stop()
                await inter.response.edit_message(embed=show(inter, key), view=HelpMenu(inter, key))
            return pressed

        async def on_timeout(self):
            try:
                await self.inter.edit_original_response(view=None)
            except discord.HTTPException:
                pass

    def show(inter, key):
        return home_page(inter.user, inter.guild) if key == "home" else game_help(inter.user, inter.guild, key)

    @bot.tree.command(name=H, description="What can this bot do? Every command, per game")
    @app_commands.describe(page="Go straight to a page")
    @app_commands.choices(page=[app_commands.Choice(name=p[2], value=p[0]) for p in PAGES])
    async def help_cmd(inter: discord.Interaction, page: Optional[app_commands.Choice[str]] = None):
        mine = [p[0] for p in my_pages(inter.user, inter.guild)]
        if not mine:
            await inter.response.send_message(embed=info_embed(
                "\U0001F916 Help", "This bot's commands work in its own server."), ephemeral=True)
            return
        key = page.value if page and page.value in mine else "home"
        await inter.response.send_message(embed=show(inter, key), view=HelpMenu(inter, key), ephemeral=True)

    bot.help_commands, bot.help_shown = help_commands, set(WHO)
