# Changelog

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
