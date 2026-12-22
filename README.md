# 7 Days to Die ⇄ Discord bridge

Manage your 7 Days to Die dedicated server from Discord:

- **Console channel**: the live server console is streamed in. Admins can type any console command there (`saveworld`, `kick Bob`, `settime 1 22 0`, …). ✅ means it was sent.
- **Chat channel**: in-game global chat, joins, leaves and deaths show up in Discord. Whatever you type there shows up in game.
- **Slash commands**: `/7dtd status`, `/7dtd players`, `/7dtd cmd <command>` (shows the output), `/7dtd server start|stop|restart`.
- **Watches the server start**: says when players can join, and warns when it gets stuck while loading.
- **Repairs the world**: `/7dtd repair` (or `7dtd repair` in the shell) fixes damaged world files from backups and restarts the server; it can do this by itself.
- **World backups**: every 6 hours, before updates and repairs; posted in a Discord channel when they fit.
- **Info display**: address, password, players, blood moon, stats and facts in one live message.
- **Claude** (optional): `/7dtd diagnose` explains what's wrong.
- **Minecraft** (`/mc`): a Minecraft Java server in its own container: console, two-way chat, joins and deaths, start/stop, whitelist, backups, updates and stats (SETUP-GUIDE.md, Part M).
- **Its own container** (optional): the bot stays online while a game's container is off, and can switch the containers on and off (`bash install.sh --move`; SETUP-GUIDE.md, Part N).
- **League of Legends** (`/lol`): champion and item info, random teams for custom games with a Reroll button, and with a Riot API key: profiles, live games, free rotation and a server leaderboard.
- **Built for big servers**: cooldowns, caching, a chat spam limit and friendly error messages.
- **Help menu**: `/help` has one page per game with buttons, shows only what you can use, and its commands are clickable.
- **Commands**: game server commands under `/7dtd`, general ones under `/bot` (`/bot settings`, `/bot update`, …).
- **Status facts**: the bot's status shows a new server fact or stat every hour.
- **Updates itself**: new versions are downloaded from `UPDATE_URL` and installed automatically, with automatic rollback if the new version doesn't start (`/bot update` to do it by hand).
- **Works with your existing bot**: it can share that bot's token without touching its commands.

It uses the server's built-in telnet console, so the game needs no mods.

**Step-by-step guide (Proxmox): see [SETUP-GUIDE.md](SETUP-GUIDE.md).**

## Install (one command)

Run it on the Proxmox host (it installs into your game server's container, or creates a small new one), or on any Linux machine/VM that runs the server:

```bash
sudo bash install.sh
```

The installer:
1. installs Python if it's missing
2. finds your `serverconfig.xml` (or LinuxGSM `sdtdserver.xml`), reads the telnet port and password, and offers to turn telnet on
3. asks for your bot token, a console channel ID, a chat channel ID and an optional admin role ID
4. detects LinuxGSM or a systemd service, so `/server start|stop|restart` work
5. installs everything to `/opt/7dtd-discord` and runs it as a service that starts on boot

Running it again updates the bot. `sudo bash /opt/7dtd-discord/install.sh --uninstall` (inside the container/VM) removes it.

### Before running: create the Discord bot (2 minutes)
1. https://discord.com/developers/applications → **New Application** → **Bot** → **Reset Token** → copy it.
2. On the same page, turn on **MESSAGE CONTENT INTENT**.
3. In Discord: Settings → Advanced → **Developer Mode** on. Right-click your channels/role → **Copy ID**.
4. When the installer finishes, it prints an invite link for adding the bot to your server.

Make the console channel private (admins only). Only members with the admin role (or Manage Server / Administrator permission if no role is set) can run commands.

## Files
- `install.sh`: the single file to copy to your server. It has the bot built in.
- `src/`: the bot source in parts; `build.sh` joins them into `bot.py` and builds `install.sh` from `install.template.sh`.
- `version.txt`, `CHANGELOG.md`: what the bot checks for self-updates. To release: raise `BOT_VERSION` in `src/1-head.py`, add a changelog entry, run `build.sh`, push.
- `update-url.txt`: the raw address of this repository (used by `build.sh`).

### Minecraft connection
The bot doesn't install Minecraft. It talks to a Minecraft server on another container or machine through:
- **RCON** (`MC_HOST`, `MC_RCON_PORT`, `MC_RCON_PASSWORD`): commands, the player list, chat from Discord;
- the **server list ping** (`MC_PORT`): online, version, players;
- **SSH** (`MC_SSH`, default `root@MC_HOST`, key `MC_SSH_KEY`, default `/opt/7dtd-discord/minecraft_key`; host key in `minecraft_known_hosts`): the server side must limit this key to a forced command that answers
  `status` (KEY=VALUE lines: `state`, `since`, `restarts`, `version`), `start`, `stop`, `restart`, `log <lines>` (follows `logs/latest.log`), `backup <tag>` (prints `name=` and `size=`), `backups` (`name<TAB>bytes<TAB>epoch<TAB>kept`), `keep <name>`, `fetch <name>` (the file itself), `players` (one line of JSON per player with the game's statistics), `restore <name>` (prints `safety=`), `update` (prints `version=`, `changed=yes|no`), `properties` (server.properties without the RCON password) and `diag`.

### The bot in its own container
`install.sh --move` on a Proxmox host sets this up. `bot.py --agent game.env` is the helper next to the game: started over SSH by a forced command, it exchanges one JSON message per line with the bot (`src/3x-remote.py`). `GAME_HOST` in the bot's `config.env` turns it on; `PVE_HOST`, `PVE_NODE`, `PVE_TOKEN`, `GAME_CT` and `MC_CT` are for switching containers on and off through Proxmox's API.

Settings live in `/opt/7dtd-discord/config.env`. Logs: `journalctl -u 7dtd-discord -f`.
