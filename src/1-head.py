#!/usr/bin/env python3
"""
7 Days to Die <-> Discord bridge
================================
* Streams the live server console (via the built-in telnet port) into a Discord channel.
* Anything an admin types in that console channel is run as a server console command.
* Two-way chat relay: in-game global chat / join / leave / death messages <-> a Discord channel.
* Optional private "shell" channel: a real shell on the machine/container, for the owner only.
* Game commands under /7dtd: status, players, cmd, server, kick, ban, unban, announce,
  slap, spawn, horde, airdrop, time, update, repair, diagnose, backup, info, setup ...
* General commands: /help (every command, one page per game) and /bot (settings, permissions,
  shell channel, status line, bot updates).
* Watches the game log: says when the server is ready, warns when it gets stuck while starting.
* World backups (also posted in Discord when they fit) and an all-in-one repair for damaged world files.
* Live info display (address, password, players, stats) and optional Claude diagnosis.
* Minecraft (/mc): a Minecraft Java server in another container, reached over RCON, the server list ping and a
  locked-down SSH key: console, chat, joins and deaths, start/stop, whitelist, backups, updates, stats.
* Can live in its own container: a small helper next to the game (this same file, `--agent`) does the work on the
  game's files, and Proxmox can switch the game containers on and off from Discord.
* Everything the bot posts is a (colour-coded) embed.
* Can share its bot token with another bot program: commands are added without
  touching that bot's own commands, and are re-added if the other bot removes them.

Configuration is read from a KEY=VALUE file (default: config.env next to this script).
Settings changed from Discord are written back to that file.
"""
import asyncio
import collections
import getpass
import logging
import math
import os
import pwd
import random
import re
import shutil
import signal
import sys
import time
import types
from typing import Optional

import discord
from discord import app_commands

log = logging.getLogger("7dtd-discord")

BOT_VERSION = "2.11.0"
CHANGELOG = "__CHANGELOG__"      # filled in by build.sh with the newest entries of CHANGELOG.md

# --------------------------------------------------------------------------- config


class Config:
    def __init__(self, path):
        self.path = path
        raw = {}
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.rstrip("\r\n")
                    if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    raw[key.strip()] = value
        except FileNotFoundError:
            log.warning("Config file %s not found, using environment only", path)

        def get(key, default=""):
            return os.environ.get(key, raw.get(key, default)).strip()

        def get_int(key, default=0):
            value = get(key, str(default))
            try:
                return int(value) if value else default
            except ValueError:
                raise SystemExit("Config error: %s must be a number, got %r" % (key, value))

        self.token = get("DISCORD_TOKEN")
        self.console_channel = get_int("CONSOLE_CHANNEL_ID")
        self.chat_channel = get_int("CHAT_CHANNEL_ID")
        self.shell_channel = get_int("SHELL_CHANNEL_ID")
        self.changelog_channel = get_int("CHANGELOG_CHANNEL_ID")   # what's new after a bot update; 0 = see changelog_channel_id()
        self.admin_role = get_int("ADMIN_ROLE_ID")
        # The Discord server this bot belongs to. Other servers only get the public commands (/lol, /help)
        self.home_guild = get_int("HOME_GUILD_ID")
        # Other Discord servers where ALL commands work (their admins get admin commands, never owner ones)
        self.trusted_guilds = {int(x) for x in re.findall(r"\d+", get("TRUSTED_GUILD_IDS"))}
        # The ONLY Discord servers the bot works in (all commands in each, every server set up on its own).
        # Empty = the server with the bot's channels, plus servers the bot's owner is a member of.
        self.allowed_guilds = {int(x) for x in re.findall(r"\d+", get("ALLOWED_GUILD_IDS"))}
        # Discord user IDs that always have owner rights in every allowed server (besides the app's owner)
        self.extra_owners = {int(x) for x in re.findall(r"\d+", get("OWNER_IDS"))}
        self.shell_users = {int(x) for x in re.findall(r"\d+", get("SHELL_USER_IDS"))}
        self.telnet_host = get("TELNET_HOST", "127.0.0.1")
        self.telnet_port = get_int("TELNET_PORT", 8081)
        self.telnet_password = get("TELNET_PASSWORD")
        # the game in ANOTHER container (set by the installer when the bot has its own container; see 3x-remote.py)
        here = os.path.dirname(os.path.abspath(path))
        self.game_host = get("GAME_HOST")
        self.game_ssh_user = get("GAME_SSH_USER", "root")
        self.game_ssh_key = get("GAME_SSH_KEY") or os.path.join(here, "game_key")
        self.game_telnet_port = self.telnet_port
        self.game_tunnel_port = get_int("GAME_TUNNEL_PORT", 18081)
        # switching the game containers on and off through Proxmox
        self.pve_host = get("PVE_HOST")
        self.pve_port = get_int("PVE_PORT", 8006)
        self.pve_node = get("PVE_NODE")
        self.pve_token = get("PVE_TOKEN")                # user@pve!name=secret
        self.pve_ca = get("PVE_CA") or os.path.join(here, "proxmox-ca.pem")
        self.game_ct = get_int("GAME_CT")
        self.mc_ct = get_int("MC_CT")
        self.start_cmd = get("START_CMD")
        self.stop_cmd = get("STOP_CMD")
        self.restart_cmd = get("RESTART_CMD")
        self.console_exclude = get("CONSOLE_EXCLUDE")
        # colour-coded console (Discord "ansi" code blocks)
        self.console_colors = get("CONSOLE_COLORS", "true").lower() not in ("0", "false", "no")
        self.chat_format = get("CHAT_FORMAT", "[5865F2][Discord][-] {name}: {message}")
        self.relay_all_chat = get("RELAY_ALL_CHAT", "false").lower() in ("1", "true", "yes")
        # SHARED_BOT=true (read by the installer only): the token is also used by another bot program.
        # Commands are always added without touching the other program's commands.
        self.command_name = get("COMMAND_NAME", "7dtd").lower()      # game commands: /7dtd ...
        self.bot_command = get("BOT_COMMAND", "bot").lower()          # general: /bot settings, /bot update ...
        self.help_command = get("HELP_COMMAND", "help").lower()       # /help
        # game updates (/7dtd update)
        self.server_dir = get("SERVER_DIR")              # folder with 7DaysToDieServer.x86_64
        self.game_user = get("GAME_USER", "root")        # Linux user that owns the game files
        self.steamcmd = get("STEAMCMD")                  # path to steamcmd(.sh)
        self.steam_branch = get("STEAM_BRANCH")          # empty = keep the branch that is installed
        self.update_cmd = get("UPDATE_CMD")              # e.g. LinuxGSM "sdtdserver update" (used instead of steamcmd)
        self.server_config_file = get("SERVER_CONFIG_FILE")  # protected during updates
        # bot self-updates (/bot update): where new versions are downloaded from
        self.update_url = get("UPDATE_URL").rstrip("/")
        self.auto_update_bot = get("AUTO_UPDATE_BOT", "true").lower() in ("1", "true", "yes")
        try:
            self.bot_update_check_hours = float(get("BOT_UPDATE_CHECK_HOURS", "6") or 0)
        except ValueError:
            self.bot_update_check_hours = 6.0
        try:
            self.update_check_hours = float(get("UPDATE_CHECK_HOURS", "6") or 0)
        except ValueError:
            self.update_check_hours = 6.0

        def get_bool(key, default):
            return get(key, "true" if default else "false").lower() in ("1", "true", "yes", "on")

        def get_float(key, default):
            try:
                return float(get(key, str(default)) or 0)
            except ValueError:
                return float(default)
        # world: startup watch, backups, repair
        self.log_file = get("LOG_FILE")                      # empty = found automatically
        self.save_dir = get("SAVE_DIR")                      # empty = found from serverconfig.xml
        self.backup_dir = get("BACKUP_DIR")                  # empty = <bot folder>/world-backups
        self.backup_hours = get_float("BACKUP_HOURS", 6)
        self.backup_keep = get_int("BACKUP_KEEP", 8)
        self.backup_only_when_played = get_bool("BACKUP_ONLY_WHEN_PLAYED", False)  # true = skip when nobody played
        self.backup_channel = get_int("BACKUP_CHANNEL_ID")
        self.backup_upload = get_bool("BACKUP_UPLOAD", True)
        self.backup_upload_max_parts = get_int("BACKUP_UPLOAD_MAX_PARTS", 8)
        self.auto_repair = get_bool("AUTO_REPAIR", True)
        self.startup_warn_minutes = get_float("STARTUP_WARN_MINUTES", 20)
        self.disk_warn_percent = get_float("DISK_WARN_PERCENT", 90)
        # info display
        self.info_channel = get_int("INFO_CHANNEL_ID")
        self.info_message = get_int("INFO_MESSAGE_ID")
        self.server_address = get("SERVER_ADDRESS")
        self.show_password = get_bool("SHOW_PASSWORD", True)
        # Claude (/7dtd diagnose), optional
        self.anthropic_key = get("ANTHROPIC_API_KEY")
        self.claude_model = get("CLAUDE_MODEL", "claude-opus-5-5")
        self.ai_auto_diagnose = get_bool("AI_AUTO_DIAGNOSE", True)
        # the bot's status line in the member list: a new server fact or stat every STATUS_MINUTES
        self.status_facts = get_bool("STATUS_FACTS", True)
        self.status_minutes = max(5.0, get_float("STATUS_MINUTES", 60))
        # League of Legends (/lol). Champion/item/team commands work without a key; profiles, ranks and live
        # games need a Riot API key from developer.riotgames.com
        self.lol_enabled = get_bool("LOL_ENABLED", True)
        self.lol_command = get("LOL_COMMAND", "lol").lower()
        self.riot_key = get("RIOT_API_KEY")
        self.lol_region = get("LOL_REGION", "euw1").lower()
        self.lol_language = get("LOL_LANGUAGE", "en_US")
        # Minecraft (/mc): a Minecraft Java server on another container/machine. Empty MC_HOST = no /mc commands
        self.mc_host = get("MC_HOST")
        self.mc_enabled = bool(self.mc_host) and get_bool("MC_ENABLED", True)
        self.mc_command = get("MC_COMMAND", "mc").lower()
        self.mc_port = get_int("MC_PORT", 25565)
        self.mc_rcon_port = get_int("MC_RCON_PORT", 25575)
        self.mc_rcon_password = get("MC_RCON_PASSWORD")
        self.mc_ssh = get("MC_SSH") or ("root@" + self.mc_host if self.mc_host else "")
        self.mc_ssh_key = get("MC_SSH_KEY") or os.path.join(os.path.dirname(os.path.abspath(path)), "minecraft_key")
        self.mc_address = get("MC_ADDRESS")
        self.mc_name = get("MC_NAME")
        self.mc_chat_color = get("MC_CHAT_COLOR", "#5865F2")
        self.mc_backup_hours = get_float("MC_BACKUP_HOURS", 6)
        self.mc_backup_only_when_played = get_bool("MC_BACKUP_ONLY_WHEN_PLAYED", True)
        self.mc_startup_warn_minutes = get_float("MC_STARTUP_WARN_MINUTES", 10)
        self.mc_console_channel = get_int("MC_CONSOLE_CHANNEL_ID")
        self.mc_chat_channel = get_int("MC_CHAT_CHANNEL_ID")
        self.mc_info_channel = get_int("MC_INFO_CHANNEL_ID")
        self.mc_info_message = get_int("MC_INFO_MESSAGE_ID")
        self.mc_backup_channel = get_int("MC_BACKUP_CHANNEL_ID")

    def save(self, key, value):
        """Write KEY=value into the config file (replacing an existing line)."""
        try:
            with open(self.path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            lines = []
        out, done = [], False
        for line in lines:
            if not line.lstrip().startswith("#") and "=" in line and line.split("=", 1)[0].strip() == key:
                if not done:
                    out.append("%s=%s" % (key, value))
                    done = True
                continue
            out.append(line)
        if not done:
            out.append("%s=%s" % (key, value))
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.replace(tmp, self.path)


