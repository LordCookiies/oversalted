# Setup guide: 7 Days to Die ⇄ Discord bot (v2.9)

**What's new in 2.8**
- 🏠 **The bot in its own container**: it stays online while a game's container is switched off, and can switch those containers on and off. See **Part N**.
- ⛏ **Minecraft** under `/mc`: the same bot now runs your Minecraft server's console, chat, whitelist, backups and stats. The Minecraft server gets its own container. See **Part M**.

**What's new in 2.5**
- ⚔ **League of Legends commands** under `/lol`: champions, items, random teams for custom games, and (with a free Riot key) profiles, live games and a leaderboard. See **Part J**.
- 🛡 **Ready for 100+ members**: cooldowns, a chat spam limit, clean error messages, and `/bot` hidden from people without *Manage Server*. See **Part K**.
- Install: just wait (the bot updates itself) or type `/bot update`.

**What's new in 2.1**
- 🟢 The bot tells you when the server is **ready to join**, and warns you when it gets **stuck while starting** (the problem we fixed by hand).
- 🛠 **One-command repair**: `/7dtd repair` in Discord, or `7dtd repair` in the container. It fixes damaged world files from backups, so you don't have to reset parts of the map. It can even do this on its own.
- 💾 **Automatic world backups**, optionally posted in a Discord channel.
- 📋 **Info display**: one live message with the address, password, players, blood moon, stats and fun facts.
- 🤖 **Claude built in** (optional): `/7dtd diagnose` explains what's wrong in plain language.
- 🛡 **Prevention**: the game now saves the world before it stops (also when the container shuts down), and restarts by itself after a crash.

You already have the bot running in container **114**, so start with **Part A**. Setting up on a new server from scratch? Go to **Part I** at the end.

---

## Part A: Install this version (5 minutes)

### A1. Download and run it
In the Proxmox web page, click **pve** on the left, then **>_ Shell**. Run:

```bash
curl -fsSLo install.sh https://raw.githubusercontent.com/LordCookiies/oversalted/main/install.sh && bash install.sh
```

It says *"The bridge is already installed in container 114 (7Days)"* and asks **"Update it there and keep your settings?"**. Press **Enter**. That's all: no other questions.

At the end you see **Done!** Behind the scenes it has:
- installed the new bot (your token, channels and other settings stay as they are)
- made your game service **save the world before it stops** (this probably prevents the damaged files you had: before, a stop could end in a hard kill while the game was saving)
- added the **`7dtd`** command to the container
- installed what Claude needs

In Discord's console channel you'll now see messages like **🟡 Server is starting…** and **🟢 Server is ready**.

---

## Part B: Set up the new features in Discord (3 minutes)

### B1. The info display
1. Make a channel, for example **`#server-info`**. Players can read it, but only you should be able to write in it.
2. Type:
   ```
   /7dtd setup info channel:#server-info address:play.oversalted.nl
   ```
3. A message appears that updates every minute: status, **address + port**, **password** (read from your `serverconfig.xml`, so it's always the current one), players, game day, next blood moon, uptime, last backup, top zombie slayers and a rotating "Did you know?" fact.

> 🔑 Everyone who can see that channel can read the password. Don't want that? Use `/7dtd setup info show_password:False`.

Anyone can type `/7dtd info` to see the same card privately.

### B2. The backups channel
1. Make a **private** channel, for example **`#world-backups`** (admins only, and let the bot in).
2. Type:
   ```
   /7dtd setup backups channel:#world-backups
   ```
3. Make your first backup right away:
   ```
   /7dtd backup now
   ```

### B3. The status line
The bot's status in the member list shows a new fact or stat about the server every hour (players online, blood moon, top zombie slayer, total kills…). When the server is offline or starting, it shows that instead. This is on by default. Change how often with `/bot status-line minutes:30`, or turn it off with `/bot status-line enabled:False`.

### B4. Quick test
- `/7dtd info`: shows the card.
- `/7dtd backup list`: shows your backup.
- `/7dtd diagnose`: runs a health check (with Claude's explanation once Part C is done).

---

## Part C: Turn on Claude (optional, 3 minutes)

Claude reads the server's status and newest errors, then explains what's wrong and what to do. It also runs **by itself** when the server gets stuck and the bot can't fix it automatically.

1. Go to **console.anthropic.com**, sign in, open **API Keys**, click **Create Key** and copy it. You pay per use; one diagnosis usually costs a few cents.
2. In the Proxmox Shell, open the bot's settings:
   ```bash
   pct exec 114 -- nano /opt/7dtd-discord/config.env
   ```
3. Find the line `ANTHROPIC_API_KEY=` and paste your key right after the `=`. Save with **Ctrl+O**, **Enter**, **Ctrl+X**.
4. Restart the bot:
   ```bash
   pct exec 114 -- systemctl restart 7dtd-discord
   ```
5. In Discord: `/7dtd diagnose`, or ask something specific: `/7dtd diagnose question:why can't people join?`

> 🔒 Never paste the key in Discord. Claude gets the status report and recent log errors with **IP addresses, player IDs and passwords removed**. It gives advice only: it never changes anything on your server by itself.

---

## Part D: Automatic bot updates ✅ set up

New versions are published to **github.com/LordCookiies/oversalted**. The bot checks there regularly, installs a new version by itself and restarts (about a minute). If the new version doesn't start, the old one comes back automatically. You'll see a message about it in the console channel.

- Check right now: `/bot update`
- Only want to be told, not auto-install? Set `AUTO_UPDATE_BOT=false` (Part H).
- Without GitHub: `/bot update` with a new `install.sh` attached in the **file** option also works.

---

## Part E: If the server gets stuck again

**What you'll see:** a red **🔴 Server stuck while starting** message in the console channel, naming the damaged file(s). Players get kicked with *"Server is still initializing"*.

**What happens next:**
1. **The bot tries to fix it by itself.** If your backups have a good copy of every damaged file, it stops the server, makes a safety backup, puts the good copies back and starts the server again. You get **✅ World repaired** and players can join. Nothing is lost except changes made in those map areas since that backup.
2. **If a damaged file has no good backup copy**, the bot asks for your OK first (**✋ I need your OK**). Then type:
   ```
   /7dtd repair allow_reset:True
   ```
   Those map areas are rebuilt fresh (anything built there is gone), just like we did by hand. The rest of the world stays as it is.
3. **Still stuck?** `/7dtd diagnose` tells you what's going on.

**From the shell** (in Proxmox: `pct enter 114`), the same all-in-one fix:

| Command | What it does |
|---|---|
| `7dtd repair` | The whole fix: stop the server, safety backup, find all damaged files, restore or reset them, start, check that it loads (and repeat if more damage shows up) |
| `7dtd repair --reset-ok` | Same, and also resets areas without a good backup |
| `7dtd scan` | Only check the world files; changes nothing |
| `7dtd backup` | Make a world backup now |
| `7dtd backups` · `7dtd restore` | List backups · put one back (see Part F) |
| `7dtd diagnose` | Health check, plus Claude's explanation if it's set up |

The damaged files are never deleted. They're moved to `/opt/7dtd-discord/world-backups/damaged-files/`.

---

## Part F: World backups

- **When:** automatically every 6 hours, and before every game update, repair and restore. Make one yourself any time with `/7dtd backup now`.
- **Where:** `/opt/7dtd-discord/world-backups/` in container 114. It keeps the newest 8, plus one per day for the last week.
- **Discord:** each backup is posted in your backups channel. The file is uploaded when it fits: Discord allows **10 MB per file** (50 MB or 100 MB with server boosts). The bot splits it into up to 8 parts. A big world is usually larger than that; then only the report is posted and the file stays on the server.
- **Each backup shows** when it was made and whether it's ✅ clean or ⚠ damaged. 📌 = kept forever.
- **Keep a good one forever:** when you know the world is fine, run `/7dtd backup keep` and pick that backup. It's never deleted automatically, so you always have a clean world to go back to.

### Fix a broken world with a backup
`/7dtd backup restore` (server owner only), then pick a backup from the list (✅ clean ones are best). Choose **what**:

| what | What happens |
|---|---|
| **only the damaged map parts** *(default)* | Only the broken parts of the map are put back from that backup. Everything else keeps all progress since then. If nothing is damaged, nothing is changed. |
| **the whole world** | The entire world goes back to how it was at that backup. Everything since then is gone. Only allowed with a ✅ clean backup. |

If the backup you picked has no good copy of a damaged part, the bot asks first. Pick an older backup, or add `allow_reset:True` to rebuild that part fresh.

Every time, the bot first stops the server properly, makes a safety backup of the world as it is, then restores and starts the server again. It tells you when players can join. Nothing is ever really lost: the replaced world is in that safety backup.

From the container's shell (`pct enter 114`): `7dtd backups` lists them, `7dtd restore newest` fixes the damaged parts from the newest clean backup, and `7dtd restore <name> --whole-world` puts a whole world back.

> 💡 **Best extra safety net: a Proxmox backup of the whole container.** In Proxmox: **Datacenter → Backup → Add**. Select **114**, set Schedule to **daily**, Mode **Snapshot**, and keep for example the last 7. If the container itself ever breaks, you get everything back, including the bot.

---

## Part G: All commands

Type **`/help`** in Discord any time and press a button: one page per game. You only see what you can use, and you can click a command to use it. 🔒 = admins, 👑 = server owner / Discord admins.

| Command | What it does |
|---|---|
| `/7dtd status` · `/7dtd players` | Online or not, game day and time, next blood moon, players |
| `/7dtd info` | Address, password, players and stats (only you see it) |
| `/7dtd stats [player]` | A player's stats: kills, deaths, play time, distance, badges, fun facts |
| `/7dtd top [what]` | Leaderboards: kills, play time, deaths, distance, PvP and more |
| `/7dtd server start / stop / restart` 🔒 | Control the game server (stop warns players and saves first) |
| `/7dtd update` 🔒 | Update the game to the newest version (backs up the world and your `serverconfig.xml` first) |
| `/7dtd repair` 🔒 | Server stuck while starting? Fixes damaged world files |
| `/7dtd diagnose` 🔒 | Health check, with Claude's explanation |
| `/7dtd backup now / list` 🔒 | World backups |
| `/7dtd backup keep` 🔒 | Keep a known-good backup forever |
| `/7dtd backup restore` 👑 | Fix a broken world with a backup: only the damaged parts, or the whole world |
| `/7dtd kick` / `ban` / `unban` 🔒 | Player names are suggested as you type |
| `/7dtd announce` 🔒 | Big red message in game |
| `/7dtd cmd <command>` 🔒 | Run any console command and see the result |
| `/7dtd slap <player>` | Slap someone with something random (anyone can use it) |
| `/7dtd spawn` · `horde` · `airdrop` · `time` 🔒 | Fun: send chickens, hordes, supply drops, skip to morning or night |
| `/bot update` 👑 | Update the bot (from GitHub, or attach a new `install.sh`) |
| `/7dtd setup console / chat / backups / info` 👑 | Pick the game channels (leave empty to turn off) |
| `/bot shell / shell-user / admin-role` 👑 | Shell channel and permissions |
| `/bot status-line` 👑 | Server facts in the bot's status |
| `/bot settings` | Overview of all settings |
| `/lol champion` · `item` · `patch` · `random` | League of Legends info (anyone) |
| `/lol teams` | Random teams for a custom game from your voice channel (anyone) |
| `/lol link` · `profile` · `live` · `rotation` · `leaderboard` | Riot account commands (anyone; needs `RIOT_API_KEY`, Part J) |
| `/lol unlink-user` 🔒 | Remove someone's linked Riot ID |
| `/mc …` | Minecraft: see Part M |

In the **console channel**, admins can type any server command (`saveworld`, `say hi`…). In the **chat channel** you talk with players in game. In the private **shell channel** you get a shell on the container.

---

## Part H: Settings

Most settings change from Discord with `/7dtd setup …` and `/bot …`. The rest are in `/opt/7dtd-discord/config.env`. Edit it with `pct exec 114 -- nano /opt/7dtd-discord/config.env`, then restart with `pct exec 114 -- systemctl restart 7dtd-discord`.

| Setting | Default | Meaning |
|---|---|---|
| `BACKUP_HOURS` | `6` | Hours between world backups (`0` = off) |
| `BACKUP_ONLY_WHEN_PLAYED` | `false` | `true` = skip the 6-hour backup when nobody played |
| `BACKUP_KEEP` | `8` | How many recent backups to keep (plus one per day for a week) |
| `BACKUP_UPLOAD` | `true` | Upload backup files to the backups channel when they fit |
| `AUTO_REPAIR` | `true` | Fix a stuck server by itself (only from backups, never resets areas) |
| `ANTHROPIC_API_KEY` | *(empty)* | Turns on Claude for `/7dtd diagnose` |
| `AI_AUTO_DIAGNOSE` | `true` | Ask Claude by itself when the server gets stuck |
| `AUTO_UPDATE_BOT` | `true` | Install bot updates by itself (`false` = only announce them) |
| `DISK_WARN_PERCENT` | `90` | Warn in Discord when the disk is this full |
| `STARTUP_WARN_MINUTES` | `20` | Warn when the server is still loading after this long |
| `STATUS_FACTS` | `true` | A new server fact or stat in the bot's status line |
| `STATUS_MINUTES` | `60` | Minutes between new status facts |
| `HOME_GUILD_ID` | *(automatic)* | Your Discord server. Other servers only get `/lol` and `/help` |
| `ALLOWED_GUILD_IDS` | *(empty)* | The only Discord servers the bot works in (IDs, comma separated). Each gets all commands, set up on its own |
| `OWNER_IDS` | *(empty)* | Discord user IDs that always have owner rights |
| `TRUSTED_GUILD_IDS` | *(automatic)* | Other servers where all commands work (servers you're a member of) |
| `RIOT_API_KEY` | *(empty)* | Riot key for `/lol profile`, `live`, `rotation`, `leaderboard` (Part J) |
| `LOL_REGION` | `euw1` | Default League server (`na1`, `eun1`, `kr`…) |
| `LOL_ENABLED` | `true` | `false` = no `/lol` commands |
| `SAVE_DIR` · `LOG_FILE` | *(automatic)* | Only if the bot can't find the world folder or game log by itself |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `/7dtd` or the new commands don't show up | Wait a minute, then press **Ctrl+R** in Discord. |
| No "Server is ready" messages | The bot reads the game's log file. Check that the game runs in container 114. If the log is somewhere unusual, set `LOG_FILE=` (Part H). |
| `/7dtd repair` says it can't find the save folder | Set `SAVE_DIR=` to the folder that contains `Region`, e.g. `/home/steam/.local/share/7DaysToDie/Saves/Navezgane/MyGame` |
| "Disk almost full" warning | Proxmox → container 114 → Resources → Root Disk → Volume Action → Resize (+10 GB). |
| Claude says "API key rejected" | Check `ANTHROPIC_API_KEY` (Part C) and that your Anthropic account has credit. |
| `/7dtd update` says "Not set up" | Run the installer again; it finds or installs SteamCMD. |
| Bot reacts ⛔ in the console channel | You're not an admin: give yourself the admin role. |
| Your other bot stopped working | You probably pressed "Reset Token". Put the new token in your other bot's settings too. |
| `/lol profile` says "Riot key expired" | Development keys stop working after 24 hours: make a new one (Part J), or apply for a personal key. |
| Anything else | Look at the bot's log (below), or run `/7dtd diagnose`. |

**Bot log:**
```bash
pct exec 114 -- journalctl -u 7dtd-discord -n 50
```

**Uninstall** (your game server and world backups are kept):
```bash
pct exec 114 -- bash /opt/7dtd-discord/install.sh --uninstall
```

---

## Part I: Installing on a new server from scratch

1. **Discord:**
   - Use your existing bot's token. Don't press "Reset Token": that breaks your other bot until you update it there too.
   - In the Discord Developer Portal → your app → **Bot**, turn on **MESSAGE CONTENT INTENT**.
   - In Discord: **User Settings → Advanced → Developer Mode** on.
   - Make a private `#server-console` and a `#game-chat` channel, and copy their IDs (right-click → Copy Channel ID).
2. **Run** the command from step A1 in the **pve → Shell**.
3. **Answer the questions:**
   - It finds your game server's container. Press Enter to install there.
   - Paste the bot token. Nothing shows while you paste; that's normal.
   - Answer **y** to *"token of a bot you ALREADY run"*.
   - Paste the two channel IDs.
   - For everything else, press Enter.
4. Then do **Part B** (and C, if you want Claude).

---

## Part J: League of Legends commands

Without any setup, everyone can use:
- `/lol champion name:` abilities with cooldowns, tips, how to play against it, links to builds on u.gg, op.gg and mobalytics.
- `/lol item`, `/lol patch`, `/lol random` (optionally a class like *Tank*, and a lane).
- `/lol teams`: join a voice channel and run it. It splits everyone into two teams, gives lanes (and champions with `champions: True`). Not in voice? Type the names: `players: Ann, Bob, Cas, Dan`. The person who made the teams presses **Reroll** for new ones.

For players' ranks and games you need a **Riot API key** (free):
1. Go to **developer.riotgames.com** and sign in with your League account.
2. On the dashboard, copy the **Development API Key**.
3. Put it in the bot's settings:
   ```bash
   pct exec 114 -- nano /opt/7dtd-discord/config.env
   ```
   Set `RIOT_API_KEY=` to the key, and `LOL_REGION=` to your server (`euw1` for EU West). Save, then:
   ```bash
   pct exec 114 -- systemctl restart 7dtd-discord
   ```
4. Everyone links their account once: `/lol link riot_id:Name#TAG` (fill in the **riot_id** option; `/lol link unlink:True` removes it). Then `/lol profile`, `/lol live` and `/lol leaderboard` work.

> ⚠ A **development key stops working after 24 hours**. For a key that keeps working, click **Register Product → Personal API Key** on the same site and describe the bot ("Discord bot for my friends' server: profiles, live games, leaderboard"). Approval usually takes a few days. The bot tells you in Discord when the key has expired.
> 🔒 Never paste the key in Discord.

---

## Part K: Running it for a big server (100+ people)

The bot already protects itself: cooldowns on heavy commands, a chat limit of 5 messages per 15 seconds per person into the game, and a clear message when a command fails. A few Discord settings help too:

1. **Hide admin commands.** Server Settings → **Integrations** → your bot → you can choose per command who sees it. `/bot` is already hidden for people without *Manage Server*. Do the same for `/7dtd` if you like, but keep `/7dtd status`, `players`, `info` and `slap` open for everyone (those are fine for all).
2. **Admin role.** Give only trusted people the bot's admin role (`/bot admin-role`). They can kick, ban, restart and use the console.
3. **Channels.** Keep the **console** and **shell** channels private (only admins / you). The **chat** channel can be public.
4. **Slow mode** on the chat channel (Edit Channel → Slowmode, 5 seconds) keeps the game chat readable when it's busy.
5. A channel like `#bot-commands` for `/lol` and `/7dtd status` keeps the rest of the server tidy.

---

## Part L: Add the bot to another Discord server (e.g. a friend's)

1. **discord.com/developers/applications** → your bot → **OAuth2** → **OAuth2 URL Generator**.
2. Tick **bot** and **applications.commands**.
3. Under **Bot Permissions** tick: *View Channels*, *Send Messages*, *Embed Links*, *Attach Files*, *Read Message History*, *Add Reactions*, *Use Slash Commands*. **Not** Administrator.
4. Copy the **Generated URL** at the bottom and send it to your friend. They open it and pick their server.

In that server the bot only has `/lol` and `/help`. The game server, backups, console and shell stay in your own server; the owner and admins of the other server can't use them. Your home server is found by itself (the one with the bot's channels) and saved as `HOME_GUILD_ID`.

**Using the bot fully in that server too:** if you (the bot's owner) are a member of that server, all commands work there automatically, separate from your own server. Set up its own channels there with `/7dtd setup console`, `chat`, `info`, `backups` and its own admin role with `/bot admin-role` (the owner or an Administrator of that server can do this too). The shell, restoring backups, `/bot update`, the status line and the server address stay yours. Servers you're not in only get `/lol` and `/help`.

> Tip: in the developer portal (your bot → **Bot**), turn **Public Bot** off, so only you can add the bot to servers.

---

## Part M: Minecraft server

The Minecraft server runs in its **own container**, next to the 7 Days to Die one. The bot talks to it over your home network, so everything works from the same Discord bot under **`/mc`**.

### M1. Make the container (10 minutes)
Run the **Minecraft setup script** in the **pve → Shell** (it's kept separately, not in this bot's repository). It asks a few questions (memory, IP address, Paper or vanilla, whitelist), creates the container, installs Java and Minecraft, and connects the bot by itself:
- it gives the bot a key that can **only** run the server's `mcctl` tool (start, stop, backups, the log), not a shell;
- it writes the Minecraft settings (`MC_…`) into the bot's `config.env` and restarts the bot.

Then forward **TCP port 25565** in your router to the Minecraft container's IP address, just like port 26900 for 7 Days to Die.

### M2. In Discord (3 minutes)
Make four channels, then:
```
/mc setup console channel:#mc-console      (private: admins only)
/mc setup chat channel:#mc-chat
/mc setup info channel:#mc-info address:play.oversalted.nl
/mc setup backups channel:#mc-backups      (private)
```
Players connect to `play.oversalted.nl` (the same address as 7 Days to Die works: Minecraft uses its own port). With the whitelist on, add people first: `/mc whitelist add player:Name`.

### M3. Commands
| Command | What it does |
|---|---|
| `/mc status` · `/mc players` · `/mc info` | Online or not, version, players, how to join |
| `/mc stats [player]` · `/mc top [what]` | Full stats card from the game itself (time, mobs, mining, diamonds, distance…) and 12 leaderboards |
| `/mc server start / stop / restart` 🔒 | Stop and restart warn the players first (10 seconds, `delay:` to change) |
| `/mc cmd <command>` 🔒 | Any Minecraft command (`give Steve diamond 5`, `tp Alex Steve`…), with the answer |
| `/mc announce` · `kick` · `ban` · `unban` 🔒 | Player names are suggested as you type |
| `/mc whitelist add / remove / list / on / off` 🔒 | Who may join |
| `/mc world difficulty / rule / save` 🔒 | World settings (PvP, sleeping, death messages) and saving. No cheats |
| `/mc op` 👑 | Make someone a Minecraft operator (`remove:True` takes it away) |
| `/mc update` 🔒 | Newest Minecraft version (backs up the world first) |
| `/mc diagnose` 🔒 | Health check, with Claude's explanation |
| `/mc backup now / list / keep` 🔒 | World backups (every 6 hours when someone played, and daily on the server itself) |
| `/mc backup restore` 👑 | Put a backup back. A safety backup of the world as it is comes first |

In **#mc-console** admins can type Minecraft commands directly (no `/` needed). In **#mc-chat** you talk with the players; joins, deaths and advancements show up there.

### M4. Settings
In `/opt/7dtd-discord/config.env` (container 114), then `pct exec 114 -- systemctl restart 7dtd-discord`:

| Setting | Default | Meaning |
|---|---|---|
| `MC_HOST` | *(set by the script)* | The Minecraft container's IP address. Empty = no `/mc` |
| `MC_RCON_PASSWORD` · `MC_RCON_PORT` | *(set by the script)* | From the server's `server.properties` |
| `MC_ADDRESS` | *(empty)* | What players type to join (also `/mc setup info address:`) |
| `MC_BACKUP_HOURS` | `6` | Hours between backups (`0` = off) |
| `MC_BACKUP_ONLY_WHEN_PLAYED` | `true` | Skip a backup when nobody played since the last one |
| `MC_STARTUP_WARN_MINUTES` | `10` | Warn when the server is still starting after this long |
| `MC_COMMAND` | `mc` | The command name (`/mc`) |

On the Minecraft container (`pct enter <id>`): `mcctl status | start | stop | restart | backup | backups | update | diag`. Memory, Paper/vanilla and a fixed version are in `/etc/minecraft/mcctl.conf`; game settings in `/opt/minecraft/server/server.properties` (restart after a change).

### M5. Troubleshooting
| Problem | Fix |
|---|---|
| `/mc` doesn't show up | The bot needs v2.8 (`/bot update`) and `MC_HOST` in its settings. Then Ctrl+R in Discord. |
| `/bot settings` says SSH: … | Run the Minecraft setup script again: it re-connects the bot (the world isn't touched). |
| "The RCON password was rejected" | Someone changed `rcon.password` in server.properties: run the setup script again. |
| Friends can't connect | Forward TCP 25565 to the container; check `/mc whitelist list`. |
| Lag | Give it more memory: Proxmox → container → Resources, and `MEMORY_MB` in `/etc/minecraft/mcctl.conf` (about 1 GB less than the container), then `mcctl restart`. |

---

## Part N: Give the bot its own container
The bot started out in the game's container (114). When you switch that off, the bot goes offline too. This moves it to a small container of its own (1 GB memory at most, 4 GB disk).

### N1. Move it (5 minutes)
Both containers must be running. In **Proxmox → pve → >_ Shell**:

```bash
wget -O /root/install.sh https://raw.githubusercontent.com/LordCookiies/oversalted/main/install.sh
```
```bash
bash /root/install.sh --move
```
Press **Enter** at every question. The game keeps running and nobody is disconnected; the bot itself is away for about 10 seconds. If something goes wrong, the old bot simply keeps running.

What moves: the token, channels, settings, player stats and the Minecraft connection. What stays in 114: the game, your world, and the world backups.

### N2. What's new in Discord
| Command | What it does |
|---|---|
| `/7dtd server off` 🔒 | Stops the game (saves the world) and switches its whole container off |
| `/7dtd server start` 🔒 | Switches the container on when it's off, then starts the game |
| `/mc server off` · `/mc server start` 🔒 | The same for Minecraft |
| `/bot settings` | Shows both connections and which containers are on |
| `/bot changelog channel:#updates` 🔒 | Posts what's new there after every bot update (without it: in your console channel, and in the chat channel of other servers) |
| `/bot changelog` 🔒 | Shows the newest update to everyone in the channel |

When Proxmox itself restarts, it starts every container that has **Start at boot** on. Turn that off for the game you're not playing: Proxmox → the container → Options → Start at boot.

### N3. Where things are now
| What | Where |
|---|---|
| The bot's settings and log | The bot's container: `/opt/7dtd-discord/config.env`, `journalctl -u 7dtd-discord` |
| `7dtd repair`, `scan`, `backup`, `restore` in a shell | Still in the game's container (114) |
| Settings about the game's files (`SAVE_DIR`, `LOG_FILE`, `BACKUP_DIR`, `BACKUP_KEEP`, `START_CMD`…) | Container 114: `/opt/7dtd-discord/game.env` |
| The shell channel | Now a shell in the **bot's** container |

Where other parts of this guide say *container 114* for the bot's settings, use the bot's container.

### N4. If something doesn't work
| Problem | Fix |
|---|---|
| `/bot settings` says the container isn't linked | In the bot's container: `7dtd link` shows what's wrong |
| The bot can't switch containers on/off | The same command shows what Proxmox answers |
| You want the old situation back | `bash /root/install.sh --move-back` on the Proxmox host (both containers on) |
