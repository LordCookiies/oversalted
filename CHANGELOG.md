# Changelog

## 2.16.0
- **`/bot storage`**: see how full the disks of Minecraft, 7 Days and the bot are, and what takes the space.
- **Clean up button**: removes old logs, unfinished files and downloaded packages. Never worlds, backups or settings.

## 2.15.0
- **The bot says it in the Minecraft chat channel when a new version of Paper is ready** for the server, so you know when you can use `/mc update`.
- **Only the 4 newest Minecraft backups stay.** Each new backup removes the oldest. Backups marked to keep forever always stay.

## 2.14.0
- **`/7dtd backup list` and `/mc backup list` have buttons now.** You see every backup, page by page.
- **Get download link**: the bot uploads that backup to a file-sharing site (Gofile) and gives you the link. Only you see it.
- **Delete**: removes that backup from the server, after asking if you're sure (server owner).

## 2.13.0
- **The Minecraft seed is in `/mc info`** and in the live info display.
- **`/mc world new`** (server owner): start a completely new world, random or with a `seed:` you pick. It asks first, and the old world is kept as a backup forever.

## 2.12.2
- **Minecraft joins, leaves, deaths and advancements show up in the chat channel again.** Newer Paper versions write them differently in the log, so the bot missed them.

## 2.12.1
- The bot's status always says which game it's about, and is shorter: `🧟 7 Days: 59 deaths` or `⛏ Minecraft: 1,204 blocks mined`.
- Leftover `/lol` commands are recognised and removed from Discord, also when the first try fails.

## 2.12.0
- **The League of Legends commands are gone** (`/lol`): nobody used them. The bot is now only about your servers.
- Commands that no longer exist are removed from Discord too, so they don't stay in the list.

## 2.11.0
**A new `/help`**
- One page per game, with buttons: **7 Days to Die**, **Minecraft**, **League of Legends** and **Bot**. No more long menu.
- Both games have the same layout, so you always know where to look.
- You only see the commands you can use yourself. Players don't see admin commands any more.
- Click a command to use it. No typing needed.
- The start page shows which servers are online.

## 2.10.0
**Minecraft catches up with 7 Days to Die**
- **`/mc stats`** is now a full card, from the game's own statistics (also from before the bot was there): time played, mobs killed, deaths, blocks mined, diamonds, distance, advancements, nemesis, badges and a fun fact.
- **`/mc top`** has 12 leaderboards: time, mobs, deaths, mobs per death, blocks mined, diamonds, distance, advancements, player kills, fish, chat and sessions.
- **`/mc world`** for admins: `difficulty`, `rule` (PvP, how many players must sleep, death messages) and `save`.
- **No cheats**: `/mc time` and `/mc weather` are gone.
- **World backups are uploaded** to the Minecraft backup channel when they fit, like those of 7 Days to Die.
- The Minecraft info display shows totals of the whole world, and the status line has more Minecraft facts.
- `/help` has separate Minecraft pages, and a list of handy console commands.
- When Minecraft refuses a command, the bot now says so instead of showing a green check mark.

## 2.9.1
- `/bot changelog` now shows the newest update to **everyone** in the channel where you type it.
- In other Discord servers (like a friend's), updates are posted in the **chat** channel instead of the console channel. Pick another one there with `/bot changelog channel:`.

## 2.9.0
- **The bot can have its own container**, so it stays online when you switch a game's container off. On the Proxmox host: `bash install.sh --move` (undo: `--move-back`). Settings, channels, stats and the Minecraft connection move along; the world and its backups stay with the game. The old bot is only switched off after the new one has been checked, and comes back by itself if the new one doesn't get online.
  - Everything under `/7dtd` keeps working: live console, chat, backups (also the uploads), repair, restore, updates and diagnose. A small helper next to the game does the work there. The bot reaches it with an SSH key that can start only that helper; the game console goes through the same connection, so no settings of the game change.
  - A repair, restore or backup that is running finishes even when the bot restarts or the connection drops.
- **Switch the containers on and off from Discord**: `/7dtd server off` and `/mc server off` stop the game, save the world and shut the container down (frees its memory); `start` switches it on again. The bot gets a Proxmox key that can only do this, for these containers only.
- **What's new, in Discord**: after every bot update the bot posts the changelog, in the console channel or in a channel you pick with `/bot changelog channel:`. `/bot changelog` shows it any time.
- While 7 Days to Die is switched off there are no warnings or failed backups, the info display says *Switched off*, and the status line shows other facts (also when the game is stopped while Minecraft is running).
- `7dtd link` in the bot's container checks the connections. `/bot settings` shows them too.
- The installer picks the container template for this computer's processor (it could pick ARM on a normal PC).

## 2.8.0
- **Minecraft** under `/mc`: the same bot now also manages a Minecraft Java server (Paper or vanilla) that runs in its **own** container. The bot reaches it over the network: RCON for commands, the server list ping for status, and an SSH key that may only run the server's `mcctl` tool (no shell).
  - Channels per Discord server: `/mc setup console` (live log; admins type Minecraft commands), `chat` (chat, joins, leaves, deaths, advancements, both ways), `info` (live display: address, version, players, whitelist, top players) and `backups`.
  - `/mc status`, `players`, `info`, `stats`, `top` for everyone; `/mc server start|stop|restart` (warns players first), `cmd`, `announce`, `kick`, `ban`, `unban`, `whitelist add|remove|list|on|off`, `time`, `weather`, `update`, `diagnose` (with Claude) for admins; `/mc op` for Administrators.
  - Backups every 6 hours (when someone played), `/mc backup now|list|keep`, and `/mc backup restore` for the server owner (always makes a safety backup first).
  - Says when the Minecraft server is starting, ready, stopped or crashed, and warns when it takes long to start.
  - Minecraft facts in the bot's status line, Minecraft in `/help` and `/bot settings`.
- The installer adds the SSH client the bot needs for this.
- Setting it up: see SETUP-GUIDE.md, Part M. The Minecraft server itself is installed by a separate script, not by this bot.

## 2.7.0
- **`/7dtd stats`**: a player's stats card. Zombie kills (and rank), deaths and kills per death, time played, level and score, distance travelled, longest session, PvP kills, nemesis and favourite victim, blood moon time and deaths, height records, chat messages, a survivor title, badges and a random fun fact. Without a name it shows you, if your Discord name matches your game name.
- **`/7dtd top`**: leaderboards for zombie kills, time played, deaths, kills per death, distance, level, player kills, blood moon time and chat messages.
- The bot now also records distance travelled, PvP kills, score, height records, night and blood moon play time, chat messages and who killed whom. These start counting from this version; kills, deaths, level and play time keep their history.

## 2.6.1
- `ALLOWED_GUILD_IDS`: the only Discord servers the bot works in. Every one of them gets all commands, each with its own setup; any other server gets nothing (the bot doesn't leave it, so a bot sharing the token keeps working).
- `OWNER_IDS`: Discord user IDs that always have owner rights in those servers.
- Each server can have its own shell channel (`/bot shell`); output goes back to the channel the command came from.
- Backup files are uploaded in every server's backups channel.

## 2.6.0
- **The bot works fully in more than one Discord server, each with its own setup.** No buttons:
  - In every server you (the bot's owner) are a member of, all commands work. Each server has its **own** console, chat, info and backups channels and its **own** admin role (`/7dtd setup …`, `/bot admin-role` in that server). Settings of other servers are kept in `guilds.json`; the home server's stay in `config.env`.
  - The owner or an Administrator of such a server can set up its channels and admin role. Things that affect everything (shell, restoring backups, `/bot update`, the status line, the server address) stay with you.
  - Game chat, server messages and the info display go to every server; what people type in a server's chat channel goes to the game.
  - Backup files are only uploaded in the home server; other servers get the report.
  - Servers you're not in only get `/lol` and `/help`.
- Removed the "Make this the home server" and "Turn on all commands here" buttons and `/bot trust-server`.

## 2.5.3
- Use the bot fully in more than one Discord server. In another server, the bot's owner types `/help` and presses **Turn on all commands here** (undo: `/bot trust-server trusted:False`). Your home server keeps working exactly as before.
  - Players there get the player commands, people with *Manage Server* there get the admin commands.
  - Setup, restoring backups, `/bot` and the shell stay with the bot's owner only.
  - Each channel (console, chat, info, backups, shell) can be in either server: run its `/7dtd setup …` in the server where you want it.
- Replaces the "Make this the home server" button from 2.5.2.
- `/help` shows channels from another server as text, and hides the shell channel from people who can't use it.

## 2.5.2
- `/help` in a server that isn't the bot's home now only shows the League commands, also for the bot's owner (it showed the home server's channels).
- Moving to another Discord server: in that server, `/help` gives the bot's owner a **Make this the home server** button. The game and bot commands move there and leave the old server; the old channels and admin role are forgotten, so you pick them again with `/7dtd setup`.

## 2.5.1
- **Safe to add the bot to other Discord servers.** Your server is now the bot's home server (`HOME_GUILD_ID`, found by itself). In any other server the bot only has `/lol` and `/help`; owners and admins there get **no** control over the game server, backups or the shell.
- `/lol leaderboard` shows only the people who linked in that server.
- An empty `/lol link` now explains how to link instead of unlinking you. To unlink: `/lol link unlink:True`.

## 2.5.0
- **League of Legends** commands under `/lol`:
  - `/lol champion` (abilities with cooldowns, tips, how to play against it, build links), `/lol item`, `/lol patch`, `/lol random` (random champion, by class, with a lane).
  - `/lol teams`: splits everyone in your voice channel (or a list of names) into two random teams, with random lanes and champions if you want, and a **Reroll** button.
  - With a free Riot API key: `/lol link` your Riot ID, `/lol profile` (rank, best champions, last games), `/lol live` (who's in the game right now), `/lol rotation` (free champions), `/lol leaderboard` (everyone who linked, by Solo/Duo rank).
- Ready for a big server:
  - Cooldowns on the heavier commands, and server info is cached for a few seconds, so 100 people can't flood the game console.
  - Discord → game chat: at most 5 messages per 15 seconds per person (⏳ = too fast), game colour codes are removed, long names and messages are cut short.
  - A command that fails now gives a clear message instead of "The application did not respond".
  - `/bot` is only shown to people with *Manage Server*.
- Code split into smaller files (no changes in behaviour).

## 2.4.0
- `/7dtd backup restore` can now fix a broken world with a backup you pick: **only the damaged map parts** (the rest of the world keeps all progress since the backup, the default) or **the whole world**. It checks first and only stops the server when there is something to fix. A whole-world restore of a backup that is itself damaged is refused.
- `/7dtd backup keep`: keep a known-good backup forever, so it's never cleaned up.
- Backups show when they were made and whether they're ✅ clean or ⚠ damaged; 📌 marks kept ones.
- Automatic world backups now run every 6 hours, also when nobody played (`BACKUP_ONLY_WHEN_PLAYED=true` for the old behaviour).
- In the container's shell: `7dtd backups` and `7dtd restore <backup|newest> [--whole-world]`.
- The bot notices a server restart even when the game rewrites its log file under the same name.

## 2.3.0
- Only the game server commands still start with `/7dtd`. General bot commands moved out, so the bot can do other things later:
  - `/help` (was `/7dtd help`): every command of the bot, by category.
  - `/bot update` (was `/7dtd bot-update`), `/bot settings` (was `/7dtd setup show`), `/bot status-line` (was `/7dtd setup status`).
  - `/bot shell`, `/bot shell-user`, `/bot admin-role` (were under `/7dtd setup`).
- If another program on the same bot already has a `/help` or `/bot` command, the bot leaves it alone and tells you in the console channel.

## 2.2.0
- New `/7dtd help`: an overview with categories and a menu to browse them (Server info, Fun, Players & chat, Server control, Fix & backups, Setup, Game console commands, Channels & automatic). It shows which commands you may use, and `category:` jumps straight to one.
- The bot's status in the member list now shows a new server fact or stat every hour (players online, blood moon, top zombie slayer, total kills…), and the server state when it's offline, starting or stuck.
- `/7dtd setup status`: turn the status facts on or off and choose how often they change.

## 2.1.0
- The bot watches the game's log: it says when the server is starting, when players can join, and warns when it gets stuck while loading.
- `/7dtd repair` (and `7dtd repair` in the container's shell): finds damaged world files, restores them from backups (or resets those areas only if you allow it), restarts the server and checks it loads.
- Stuck because of damaged world files? The bot fixes it by itself when the backups have good copies.
- Automatic world backups every 6 hours (when someone played), before game updates and before repairs. `/7dtd backup now|list|restore`. Posted in a backups channel, with the file when it fits Discord's limit.
- Live info display (`/7dtd setup info`): address, port, password, players, day, blood moon, uptime, top zombie slayers and rotating facts. `/7dtd info` shows it to you.
- `/7dtd diagnose`: checks the server; with an Anthropic API key, Claude explains what's wrong and how to fix it.
- The game service now saves the world before it stops (also when the container shuts down) and restarts after a crash.
- Disk-almost-full warning. `/7dtd bot-update` also accepts an uploaded `install.sh`.
- Uninstalling keeps the world backups.

## 2.0.0
- The bot now updates itself: new versions install automatically (`/7dtd bot-update` to do it by hand).
- If a new version doesn't start, the previous one is put back automatically.
- `/7dtd update`: update the game server to the newest 7 Days to Die version from Discord.
- `/7dtd help`, colour-coded embeds for console, chat and shell.
- Start/stop/restart, kick/ban, fun commands, channel setup from Discord, shell channel.
