# --------------------------------------------------------------------------- /bot: the bot itself


def register_bot(bot, k):
    botg, B, require, by = k.botg, k.B, k.require, k.by
    set_channel, missing_perms = k.set_channel, k.missing_perms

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
            "The bot restarts in about a minute and then posts what's new. "
            "If the new version doesn't start, the old one is put back automatically.",
            BLURPLE, footer=by(inter)))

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

    @botg.command(name="changelog", description="Show everyone here what's new in the bot, or choose where updates are posted")
    @app_commands.describe(channel="Post what's new here after every bot update (leave empty = show the newest update here now)")
    async def changelog(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        here = bot.gs(inter.guild)
        if channel is None:
            shown = changelog_embeds()       # visible to everyone in the channel
            shown[0].title = "\U0001F4DC New in v%s" % BOT_VERSION
            await inter.response.send_message(embeds=shown[:1])
            return
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        here.changelog_channel = channel.id
        here.save("CHANGELOG_CHANNEL_ID", channel.id)
        await inter.response.send_message(embed=ok_embed("Changelog channel set", (
            "After every bot update, %s gets what's new. I'm posting this version's list there now.%s") % (
            channel.mention, missing_perms(channel))), ephemeral=True)
        try:
            await send_embeds(channel, changelog_embeds())
        except discord.HTTPException:
            pass

    @botg.command(name="admin-role", description="Role that may use admin commands (leave empty = Manage Server permission)")
    async def setup_role(inter: discord.Interaction, role: Optional[discord.Role] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        here = bot.gs(inter.guild)         # each Discord server has its own admin role
        here.admin_role = role.id if role else 0
        here.save("ADMIN_ROLE_ID", role.id if role else "")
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
        here = bot.gs(inter.guild)
        e = discord.Embed(title="⚙ Bot settings", color=BLURPLE, description=(
            "Channels and admin role below are for **this** Discord server; each server has its own."))
        e.add_field(name="Console channel", value=ch(here.console_channel))
        e.add_field(name="Chat channel", value=ch(here.chat_channel))
        e.add_field(name="Admin role", value="<@&%d>" % here.admin_role if here.admin_role else "Manage Server permission")
        e.add_field(name="Backups channel", value=ch(here.backup_channel))
        e.add_field(name="Info display", value=ch(here.info_channel))
        e.add_field(name="Changelog", value=ch(bot.changelog_channel_id(here)))
        if bot.can_shell(inter.user):
            e.add_field(name="Shell channel", value=ch(here.shell_channel))
            e.add_field(name="Shell users", value=" ".join("<@%d>" % u for u in sorted(c.shell_users)) or "server owner only")
        e.add_field(name="Start from Discord", value="✅ set up" if c.start_cmd else "❌ not set up")
        e.add_field(name="Status facts", value="every %d min" % c.status_minutes if c.status_facts else "off")
        e.add_field(name="World backups", value="every %sh · %d kept" % (c.backup_hours, len(list_backups(c)))
                    if c.backup_hours > 0 else "off")
        e.add_field(name="Auto repair", value="on" if c.auto_repair else "off")
        e.add_field(name="Claude", value="\u2705 set up" if c.anthropic_key else "not set up")
        e.add_field(name="Updates from Discord", value="\u2705 set up" if bot.updates_configured() else "\u274C not set up")
        e.add_field(name="Bot version", value="v%s%s" % (BOT_VERSION, " · auto-updates" if c.update_url and c.auto_update_bot else ""))
        where = "`%s:%s`" % (c.telnet_host, c.telnet_port)
        if GAME:
            where = "`%s` · container %s" % (GAME.host, "\u2705 linked (helper v%s)" % GAME.version if GAME.connected
                                             else "\U0001F4A4 off" if GAME.off else "\u274C " + esc(GAME.error[:120]))
        e.add_field(name="Game server", inline=False, value=(
            "\U0001F7E2 connected" if bot.telnet.connected else "\U0001F534 not connected") + " · " + where)
        if bot.power is not None:
            names = {"game": "7 Days to Die", "mc": "Minecraft"}
            e.add_field(name="Switching containers on/off", inline=False, value="\u274C " + esc(bot.power.error[:200])
                        if bot.power.error else " · ".join("%s (%d): %s" % (
                            names[w], i, {"running": "on", "stopped": "off"}.get(bot.power.states.get(w), "?"))
                            for w, i in bot.power.ids.items()))
        if bot.mc is not None:
            mc = bot.mc
            e.add_field(name="Minecraft server", inline=False, value="%s · `%s` · RCON %s · live log %s%s\n"
                        "Console %s · chat %s · info %s · backups %s" % (
                            MC_STATE_LOOK.get(mc.state, MC_STATE_LOOK["unknown"])[0], c.mc_host,
                            "✅" if mc.rcon.connected else "❌", "✅" if mc.log_ok else "❌",
                            " · SSH: %s" % esc(mc.ssh_error[:120]) if mc.ssh_error else "",
                            ch(here.mc_console_channel), ch(here.mc_chat_channel), ch(here.mc_info_channel),
                            ch(here.mc_backup_channel)))
        await inter.response.send_message(embed=e, ephemeral=True)

    def disks():
        """[(key, name, async (clean) -> report or [bytes, files])]"""
        async def here(clean, game=False):
            return await asyncio.get_running_loop().run_in_executor(
                None, storage_clean if clean else storage_report, bot.cfg, game)

        async def game(clean):
            return await GAME.call("cleanup" if clean else "storage")
        out = []
        if bot.mc is not None:
            out.append(("mc", "⛏ Minecraft", bot.mc.storage))
        if GAME:
            out.append(("7dtd", "\U0001F9DF 7 Days to Die", game))
            out.append(("bot", "\U0001F916 Bot", here))
        else:                    # the bot lives next to the game: one disk
            out.append(("7dtd", "\U0001F9DF 7 Days to Die and the bot", lambda clean: here(clean, True)))
        return out

    async def ask_disks(clean=False):
        """-> [(key, name, answer or the exception)]"""
        ds = disks()
        answers = await asyncio.gather(*(asyncio.wait_for(ask(clean), 320) for _, _, ask in ds), return_exceptions=True)
        return [(key, name, a) for (key, name, _), a in zip(ds, answers)]

    def disk_text(key, r):
        used = max(r["total"] - r["free"], 0)
        full = 100.0 * used / max(r["total"], 1)
        blocks = min(12, max(1, round(full / 100 * 12)))
        rest = used - sum(size for _, size in r["parts"])
        parts = r["parts"] + ([["System", rest]] if rest > 0 else [])
        text = "%s `%s%s` **%d%%** full · **%s** free of %s\n%s" % (
            "\U0001F534" if full >= 90 else "\U0001F7E0" if full >= 75 else "\U0001F7E2", "█" * blocks, "░" * (12 - blocks),
            full, human_size(r["free"]), human_size(r["total"]),
            " · ".join("%s **%s**" % (label, human_size(size)) for label, size in parts))
        if r["junk"]:
            text += "\n\U0001F9F9 Can be cleaned up: **%s**\n-# %s" % (
                human_size(sum(j[1] for j in r["junk"])),
                " · ".join("%s %s" % (label, human_size(size)) for label, size, _ in r["junk"]))
        else:
            text += "\n✨ Nothing to clean up"
        if full >= 75:
            tip = {"mc": "delete old backups with `/%s backup list`" % bot.cfg.mc_command,
                   "7dtd": "delete old backups with `/%s backup list`" % bot.cfg.command_name}.get(key)
            text += "\n⚠ Getting full: %smake the disk bigger in Proxmox (container → Resources → Root Disk → Resize)" % (
                tip + ", or " if tip else "")
        return text

    def disk_error(ex):
        return "\U0001F4A4 Can't look: %s" % (str(ex)[:300] or "no answer in time")

    async def storage_embed(said=""):
        found = await ask_disks()
        e = info_embed("\U0001F4BD Storage", said or None,
                       footer="Cleaning up removes old logs, unfinished files and downloaded packages. Never worlds, backups or settings.")
        for key, name, r in found:
            e.add_field(name=name, value=(disk_error(r) if isinstance(r, BaseException) else disk_text(key, r))[:1024], inline=False)
        junk = sum(j[1] for _, _, r in found if not isinstance(r, BaseException) for j in r["junk"])
        return e, junk

    class StorageMenu(discord.ui.View):
        def __init__(self, inter, junk):
            super().__init__(timeout=840)
            self.last = inter
            self.clean.disabled = not junk
            if junk:
                self.clean.label = "Clean up %s" % human_size(junk)

        async def on_timeout(self):
            try:
                await self.last.edit_original_response(view=None)
            except discord.HTTPException:
                pass

        async def show(self, inter, said=""):
            e, junk = await storage_embed(said)
            self.stop()
            await inter.edit_original_response(embed=e, view=StorageMenu(inter, junk))

        @discord.ui.button(label="Clean up", emoji="\U0001F9F9", style=discord.ButtonStyle.primary)
        async def clean(self, inter, button):
            await inter.response.defer()
            done = await ask_disks(clean=True)
            good = [(name, a) for _, name, a in done if not isinstance(a, BaseException)]
            log.info("Storage cleaned up %s: %s", by(inter), good)
            await self.show(inter, "\U0001F9F9 Cleaned up **%s** (%d files)." % (
                human_size(sum(a[0] for _, a in good)), sum(a[1] for _, a in good)))

        @discord.ui.button(label="Refresh", emoji="\U0001F504")
        async def again(self, inter, button):
            await inter.response.defer()
            await self.show(inter)

    @botg.command(name="storage", description="How full the servers' disks are, what takes the space, and a clean-up button")
    async def storage(inter: discord.Interaction):
        if not await require(inter, bot.is_home_admin, "to be an Administrator of the bot's own server"):
            return
        await inter.response.defer(ephemeral=True)
        e, junk = await storage_embed()
        await inter.followup.send(embed=e, view=StorageMenu(inter, junk), ephemeral=True)

    @botg.command(name="status-line", description="The bot's status line: a new server fact or stat every so often")
    @app_commands.describe(enabled="Show server facts and stats in the bot's status",
                           minutes="Minutes between new facts (5-1440, default 60)")
    async def setup_status(inter: discord.Interaction, enabled: Optional[bool] = None,
                           minutes: Optional[app_commands.Range[int, 5, 1440]] = None):
        if not await require(inter, bot.is_home_admin, "to be the bot's owner"):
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
