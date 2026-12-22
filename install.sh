#!/usr/bin/env bash
# =============================================================================
#  7 Days to Die  <->  Discord bridge  —  one-command installer (Linux / Proxmox)
#
#  Install / update / reconfigure:   sudo bash install.sh
#  Uninstall:                        sudo bash install.sh --uninstall
#  Give the bot its OWN container:   bash install.sh --move        (on the Proxmox host)
#  ... and back again:               bash install.sh --move-back   (on the Proxmox host)
#  Update in place, no questions:    sudo bash install.sh --update   (the bot does this itself)
#
#  On a Proxmox host it installs into a container (LXC) for you: either the
#  container your game server runs in, or a small new one. Use --here to
#  install on the Proxmox host itself instead (not recommended).
#
#  Every question can be pre-answered with an environment variable, e.g.
#    sudo DISCORD_TOKEN=... CONSOLE_CHANNEL_ID=... CHAT_CHANNEL_ID=... bash install.sh
# =============================================================================
set -euo pipefail

APP_NAME="7dtd-discord"
APP_DIR="/opt/${APP_NAME}"
SERVICE="${APP_NAME}.service"
UNIT_FILE="/etc/systemd/system/${SERVICE}"
SUDOERS_FILE="/etc/sudoers.d/${APP_NAME}"
# where the bot downloads its own updates from (filled in by build.sh)
DEFAULT_UPDATE_URL="https://raw.githubusercontent.com/LordCookiies/oversalted/main"

if [[ -t 1 ]]; then B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; C=$'\e[36m'; N=$'\e[0m'; else B='' G='' Y='' R='' C='' N=''; fi
info() { printf '%s==>%s %s\n' "$C" "$N" "$*"; }
ok()   { printf '%s ✔ %s %s\n' "$G" "$N" "$*"; }
warn() { printf '%s !  %s%s\n' "$Y" "$*" "$N"; }
die()  { printf '%s ✖  %s%s\n' "$R" "$*" "$N" >&2; exit 1; }

# ----------------------------------------------------------------- root check
if [[ $EUID -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1 && [[ -f "$0" ]]; then exec sudo -E bash "$0" "$@"; fi
  die "Please run as root, e.g.:  sudo bash install.sh"
fi

HAS_SYSTEMD=0; [[ -d /run/systemd/system ]] && HAS_SYSTEMD=1

# ----------------------------------------------------------------- arguments
MODE=auto; ANSWERS=""; UPDATE_ONLY=0; NO_START=0; GAME_KEY=""
while (($#)); do
  case $1 in
    --uninstall) MODE=uninstall ;;
    --here) MODE=here ;;
    --update) MODE=here; UPDATE_ONLY=1 ;;
    --answers) ANSWERS=${2:-}; shift ;;
    --move) MODE=move ;;
    --move-back) MODE=move-back ;;
    --no-start) NO_START=1 ;;                                    # used by --move
    --game-side) MODE=game-side; GAME_KEY=${2:-}; shift ;;       # used by --move, in the game's container
    *) die "Unknown option: $1" ;;
  esac
  shift
done

# answers handed over from the Proxmox host (KEY=VALUE, taken literally, file is deleted after reading)
if [[ -n $ANSWERS ]]; then
  [[ -f $ANSWERS ]] || die "Answers file $ANSWERS not found"
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^([A-Z_]+)=(.*)$ ]] || continue
    case ${BASH_REMATCH[1]} in
      DISCORD_TOKEN|CONSOLE_CHANNEL_ID|CHAT_CHANNEL_ID|ADMIN_ROLE_ID|SHARED_BOT|TELNET_HOST|TELNET_PORT|TELNET_PASSWORD|BOT_ID)
        printf -v "${BASH_REMATCH[1]}" '%s' "${BASH_REMATCH[2]}" ;;
    esac
  done <"$ANSWERS"
  rm -f "$ANSWERS"
fi

# ----------------------------------------------------------------- uninstall
if [[ $MODE == uninstall ]]; then
  info "Uninstalling ${APP_NAME}"
  if [[ $HAS_SYSTEMD == 1 ]]; then systemctl disable --now "$SERVICE" 2>/dev/null || true; fi
  rm -f "$UNIT_FILE" "$SUDOERS_FILE" /usr/local/bin/7dtd
  [[ $HAS_SYSTEMD == 1 ]] && systemctl daemon-reload || true
  if [[ -d "$APP_DIR/world-backups" ]]; then
    find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name world-backups -exec rm -rf {} +
    ok "Removed. Your world backups were kept in $APP_DIR/world-backups"
  else
    rm -rf "$APP_DIR"
    ok "Removed."
  fi
  echo "   (Your game server was not touched.)"
  exit 0
fi

# ----------------------------------------------------------------- prompts
HAVE_TTY=0; if (: </dev/tty) 2>/dev/null; then HAVE_TTY=1; fi
[[ $UPDATE_ONLY == 1 ]] && HAVE_TTY=0
# the bot moved out of this container: only its helper next to the game lives here
if [[ $UPDATE_ONLY == 1 && ! -f "$APP_DIR/config.env" && -f "$APP_DIR/game.env" ]]; then MODE=game-side; fi
[[ $MODE == game-side ]] && HAVE_TTY=0

# ask VAR "question" "default" [secret]   — skipped when VAR is already set (even to empty)
ask() {
  local __var=$1 __q=$2 __def=${3:-} __secret=${4:-} __reply=""
  if [[ -n "${!__var+x}" ]]; then return 0; fi
  if [[ $HAVE_TTY == 0 ]]; then printf -v "$__var" '%s' "$__def"; return 0; fi
  if [[ -n $__secret ]]; then
    read -r -s -p "   ${__q}: " __reply </dev/tty; echo >/dev/tty
  else
    read -r -p "   ${__q}${__def:+ [${__def}]}: " __reply </dev/tty
  fi
  printf -v "$__var" '%s' "${__reply:-$__def}"
}

# yesno "question" Y|N  -> returns 0 for yes
yesno() {
  local q=$1 def=${2:-Y} reply=""
  if [[ $HAVE_TTY == 0 ]]; then [[ $def == Y ]]; return; fi
  read -r -p "   ${q} [$([[ $def == Y ]] && echo Y/n || echo y/N)]: " reply </dev/tty
  reply=${reply:-$def}
  [[ $reply =~ ^[Yy] ]]
}

ask_id() { # ask_id VAR "question" optional?
  local __var=$1 __q=$2 __opt=${3:-}
  while :; do
    ask "$__var" "$__q"
    if [[ -z "${!__var}" && -n $__opt ]] || [[ "${!__var}" =~ ^[0-9]{15,22}$ ]]; then return 0; fi
    warn "That doesn't look like a Discord ID (right-click → Copy ID, needs Developer Mode on)."
    [[ $HAVE_TTY == 0 ]] && die "Invalid value for $__var"
    unset "$__var"
  done
}

# ----------------------------------------------------------------- dependencies
install_deps() {
  if command -v python3 >/dev/null 2>&1 && python3 -c 'import venv, ensurepip' 2>/dev/null; then return 0; fi
  info "Installing Python 3 + venv"
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip >/dev/null
  elif command -v dnf >/dev/null 2>&1; then dnf install -y -q python3 python3-pip
  elif command -v yum >/dev/null 2>&1; then yum install -y -q python3 python3-pip
  elif command -v pacman >/dev/null 2>&1; then pacman -Sy --noconfirm --needed python python-pip
  elif command -v zypper >/dev/null 2>&1; then zypper -n install python3 python3-pip
  elif command -v apk >/dev/null 2>&1; then apk add --no-cache python3 py3-pip
  else die "Could not install Python 3 automatically. Install python3 + python3-venv and re-run."
  fi
  python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3 venv module is missing (install python3-venv)."
}

# ----------------------------------------------------------------- bot self-update helper
# The bot downloads a new install.sh and runs this (in its own systemd unit, so restarting the bot
# doesn't kill it). If the new version doesn't come up within 3 minutes, the old bot.py is put back.
write_self_update_helper() {
  cat >"$APP_DIR/self-update.sh" <<'__SELF_UPDATE__'
#!/usr/bin/env bash
# usage: self-update.sh NEW_INSTALLER VERSION   (started by the bot; log: updates/update.log)
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
NEW=$1; VER=$2; SERVICE=7dtd-discord
mkdir -p "$APP_DIR/updates"
exec >>"$APP_DIR/updates/update.log" 2>&1
echo "=== $(date '+%F %T') updating to v$VER"
rollback() {
  echo "!!! $1 — rolling back"
  cp -f "$APP_DIR/bot.py.prev" "$APP_DIR/bot.py"
  echo "$VER" >"$APP_DIR/updates/failed-version"
  echo "rolled-back: $1" >"$APP_DIR/updates/result"
  systemctl restart "$SERVICE"
  exit 1
}
cp -f "$APP_DIR/bot.py" "$APP_DIR/bot.py.prev" || exit 1
rm -f "$APP_DIR/.ready"
bash "$NEW" --update </dev/null || rollback "the installer failed (see updates/update.log)"
for _ in $(seq 1 90); do
  [[ "$(cat "$APP_DIR/.ready" 2>/dev/null)" == "$VER" ]] && { echo "=== v$VER is running"; rm -f "$APP_DIR/updates/failed-version"; exit 0; }
  sleep 2
done
rollback "v$VER did not come online within 3 minutes"
__SELF_UPDATE__
  chmod 700 "$APP_DIR/self-update.sh"
}

# ----------------------------------------------------------------- safe stop for the game service
# Saves the world and shuts the game down cleanly when the service stops (also on container
# shutdown/reboot). A hard kill while the game saves is what damages world (region) files.
write_game_stop_helper() {
  mkdir -p /usr/local/sbin
  cat >/usr/local/sbin/7dtd-game-stop <<'__GAME_STOP__'
#!/usr/bin/env bash
# Clean stop for the 7 Days to Die server (systemd ExecStop): save the world, then shut down.
# usage: 7dtd-game-stop SERVERCONFIG LOGFILE      (systemd provides MAINPID)
CFG=$1; LOGF=$2
prop() { grep -v '<!--' "$CFG" 2>/dev/null | sed -n "s/.*name=\"$1\"[[:space:]]*value=\"\([^\"]*\)\".*/\1/p" | head -n1; }
PORT=$(prop TelnetPort); PASS=$(prop TelnetPassword); PORT=${PORT:-8081}
alive() { [[ -n ${MAINPID:-} ]] && kill -0 "$MAINPID" 2>/dev/null; }
ready=0
if [[ -f $LOGF ]] && tr -d '\r' <"$LOGF" | grep -E ' StartGame( done)?[[:space:]]*$' | tail -n1 | grep -q 'done'; then ready=1; fi
if [[ $ready == 0 ]]; then
  # it never finished loading the world: stop it without letting it save a half-loaded world
  alive && kill -9 "$MAINPID"
  exit 0
fi
if exec 3<>"/dev/tcp/127.0.0.1/$PORT"; then
  sleep 1
  [[ -n $PASS ]] && { printf '%s\r\n' "$PASS" >&3; sleep 1; }
  printf 'saveworld\r\n' >&3; sleep 5
  printf 'shutdown\r\n' >&3; sleep 1
  exec 3>&-
  for _ in $(seq 1 150); do alive || exit 0; sleep 1; done
fi
exit 0   # systemd takes over from here (SIGTERM, later SIGKILL)
__GAME_STOP__
  chmod 755 /usr/local/sbin/7dtd-game-stop
}

harden_game_service() { # add the clean stop + crash restart to a game service this installer made earlier
  local f="/etc/systemd/system/$GAME_UNIT"
  [[ $HAS_SYSTEMD == 1 && -f $f ]] || return 0
  grep -q '^Description=7 Days to Die dedicated server' "$f" || return 0
  grep -q '7dtd-game-stop' "$f" && return 0
  python3 - "$f" <<'__PY__'
import re, sys
p = sys.argv[1]
s = open(p).read()
m = re.search(r'^ExecStart="([^"]+)/7DaysToDieServer\.x86_64".*?-logfile "([^"]+)".*?"-configfile=([^"]+)"', s, re.M)
if m:
    d, logf, cfg = m.groups()
    cfg = cfg if cfg.startswith("/") else d + "/" + cfg
    s = re.sub(r"^(ExecStart=.*)$", lambda x: x.group(1) + '\nExecStop=/usr/local/sbin/7dtd-game-stop "%s" "%s"' % (cfg, logf), s, count=1, flags=re.M)
    s = re.sub(r"^Restart=no$", "Restart=on-failure\nRestartSec=30", s, flags=re.M)
    s = re.sub(r"^TimeoutStopSec=\d+$", "TimeoutStopSec=180", s, flags=re.M)
    s = s.replace("Wants=network-online.target\n", "Wants=network-online.target\nStartLimitIntervalSec=900\nStartLimitBurst=3\n", 1)
    open(p, "w").write(s)
__PY__
  systemctl daemon-reload
  ok "Game service now saves the world before it stops, and restarts after a crash"
}

write_cli() { # write_cli SETTINGSFILE
  cat >/usr/local/bin/7dtd <<EOF
#!/bin/sh
# 7dtd repair | scan | backup | backups | restore | diagnose   (see: 7dtd help)
[ "\$(id -u)" = 0 ] || exec sudo "\$0" "\$@"
exec "$APP_DIR/venv/bin/python" "$APP_DIR/bot.py" --cli "\$@" "$1"
EOF
  chmod 755 /usr/local/bin/7dtd
}

# ----------------------------------------------------------------- the helper next to the game
# When the bot has its own container, this same bot.py stays here as a helper that only runs when the bot
# connects. Its SSH key can start nothing but this helper, and reach nothing but the game console.
install_game_side() {
  local py="$APP_DIR/venv/bin/python" port keys=/root/.ssh/authorized_keys f="$APP_DIR/game.env"
  if [[ ! -f $f ]]; then
    [[ -f "$APP_DIR/config.env" ]] || die "No bot installation found in $APP_DIR"
    { echo "# 7 Days to Die: settings of the Discord bot's helper next to the game (the bot itself has its own container)."
      grep -vE '^[[:space:]]*(#|$)' "$APP_DIR/config.env" \
        | grep -E '^(TELNET_|START_CMD|STOP_CMD|RESTART_CMD|COMMAND_NAME|UPDATE_URL|UPDATE_CMD|STEAM|SERVER_DIR|SERVER_CONFIG_FILE|GAME_USER|LOG_FILE|SAVE_DIR|BACKUP_DIR|BACKUP_KEEP)' || true
    } >"$f"
  fi
  chmod 600 "$f"
  [[ -x $py ]] || die "The Python environment in $APP_DIR is missing."
  "$py" -c 'import discord' 2>/dev/null || "$APP_DIR/venv/bin/pip" install -q --disable-pip-version-check "discord.py>=2.3,<3"
  if ! "$py" "$APP_DIR/bot.py" --cli help "$f" >/dev/null; then
    [[ -f "$APP_DIR/bot.py.prev" ]] && cp -f "$APP_DIR/bot.py.prev" "$APP_DIR/bot.py"
    die "The new version doesn't run here; the previous one was put back."
  fi
  write_game_stop_helper
  harden_game_service
  write_cli "$f"
  cat >/usr/local/sbin/7dtd-agent <<EOF
#!/bin/sh
# started over SSH by the Discord bot (see /root/.ssh/authorized_keys)
exec "$py" -u "$APP_DIR/bot.py" --agent "$f"
EOF
  chmod 755 /usr/local/sbin/7dtd-agent
  if [[ -n $GAME_KEY ]]; then
    [[ $GAME_KEY =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]] || die "That's not an SSH key."
    if [[ ! -x /usr/sbin/sshd ]]; then
      info "Installing the SSH server"
      apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server >/dev/null
    fi
    ls /etc/ssh/ssh_host_ed25519_key.pub >/dev/null 2>&1 || ssh-keygen -A >/dev/null
    mkdir -p /run/sshd
    if /usr/sbin/sshd -T 2>/dev/null | grep -qix 'permitrootlogin no'; then
      mkdir -p /etc/ssh/sshd_config.d
      echo "PermitRootLogin forced-commands-only" >/etc/ssh/sshd_config.d/00-7dtd-bot.conf
      systemctl restart ssh 2>/dev/null || systemctl restart sshd || true
    fi
    systemctl enable --now ssh >/dev/null 2>&1 || systemctl enable --now sshd >/dev/null 2>&1 || true
    port=$(sed -n 's/^TELNET_PORT=//p' "$f" | head -n1)
    install -d -m 700 /root/.ssh
    touch "$keys"; chmod 600 "$keys"
    sed -i '\#/usr/local/sbin/7dtd-agent#d' "$keys"
    [[ -s $keys && -n $(tail -c1 "$keys") ]] && echo >>"$keys"
    printf 'command="/usr/local/sbin/7dtd-agent",restrict,port-forwarding,permitopen="127.0.0.1:%s",permitlisten="127.0.0.1:1" %s\n' \
      "${port:-8081}" "$GAME_KEY" >>"$keys"
  fi
  ok "The bot's helper is ready next to the game"
}

# ----------------------------------------------------------------- 7DTD config detection
xml_get() { # xml_get FILE PROPERTY
  grep -v '^[[:space:]]*<!--' "$1" 2>/dev/null \
    | sed -n "s/.*name=\"$2\"[[:space:]]*value=\"\([^\"]*\)\".*/\1/p" | head -n1 \
    | sed -e 's/&lt;/</g' -e 's/&gt;/>/g' -e 's/&quot;/"/g' -e "s/&apos;/'/g" -e 's/&amp;/\&/g'
}

find_server_configs() {
  # 1) config files of running dedicated servers (most reliable)
  local pid args cwd cfg
  for pid in $(pgrep -f '[7]DaysToDieServer' 2>/dev/null || true); do
    args=$(tr '\0' '\n' <"/proc/$pid/cmdline" 2>/dev/null || true)
    cfg=$(printf '%s\n' "$args" | sed -n 's/^-configfile=//p' | head -n1)
    [[ -z $cfg ]] && continue
    cwd=$(readlink "/proc/$pid/cwd" 2>/dev/null || true)
    [[ $cfg != /* ]] && cfg="$cwd/$cfg"
    [[ -f $cfg ]] && printf '%s\n' "$cfg"
  done
  # 2) any server config on disk
  local roots=() r
  for r in /home /root /opt /srv /var/lib /usr/local /games /data /mnt; do [[ -d $r ]] && roots+=("$r"); done
  ((${#roots[@]})) || return 0
  find "${roots[@]}" -maxdepth 7 \( -name node_modules -o -name .cache -o -name proc \) -prune -o \
       -type f -name '*.xml' -size -400k -print 2>/dev/null \
    | grep -v "^${APP_DIR}/" \
    | xargs -r -d '\n' grep -l 'name="TelnetPort"' 2>/dev/null || true
}

pick_server_config() {
  local list=() i
  mapfile -t list < <(find_server_configs | awk '!seen[$0]++')
  if ((${#list[@]} == 0)); then return 0; fi
  # LinuxGSM keeps the real config in sdtdserver*.xml next to a default serverconfig.xml
  local preferred=0
  for i in "${!list[@]}"; do [[ ${list[$i]} == */sdtdserver*.xml ]] && { preferred=$i; break; }; done
  if ((${#list[@]} == 1)); then SERVER_CONFIG=${list[0]}; return 0; fi
  echo "   Found these server config files:"
  for i in "${!list[@]}"; do printf '     %d) %s\n' "$((i + 1))" "${list[$i]}"; done
  unset PICK_CHOICE
  ask PICK_CHOICE "Which one does your server use?" "$((preferred + 1))"
  [[ $PICK_CHOICE =~ ^[0-9]+$ ]] && ((PICK_CHOICE >= 1 && PICK_CHOICE <= ${#list[@]})) || PICK_CHOICE=$((preferred + 1))
  SERVER_CONFIG=${list[$((PICK_CHOICE - 1))]}
}

detect_control_commands() { # sets DET_START/DET_STOP/DET_RESTART
  DET_START=""; DET_STOP=""; DET_RESTART=""; DET_DESC=""
  local home f unit pre=""
  home=$(getent passwd "${GAME_USER:-root}" | cut -d: -f6 || true)
  for f in "$home"/sdtdserver* "$(dirname "${SERVER_CONFIG:-/nonexistent}")"/../sdtdserver*; do
    if [[ -f $f && -x $f ]] && grep -q 'LinuxGSM' "$f" 2>/dev/null; then
      f=$(readlink -f "$f")
      # LinuxGSM refuses to run as root
      [[ ${GAME_USER:-root} != root ]] && pre="runuser -u $GAME_USER -- "
      DET_START="$pre$f start"; DET_STOP="$pre$f stop"; DET_RESTART="$pre$f restart"; DET_DESC="LinuxGSM ($f)"
      return 0
    fi
  done
  if [[ $HAS_SYSTEMD == 1 ]]; then
    for f in /etc/systemd/system/*.service; do
      [[ -f $f && $f != "$UNIT_FILE" ]] || continue
      if grep -qiE '7DaysToDieServer|startserver\.sh|sdtdserver' "$f"; then
        unit=$(basename "$f")
        DET_DESC="systemd service $unit"
        DET_START="systemctl start $unit"; DET_STOP="systemctl stop $unit"; DET_RESTART="systemctl restart $unit"
        return 0
      fi
    done
  fi
}

set_conf() { # set_conf KEY VALUE  — replace or add a line in config.env (value taken literally)
  local f="$APP_DIR/config.env"
  if grep -q "^$1=" "$f"; then
    K="$1" V="$2" awk 'BEGIN{k=ENVIRON["K"]; v=ENVIRON["V"]} index($0, k "=")==1 {print k "=" v; next} {print}' "$f" >"$f.tmp"
    cat "$f.tmp" >"$f"; rm -f "$f.tmp"
  else
    printf '%s=%s\n' "$1" "$2" >>"$f"
  fi
}

GAME_UNIT="7dtd-server.service"
setup_game_service() { # offers to create a systemd service for the game server; sets START_CMD
  [[ $HAS_SYSTEMD == 1 ]] || return 0
  if [[ -f /etc/systemd/system/$GAME_UNIT ]]; then
    START_CMD="systemctl start $GAME_UNIT"; ok "Using existing $GAME_UNIT"; return 0
  fi
  local pid dir="" user="" cfg=""
  pid=$(pgrep -f '[7]DaysToDieServer.x86_64' 2>/dev/null | head -n1 || true)
  if [[ -n $pid ]]; then
    dir=$(readlink "/proc/$pid/cwd" 2>/dev/null || true)
    user=$(ps -o user= -p "$pid" | tr -d ' ')
    cfg=$(tr '\0' '\n' <"/proc/$pid/cmdline" 2>/dev/null | sed -n 's/^-configfile=//p' | head -n1)
  fi
  if [[ ! -x "$dir/7DaysToDieServer.x86_64" && -n ${SERVER_CONFIG:-} ]]; then
    dir=$(dirname "$SERVER_CONFIG"); user=$(stat -c %U "$SERVER_CONFIG"); cfg=$(basename "$SERVER_CONFIG")
  fi
  [[ -n $dir && -x "$dir/7DaysToDieServer.x86_64" ]] || return 0
  cfg=${cfg:-serverconfig.xml}; user=${user:-root}
  echo "   Your game server isn't set up as a service, so Discord can't start it yet."
  echo "   I can create one ('${GAME_UNIT%.service}') for: $dir  (runs as '$user', config $cfg)"
  yesno "Create it so /7dtd server start and restart work?" Y || return 0
  cat >"/etc/systemd/system/$GAME_UNIT" <<EOF
[Unit]
Description=7 Days to Die dedicated server
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=900
StartLimitBurst=3

[Service]
Type=simple
User=$user
WorkingDirectory=$dir
Environment="LD_LIBRARY_PATH=$dir"
ExecStart="$dir/7DaysToDieServer.x86_64" -logfile "$dir/output_log.txt" -quit -batchmode -nographics -dedicated "-configfile=$cfg"
ExecStop=/usr/local/sbin/7dtd-game-stop "$dir/$cfg" "$dir/output_log.txt"
Restart=on-failure
RestartSec=30
TimeoutStopSec=180

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  ok "Created $GAME_UNIT"
  if yesno "Also start the game server automatically when this container/machine boots?" Y; then
    systemctl enable "$GAME_UNIT" >/dev/null 2>&1 && ok "Game server will start on boot"
  fi
  if [[ -n $pid ]]; then
    echo "   Your server is running right now (started the old way). That's fine: the next"
    echo "   /7dtd server restart (or stop + start) switches it over to the new service."
    echo "   If you start it some other way too (screen, crontab, a script), stop doing that."
  fi
  START_CMD="systemctl start $GAME_UNIT"; STOP_CMD=""; RESTART_CMD=""
}

configure_start_stop() { # fills START_CMD / STOP_CMD / RESTART_CMD
  echo
  info "Starting/stopping the server from Discord (/7dtd server start|stop|restart)"
  detect_control_commands
  if [[ -z ${START_CMD:-} && -n $DET_START ]]; then
    ok "Detected $DET_DESC"
    if yesno "Use it for /7dtd server start|stop|restart?" Y; then
      START_CMD=$DET_START; STOP_CMD=$DET_STOP; RESTART_CMD=$DET_RESTART
    fi
  fi
  [[ -z ${START_CMD:-} ]] && setup_game_service
  if [[ -z ${START_CMD:-} ]]; then
    echo "   Optional: shell commands that start/stop your server (leave empty to skip;"
    echo "   without a stop command the bot sends the in-game 'shutdown' command)."
    unset START_CMD STOP_CMD RESTART_CMD
    ask START_CMD "Start command" ""
    ask STOP_CMD "Stop command" ""
    ask RESTART_CMD "Restart command" ""
  fi
  STOP_CMD=${STOP_CMD:-}; RESTART_CMD=${RESTART_CMD:-}
  [[ -n $START_CMD ]] && ok "/7dtd server start will run: $START_CMD"
  return 0
}

find_steamcmd() { # prints the path of an existing steamcmd, if any
  local home=$1 f
  for f in "$(command -v steamcmd 2>/dev/null || true)" /usr/games/steamcmd "$home/steamcmd/steamcmd.sh" \
           "$home/Steam/steamcmd.sh" "$home/.steam/steamcmd/steamcmd.sh" "$home/.local/share/Steam/steamcmd/steamcmd.sh" \
           /opt/steamcmd/steamcmd.sh /root/steamcmd/steamcmd.sh; do
    [[ -n $f && -x $f ]] && { printf '%s\n' "$f"; return 0; }
  done
  find /home /opt /srv -maxdepth 5 -name steamcmd.sh -type f 2>/dev/null | head -n1
}

install_steamcmd() { # install_steamcmd USER HOME -> prints path
  local user=$1 home=$2 dir="$2/steamcmd"
  if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq lib32gcc-s1 >/dev/null 2>&1 \
      || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq lib32gcc1 >/dev/null 2>&1 || true
  fi
  mkdir -p "$dir"
  python3 -I - "$dir" 2>/dev/null <<'PY' || { rmdir "$dir" 2>/dev/null; return 1; }
import io, sys, tarfile, urllib.request
data = urllib.request.urlopen("https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz", timeout=60).read()
tarfile.open(fileobj=io.BytesIO(data)).extractall(sys.argv[1])
PY
  chown -R "$user": "$dir"
  printf '%s\n' "$dir/steamcmd.sh"
}

configure_updates() { # sets UPD_* for /7dtd update
  UPD_DONE=0; UPD_DIR=""; UPD_USER=""; UPD_STEAMCMD=""; UPD_CMD=""; UPD_CFG=""
  echo
  info "Updating the game from Discord (/7dtd update)"
  # LinuxGSM updates itself
  if [[ ${START_CMD:-} == *sdtdserver*" start" ]]; then
    UPD_CMD="${START_CMD% start} update"; UPD_DONE=1
    ok "LinuxGSM: /7dtd update will run: $UPD_CMD"
    return 0
  fi
  local pid cwd cfg home
  pid=$(pgrep -f '[7]DaysToDieServer.x86_64' 2>/dev/null | head -n1 || true)
  if [[ -n $pid ]]; then
    cwd=$(readlink "/proc/$pid/cwd" 2>/dev/null || true)
    cfg=$(tr '\0' '\n' <"/proc/$pid/cmdline" 2>/dev/null | sed -n 's/^-configfile=//p' | head -n1)
    [[ -x "$cwd/7DaysToDieServer.x86_64" ]] && UPD_DIR=$cwd
    [[ -n $cfg && $cfg != /* ]] && cfg="$cwd/$cfg"
    [[ -n $cfg && -f $cfg ]] && UPD_CFG=$cfg
  fi
  if [[ -z $UPD_DIR ]]; then
    [[ -z ${SERVER_CONFIG:-} ]] && pick_server_config
    if [[ -n ${SERVER_CONFIG:-} && -x "$(dirname "$SERVER_CONFIG")/7DaysToDieServer.x86_64" ]]; then
      UPD_DIR=$(dirname "$SERVER_CONFIG")
    fi
  fi
  if [[ -z $UPD_DIR ]]; then
    warn "Couldn't find the game server's files on this machine, so /7dtd update can't be set up here."
    return 0
  fi
  [[ -z $UPD_CFG && -n ${SERVER_CONFIG:-} && -f ${SERVER_CONFIG:-} ]] && UPD_CFG=$SERVER_CONFIG
  [[ -z $UPD_CFG && -f "$UPD_DIR/serverconfig.xml" ]] && UPD_CFG="$UPD_DIR/serverconfig.xml"
  UPD_USER=$(stat -c %U "$UPD_DIR")
  home=$(getent passwd "$UPD_USER" | cut -d: -f6 || true); home=${home:-/root}
  ok "Game files: $UPD_DIR (owner '$UPD_USER')"

  UPD_STEAMCMD=$(find_steamcmd "$home")
  if [[ -n $UPD_STEAMCMD ]]; then
    ok "Found SteamCMD: $UPD_STEAMCMD"
  else
    echo "   SteamCMD (Valve's official tool for updating game servers) isn't installed."
    if yesno "Install it now in $home/steamcmd?" Y; then
      info "Downloading SteamCMD…"
      if UPD_STEAMCMD=$(install_steamcmd "$UPD_USER" "$home"); then
        info "First start of SteamCMD (it updates itself, about a minute)…"
        runuser -u "$UPD_USER" -- env HOME="$home" "$UPD_STEAMCMD" +quit >/dev/null 2>&1 || true
        ok "SteamCMD installed"
      else
        warn "Couldn't download SteamCMD (no internet?). Re-run the installer later to try again."
        UPD_STEAMCMD=""
        return 0
      fi
    else
      return 0
    fi
  fi
  local free
  free=$(df -Pk "$UPD_DIR" | awk 'NR==2{print int($4/1024/1024)}')
  if [[ -n $free && $free -lt 10 ]]; then
    warn "Only ${free} GB free on the game's disk. Updates can need several GB; consider growing the container's disk."
  fi
  if [[ ! -f "$UPD_DIR/steamapps/appmanifest_294420.acf" ]]; then
    warn "No Steam install record found in the game folder: the first /7dtd update checks every file (slower)."
  fi
  UPD_DONE=1
  ok "/7dtd update is ready (checks for new versions every 6 hours and tells you in the console channel)"
}

apply_update_conf() {
  [[ ${UPD_DONE:-0} == 1 ]] || return 0
  set_conf UPDATE_CMD "$UPD_CMD"
  set_conf STEAMCMD "$UPD_STEAMCMD"
  set_conf SERVER_DIR "$UPD_DIR"
  set_conf GAME_USER "${UPD_USER:-root}"
  set_conf SERVER_CONFIG_FILE "$UPD_CFG"
  grep -q '^STEAM_BRANCH=' "$APP_DIR/config.env" || set_conf STEAM_BRANCH ""
  grep -q '^UPDATE_CHECK_HOURS=' "$APP_DIR/config.env" || set_conf UPDATE_CHECK_HOURS 6
}

check_token() { # prints bot "name id" on success; exit 2 = invalid token; 3 = network problem
  TOKEN="$1" python3 - <<'PY'
import json, os, sys, urllib.request, urllib.error
req = urllib.request.Request("https://discord.com/api/v10/users/@me",
      headers={"Authorization": "Bot " + os.environ["TOKEN"], "User-Agent": "DiscordBot (7dtd-discord, 1.0)"})
try:
    d = json.load(urllib.request.urlopen(req, timeout=15))
    print(d.get("username", "?"), d.get("id", ""))
except urllib.error.HTTPError as e:
    sys.exit(2 if e.code == 401 else 3)
except Exception:
    sys.exit(3)
PY
}


collect_discord() { # asks for token, channels, role, shared-bot; sets BOT_ID
  echo
  info "Discord setup"
  [[ -n ${DISCORD_TOKEN:-} ]] || cat <<EOF
   You can use the bot you already have (same token), or make a new one:
     https://discord.com/developers/applications → your app → Bot → "Reset Token"
   On that Bot page, ${B}MESSAGE CONTENT INTENT${N} must be ON.
   Channel/role IDs: Discord Settings → Advanced → Developer Mode ON, then right-click → Copy ID
EOF
  while :; do
    ask DISCORD_TOKEN "Bot token (input is hidden, just paste and press Enter)" "" secret
    if [[ -z $DISCORD_TOKEN ]]; then [[ $HAVE_TTY == 0 ]] && die "DISCORD_TOKEN is required"; unset DISCORD_TOKEN; continue; fi
    set +e; BOT_INFO=$(check_token "$DISCORD_TOKEN"); rc=$?; set -e
    if [[ $rc == 0 ]]; then ok "Token works: bot '${BOT_INFO% *}'"; BOT_ID=${BOT_INFO##* }; break; fi
    if [[ $rc == 3 ]]; then warn "Couldn't reach Discord to check the token; continuing anyway."; BOT_ID=${BOT_ID:-}; break; fi
    warn "Discord says that token is invalid."
    [[ $HAVE_TTY == 0 ]] && die "Invalid DISCORD_TOKEN"
    unset DISCORD_TOKEN
  done
  if [[ -z ${SHARED_BOT+x} ]]; then
    if yesno "Is this the token of a bot you ALREADY run somewhere else (your existing bot)?" N; then SHARED_BOT=true; else SHARED_BOT=false; fi
  fi
  [[ $SHARED_BOT == true ]] && ok "Shared bot: your other bot keeps working and keeps its own commands"

  echo "   Channels can also be picked later in Discord with: /7dtd setup console / chat and /bot shell"
  ask_id CONSOLE_CHANNEL_ID "Channel ID for the server CONSOLE (admins only, Enter = later)" optional
  while :; do
    ask_id CHAT_CHANNEL_ID "Channel ID for in-game CHAT relay (Enter = later)" optional
    [[ -z $CHAT_CHANNEL_ID || $CHAT_CHANNEL_ID != "$CONSOLE_CHANNEL_ID" ]] && break
    warn "Use two different channels for console and chat."; [[ $HAVE_TTY == 0 ]] && die "Same channel used twice"
    unset CHAT_CHANNEL_ID
  done
  ask_id ADMIN_ROLE_ID "Role ID allowed to run commands (empty = anyone with Manage Server)" optional
}

# ----------------------------------------------------------------- Proxmox host mode
is_proxmox_host() { command -v pveversion >/dev/null 2>&1 && command -v pct >/dev/null 2>&1; }

ct_name() { pct config "$1" 2>/dev/null | sed -n 's/^hostname: //p'; }

ct_run_installer() { # ct_run_installer CTID [--update]  — copy this script (+ answers) into the container and run it
  local ctid=$1 mode=${2:---here} ans
  ans=$(mktemp); chmod 600 "$ans"
  {
    for k in DISCORD_TOKEN CONSOLE_CHANNEL_ID CHAT_CHANNEL_ID ADMIN_ROLE_ID SHARED_BOT TELNET_HOST TELNET_PORT TELNET_PASSWORD BOT_ID; do
      if [[ -n ${!k+x} ]]; then printf '%s=%s\n' "$k" "${!k}"; fi
    done
  } >"$ans"
  pct push "$ctid" "$SELF" /root/7dtd-discord-install.sh --perms 700
  pct push "$ctid" "$ans" /root/.7dtd-answers --perms 600
  rm -f "$ans"
  info "Running the installer inside container $ctid…"
  echo
  pct exec "$ctid" -- bash /root/7dtd-discord-install.sh "$mode" --answers /root/.7dtd-answers
}

create_container() { # create_container [MEMORY_MB] — sets NEW_CTID
  local tstore rstore tmpl tmpls made=0 mem=${1:-512} name=${CT_NAME:-7dtd-discord}
  [[ -n ${NEW_CTID:-} ]] || NEW_CTID=$(pvesh get /cluster/nextid)
  tstore=$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active"{print $1; exit}')
  rstore=$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active"{print $1; exit}')
  [[ -n $tstore && -n $rstore ]] || die "Could not find Proxmox storage for container templates/disks."
  ask CT_STORAGE "Storage for the new container's disk" "$rstore"
  ask CT_BRIDGE "Network bridge" "vmbr0"
  info "Getting the Debian container template (only downloaded once)…"
  pveam update >/dev/null 2>&1 || true
  mapfile -t tmpls < <(pveam available --section system 2>/dev/null | awk '{print $2}' | grep -E '^debian-(1[2-9]|[2-9][0-9])-standard' \
    | grep "_$(dpkg --print-architecture 2>/dev/null || echo amd64)\." | sort -Vr)
  ((${#tmpls[@]})) || die "Could not find a Debian template (is the Proxmox host online?)."
  for tmpl in "${tmpls[@]:0:2}"; do     # the newest Debian can be too new for an older Proxmox: then the one before
    pveam list "$tstore" | grep -q "$tmpl" || pveam download "$tstore" "$tmpl" >/dev/null || continue
    info "Creating container $NEW_CTID ($name: 1 CPU, $mem MB RAM, 4 GB disk, ${tmpl%%_*})…"
    if pct create "$NEW_CTID" "$tstore:vztmpl/$tmpl" --hostname "$name" --cores 1 --memory "$mem" --swap 256 \
      --rootfs "$CT_STORAGE:4" --net0 "name=eth0,bridge=$CT_BRIDGE,ip=dhcp" --unprivileged 1 --features nesting=1 \
      --onboot 1 --description "Discord bot for the game servers" >/dev/null; then made=1; break; fi
    warn "That didn't work with ${tmpl%%_*}."
  done
  ((made)) || die "Couldn't create the container (see the message above)."
  if ! pct start "$NEW_CTID"; then
    pct start "$NEW_CTID" --debug 2>&1 | grep -E 'ERROR|WARN' | tail -n 8 || true
    die "Container $NEW_CTID was created but doesn't start. Remove it with:  pct destroy $NEW_CTID"
  fi
  info "Waiting for the container's network…"
  local i
  for i in $(seq 1 60); do
    pct exec "$NEW_CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 && { ok "Container $NEW_CTID is up"; return 0; }
    sleep 2
  done
  die "Container $NEW_CTID has no internet access (check bridge '$CT_BRIDGE' / DHCP), then re-run."
}

# ----------------------------------------------------------------- the bot's own container (--move)
running_cts() { pct list 2>/dev/null | awk 'NR>1 && $2=="running"{print $1}'; }

ct_with() { # ct_with FILE -> the first running container that has it
  local id
  for id in $(running_cts); do pct exec "$id" -- test -e "$1" 2>/dev/null && { echo "$id"; return 0; }; done
  return 0
}

ct_set_conf() { # ct_set_conf CTID KEY VALUE — like set_conf, in a container's config.env
  pct exec "$1" -- env K="$2" V="$3" F="$APP_DIR/config.env" sh -c '
    umask 077
    awk "BEGIN{k=ENVIRON[\"K\"]; v=ENVIRON[\"V\"]} index(\$0, k \"=\")==1 {if (!d) print k \"=\" v; d=1; next} {print} END{if (!d) print k \"=\" v}" "$F" >"$F.new" \
      && cat "$F.new" >"$F"; rm -f "$F.new"'
}

# what the bot remembers: settings, channels, stats, the key to the Minecraft server. (World backups stay with the game.)
STATE_FILES="config.env guilds.json stats.json commands-owned.json minecraft_key minecraft_key.pub minecraft_known_hosts minecraft-stats.json changelog-posted"
copy_state() { # copy_state FROM TO
  local t; t=$(mktemp); chmod 600 "$t"
  pct exec "$1" -- sh -c "cd $APP_DIR && tar -cf - \$(ls $STATE_FILES 2>/dev/null)" >"$t"
  pct exec "$2" -- mkdir -p "$APP_DIR"
  pct push "$2" "$t" /root/.bot-state.tar --perms 600
  rm -f "$t"
  pct exec "$2" -- sh -c "tar -C $APP_DIR --no-same-owner -xf /root/.bot-state.tar; rm -f /root/.bot-state.tar; chmod 600 $APP_DIR/config.env"
}

setup_power() { # the bot may switch ONLY the given containers on and off; sets PVE_TOKEN_VALUE
  local id user=discordbot@pve role=DiscordBotPower
  pveum role add $role --privs "VM.PowerMgmt VM.Audit" 2>/dev/null || pveum role modify $role --privs "VM.PowerMgmt VM.Audit" || return 1
  pveum user add $user --comment "Discord bot: may switch the game containers on and off" 2>/dev/null || true
  pveum user token remove $user power >/dev/null 2>&1 || true
  PVE_TOKEN_VALUE=$(pveum user token add $user power --privsep 0 --output-format json | tr -d '\n' | sed -n 's/.*"value" *: *"\([^"]*\)".*/\1/p')
  [[ -n $PVE_TOKEN_VALUE ]] || return 1
  for id in "$@"; do pveum acl modify "/vms/$id" --users $user --roles $role || return 1; done
}

write_link_conf() { # write_link_conf BOT_CT — how the bot reaches the game's container and Proxmox
  local c=$1
  ct_set_conf "$c" GAME_HOST "$GAME_IP"
  ct_set_conf "$c" GAME_SSH_KEY "$APP_DIR/game_key"
  ct_set_conf "$c" GAME_CT "$GAME_ID"
  if [[ -n ${PVE_TOKEN_VALUE:-} ]]; then
    ct_set_conf "$c" PVE_HOST "$PVE_IP"
    ct_set_conf "$c" PVE_NODE "$(hostname)"
    ct_set_conf "$c" PVE_TOKEN "discordbot@pve!power=$PVE_TOKEN_VALUE"
    [[ -n ${MC_ID:-} ]] && ct_set_conf "$c" MC_CT "$MC_ID"
  fi
  return 0
}

move_bot() { # move_bot FROM_CT
  GAME_ID=$1
  local new pub hostkey ans i ready="" want tmp
  pct exec "$GAME_ID" -- grep -q '^GAME_HOST=.' "$APP_DIR/config.env" && die "The bot already has its own container ($GAME_ID)."
  GAME_IP=$(pct exec "$GAME_ID" -- hostname -I | awk '{print $1}')
  [[ -n $GAME_IP ]] || die "Container $GAME_ID has no network address."
  MC_ID=$(ct_with /usr/local/bin/mcctl)
  echo
  echo "   The bot moves from container $GAME_ID ($(ct_name "$GAME_ID")) to a new small one. Your game server keeps running,"
  echo "   your world and its backups stay where they are. The old bot stays on until the new one has been checked."
  echo
  ask NEW_CTID "ID for the bot's container" "$(pvesh get /cluster/nextid)"
  pct status "$NEW_CTID" >/dev/null 2>&1 && die "Container $NEW_CTID already exists. Pick another ID."
  ask CT_NAME "Its name" "discord-bot"
  local power=0
  if yesno "May the bot switch container $GAME_ID${MC_ID:+ and $MC_ID (Minecraft)} on and off from Discord?" Y; then power=1; fi
  create_container 1024
  new=$NEW_CTID
  # same clock as before: times in Discord stay right
  if pct exec "$GAME_ID" -- test -e /etc/localtime; then
    tmp=$(mktemp); pct exec "$GAME_ID" -- cat /etc/localtime >"$tmp"
    pct exec "$new" -- rm -f /etc/localtime; pct push "$new" "$tmp" /etc/localtime --perms 644; rm -f "$tmp"
  fi

  info "Installing the bot in container $new (it doesn't start yet)…"
  copy_state "$GAME_ID" "$new"
  pct push "$new" "$SELF" /root/7dtd-discord-install.sh --perms 700
  pct exec "$new" -- bash /root/7dtd-discord-install.sh --update --no-start || move_failed "$new" "Installing the bot in container $new failed."
  pct exec "$new" -- sh -c "[ -f $APP_DIR/game_key ] || ssh-keygen -q -t ed25519 -N '' -C discord-bot -f $APP_DIR/game_key"
  pub=$(pct exec "$new" -- cat "$APP_DIR/game_key.pub")

  info "Setting up the bot's helper next to the game (container $GAME_ID)…"
  pct push "$GAME_ID" "$SELF" /root/7dtd-discord-install.sh --perms 700
  pct exec "$GAME_ID" -- bash /root/7dtd-discord-install.sh --game-side "$pub" || move_failed "$new" "Setting up the helper in container $GAME_ID failed."
  hostkey=$(pct exec "$GAME_ID" -- cat /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $1" "$2}')
  pct exec "$new" -- env L="7dtd-game $hostkey" F="$APP_DIR/game_known_hosts" sh -c 'echo "$L" >"$F"; chmod 644 "$F"'

  PVE_TOKEN_VALUE=""
  if ((power)); then
    PVE_IP=$(ip -4 -o addr show dev "$CT_BRIDGE" 2>/dev/null | awk '{print $4; exit}'); PVE_IP=${PVE_IP%/*}
    [[ -n $PVE_IP ]] || PVE_IP=$(hostname -i | awk '{print $1}')
    if setup_power "$GAME_ID" ${MC_ID:+"$MC_ID"}; then
      tmp=$(mktemp); cat /etc/pve/pve-root-ca.pem >"$tmp"
      [[ -f /etc/pve/local/pveproxy-ssl.pem ]] && cat /etc/pve/local/pveproxy-ssl.pem >>"$tmp"
      pct push "$new" "$tmp" "$APP_DIR/proxmox-ca.pem" --perms 644; rm -f "$tmp"
      ok "The bot may switch container $GAME_ID${MC_ID:+ and $MC_ID} on and off, and nothing else"
    else
      warn "Couldn't make the Proxmox key, so the bot can't switch containers on and off. The rest works."
      PVE_TOKEN_VALUE=""
    fi
  fi
  write_link_conf "$new"

  info "Checking the connection from the bot's new container…"
  pct exec "$new" -- /usr/local/bin/7dtd link || move_failed "$new" "The new container can't reach the game's container."

  info "Switching over…"
  pct exec "$GAME_ID" -- systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
  copy_state "$GAME_ID" "$new"          # again: what changed in the meantime
  write_link_conf "$new"
  want=$(pct exec "$new" -- sed -n 's/^BOT_VERSION = "\(.*\)"/\1/p' "$APP_DIR/bot.py")
  pct exec "$new" -- rm -f "$APP_DIR/.ready"
  pct exec "$new" -- systemctl enable --now "$SERVICE" >/dev/null 2>&1 || true
  for i in $(seq 1 "${READY_TRIES:-45}"); do
    [[ "$(pct exec "$new" -- cat "$APP_DIR/.ready" 2>/dev/null)" == "$want" ]] && { ready=1; break; }
    sleep 2
  done
  if [[ -z $ready ]]; then
    warn "The bot didn't come online in its new container. Last lines of its log:"
    pct exec "$new" -- journalctl -u "$SERVICE" -n 15 --no-pager || true
    pct exec "$new" -- systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
    pct exec "$GAME_ID" -- systemctl enable --now "$SERVICE" >/dev/null 2>&1 || true
    move_failed "$new" "The old bot is running again in container $GAME_ID."
  fi
  # from now on the old one can't start by accident (two bots would answer everything twice)
  pct exec "$GAME_ID" -- mv "$APP_DIR/config.env" "$APP_DIR/config.env.moved"
  echo
  ok "${B}Done!${N} The bot now lives in container $new ($CT_NAME) and is online."
  if [[ -n ${MC_ID:-} ]]; then echo "   Minecraft (container $MC_ID) stays connected as it was."; fi
  cat <<EOF

   In Discord:
     /bot settings               shows both connections
     /7dtd server start          also switches container $GAME_ID on when it's off
     /7dtd server off            stops the game and switches its container off
   Give Discord a minute to show the new options (restart Discord if they don't appear).

   Changed your mind?  bash $(basename "$SELF") --move-back
EOF
}

remove_link() { # remove_link GAME_CT — the bot is (still) in that container: the keys for the link aren't needed
  pct exec "$1" -- sh -c "sed -i '\\#/usr/local/sbin/7dtd-agent#d' /root/.ssh/authorized_keys 2>/dev/null
    rm -f $APP_DIR/game.env /usr/local/sbin/7dtd-agent
    [ -f /usr/local/bin/7dtd ] && sed -i 's#$APP_DIR/game.env#$APP_DIR/config.env#' /usr/local/bin/7dtd; true"
  pveum user token remove discordbot@pve power >/dev/null 2>&1 || true
}

move_failed() { # move_failed NEW_CT MESSAGE — nothing was switched over: the old bot is still the one that runs
  warn "$2"
  if yesno "Remove the new container $1 again? (made just now, nothing of yours is in it)" Y; then
    pct stop "$1" >/dev/null 2>&1 || true
    pct destroy "$1" >/dev/null && ok "Container $1 removed"
  fi
  remove_link "$GAME_ID"
  die "The bot was NOT moved: it still runs in container $GAME_ID, as before. Send me the lines above and I'll look at it."
}

move_back() {
  local new game
  new=$(ct_with "$APP_DIR/config.env"); game=$(ct_with "$APP_DIR/config.env.moved")
  [[ -n $new && -n $game && $new != "$game" ]] || die "Both containers must be running: the bot's own one and the game's."
  yesno "Move the bot from container $new back into the game's container $game?" Y || exit 0
  pct exec "$new" -- systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
  copy_state "$new" "$game"
  # settings of the link don't belong there; the game's own settings come from before the move
  pct exec "$game" -- sh -c "cd $APP_DIR && grep -vE '^(GAME_|PVE_|MC_CT=)' config.env >config.env.new; grep '^GAME_USER=' config.env.moved >>config.env.new; cat config.env.new >config.env; rm -f config.env.new; chmod 600 config.env"
  pct exec "$game" -- bash "$APP_DIR/install.sh" --update
  pct exec "$game" -- rm -f "$APP_DIR/config.env.moved"
  remove_link "$game"
  ok "The bot is back in container $game. Its own container isn't needed any more; remove it with:"
  echo "     pct stop $new; pct destroy $new"
}

proxmox_main() {
  [[ -f "$0" ]] || die "Save the installer as a file first (e.g. install.sh), then run: bash install.sh"
  SELF=$(readlink -f "$0")
  echo
  echo "${B}  7 Days to Die  ⇄  Discord bridge — Proxmox installer${N}"
  echo
  ok "Proxmox host detected: the bridge will be installed in a container, not on the host itself."
  info "Looking through your running containers…"
  local id existing="" game="" game_cfg="" vms
  for id in $(pct list 2>/dev/null | awk 'NR>1 && $2=="running"{print $1}'); do
    if [[ -z $existing ]] && pct exec "$id" -- test -f "$APP_DIR/config.env" 2>/dev/null; then existing=$id; fi
    # "[7]" so the search does not find its own command line
    if [[ -z $game ]] && pct exec "$id" -- sh -c 'pgrep -f "[7]DaysToDieServer" >/dev/null 2>&1' 2>/dev/null; then
      game=$id
    elif [[ -z $game_cfg ]] && pct exec "$id" -- sh -c 'grep -rlsq --include="*.xml" "name=\"TelnetPort\"" /home /root /opt /srv 2>/dev/null' 2>/dev/null; then
      game_cfg=$id
    fi
  done
  [[ -z $game ]] && game=$game_cfg

  if [[ -n $existing ]]; then
    ok "The bridge is already installed in container $existing ($(ct_name "$existing"))."
    if pct exec "$existing" -- sh -c "grep -q '^SERVER_DIR=.' $APP_DIR/config.env && ! grep -q '^GAME_HOST=.' $APP_DIR/config.env"; then
      echo "   It shares that container with your game server, so it goes offline when you switch that off."
      if yesno "Give the bot its own container?" N; then move_bot "$existing"; return; fi
    fi
    if yesno "Update it there and keep your settings?" Y; then
      SELF=$SELF ct_run_installer "$existing" --update; return
    fi
    if yesno "Reinstall it there and answer all questions again?" N; then
      SELF=$SELF ct_run_installer "$existing"; return
    fi
  fi

  local target=""
  if [[ -n $game ]]; then
    ok "Found your 7 Days to Die server in container $game ($(ct_name "$game"))."
    echo "   Installing the bridge INSIDE that container is easiest: telnet settings are read"
    echo "   automatically and /7dtd server start|stop|restart will work."
    if yesno "Install it inside container $game?" Y; then target=$game; fi
  else
    warn "Could not find a 7 Days to Die server in a running container automatically."
    vms=$(qm list 2>/dev/null | awk 'NR>1 && $3=="running"{print "     VM " $1 " (" $2 ")"}')
    if [[ -n $vms ]]; then
      echo "   If your game server runs in one of these VMs, it's best to copy install.sh into"
      echo "   that VM and run it there instead (Ctrl+C to stop now):"
      echo "$vms"
    fi
  fi
  if [[ -z $target ]]; then
    echo "   Your containers:"
    pct list 2>/dev/null | awk 'NR>1 && $2=="running"{print "     " $1 "  " $NF}'
    while :; do
      ask GAME_CT "Number of the container your game server runs in (empty = make a new small container)" ""
      [[ -z $GAME_CT ]] && break
      if pct status "$GAME_CT" 2>/dev/null | grep -q running; then target=$GAME_CT; game=$GAME_CT; break; fi
      warn "Container '$GAME_CT' doesn't exist or isn't running."
      [[ $HAVE_TTY == 0 ]] && die "Invalid GAME_CT"
      unset GAME_CT
    done
  fi

  collect_discord

  if [[ -z $target ]]; then
    echo
    info "Game server connection (over the network)"
    local guess="" 
    [[ -n $game ]] && guess=$(pct exec "$game" -- hostname -I 2>/dev/null | awk '{print $1}')
    ask TELNET_HOST "IP address of the game server" "$guess"
    ask TELNET_PORT "Telnet port (TelnetPort in serverconfig.xml)" "8081"
    ask TELNET_PASSWORD "Telnet password (TelnetPassword in serverconfig.xml)" "" secret
    if [[ -z $TELNET_PASSWORD ]]; then
      warn "7 Days to Die only allows telnet from other machines when TelnetPassword is set."
      warn "Set TelnetPassword in serverconfig.xml, restart the game server, and edit"
      warn "TELNET_PASSWORD in $APP_DIR/config.env in the new container afterwards."
    fi
    create_container
    target=$NEW_CTID
  fi

  ct_run_installer "$target"
  echo
  ok "All done. The bridge lives in container $target ($(ct_name "$target"))."
  echo "   Logs:      pct exec $target -- journalctl -u ${APP_NAME} -f"
  echo "   Update:    run this installer on the Proxmox host again"
  echo "   Uninstall: pct exec $target -- bash $APP_DIR/install.sh --uninstall"
}

if [[ $MODE == move || $MODE == move-back ]]; then
  is_proxmox_host || die "Run this on the Proxmox host (in the web page: click your node, then >_ Shell)."
  SELF=$(readlink -f "$0")
  echo; echo "${B}  Discord bot: its own container${N}"; echo
  if [[ $MODE == move-back ]]; then move_back; exit 0; fi
  FROM=$(ct_with "$APP_DIR/config.env")
  [[ -n $FROM ]] || die "I couldn't find the bot in a running container."
  move_bot "$FROM"
  exit 0
fi

if [[ $MODE == auto ]] && is_proxmox_host; then
  proxmox_main
  exit 0
fi

# =============================================================================
echo
echo "${B}  7 Days to Die  ⇄  Discord bridge installer${N}"
echo

[[ $MODE == game-side ]] || install_deps
if ! command -v ssh >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
  # the bot reaches a Minecraft server in another container over SSH (/mc)
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-client >/dev/null 2>&1 \
    || { apt-get update -qq >/dev/null 2>&1 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-client >/dev/null 2>&1; } \
    || warn "Couldn't install the SSH client: /mc (Minecraft) needs it."
fi
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || die "Python $PYV is too old (need 3.8+)."
ok "Python $PYV"

KEEP_CONFIG=0
if [[ $MODE == game-side ]]; then
  KEEP_CONFIG=1
elif [[ $UPDATE_ONLY == 1 ]]; then
  [[ -f "$APP_DIR/config.env" ]] || die "--update needs an existing installation in $APP_DIR"
  KEEP_CONFIG=1
elif [[ -f "$APP_DIR/config.env" ]]; then
  info "An existing installation was found."
  if yesno "Keep your current settings and just update/restart the bot?" Y; then KEEP_CONFIG=1; fi
fi

if [[ $KEEP_CONFIG == 0 ]]; then
  # ---------------------------------------------------------- game server
  info "Looking for your 7 Days to Die server config…"
  SERVER_CONFIG=${SERVER_CONFIG:-}
  [[ -z $SERVER_CONFIG ]] && pick_server_config
  if [[ -n $SERVER_CONFIG && -f $SERVER_CONFIG ]]; then
    ok "Using $SERVER_CONFIG"
    X_ENABLED=$(xml_get "$SERVER_CONFIG" TelnetEnabled)
    X_PORT=$(xml_get "$SERVER_CONFIG" TelnetPort)
    X_PASS=$(xml_get "$SERVER_CONFIG" TelnetPassword)
    if [[ ${X_ENABLED,,} == false ]]; then
      warn "Telnet is disabled in this config, but the bot needs it."
      if yesno "Enable it now? (a backup is kept; the game server needs a restart afterwards)" Y; then
        cp -p "$SERVER_CONFIG" "$SERVER_CONFIG.bak-$(date +%Y%m%d%H%M%S)"
        sed -i 's/\(name="TelnetEnabled"[[:space:]]*value="\)[^"]*"/\1true"/' "$SERVER_CONFIG"
        ok "Telnet enabled. Restart your game server for this to take effect."
      fi
    fi
    GAME_USER=$(stat -c %U "$SERVER_CONFIG")
  else
    warn "No server config found on this machine. (Fine if the server runs elsewhere, e.g. a rented host.)"
    X_PORT=""; X_PASS=""
    GAME_USER=root
  fi

  ask TELNET_HOST "Game server address" "127.0.0.1"
  ask TELNET_PORT "Telnet port" "${X_PORT:-8081}"
  if [[ -z ${TELNET_PASSWORD+x} ]]; then
    if [[ -n ${X_PASS:-} ]]; then
      TELNET_PASSWORD=$X_PASS; ok "Telnet password read from server config"
    else
      ask TELNET_PASSWORD "Telnet password (leave empty if none)" "" secret
    fi
  fi
  if [[ $TELNET_HOST != 127.0.0.1 && $TELNET_HOST != localhost && -z $TELNET_PASSWORD ]]; then
    warn "Remote servers only accept telnet with a password set (TelnetPassword in serverconfig.xml)."
  fi

  collect_discord

  configure_start_stop
  configure_updates
fi

# ----------------------------------------------------------------- write files
info "Installing to $APP_DIR"
mkdir -p "$APP_DIR"

# keep a copy of this installer for later updates / uninstall
if [[ -f "$0" && "$(readlink -f "$0")" != "$APP_DIR/install.sh" ]]; then cp "$0" "$APP_DIR/install.sh"; chmod 700 "$APP_DIR/install.sh"; fi

[[ $MODE == game-side && -f "$APP_DIR/bot.py" ]] && cp -f "$APP_DIR/bot.py" "$APP_DIR/bot.py.prev"
cat >"$APP_DIR/bot.py" <<'__7DTD_BOT_PY__'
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
* General commands: /help (every command by category) and /bot (settings, permissions,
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

BOT_VERSION = "2.10.0"
CHANGELOG = "## 2.10.0\n**Minecraft catches up with 7 Days to Die**\n- **`/mc stats`** is now a full card, from the game's own statistics (also from before the bot was there): time played, mobs killed, deaths, blocks mined, diamonds, distance, advancements, nemesis, badges and a fun fact.\n- **`/mc top`** has 12 leaderboards: time, mobs, deaths, mobs per death, blocks mined, diamonds, distance, advancements, player kills, fish, chat and sessions.\n- **`/mc world`** for admins: `difficulty`, `rule` (PvP, how many players must sleep, death messages) and `save`.\n- **No cheats**: `/mc time` and `/mc weather` are gone.\n- **World backups are uploaded** to the Minecraft backup channel when they fit, like those of 7 Days to Die.\n- The Minecraft info display shows totals of the whole world, and the status line has more Minecraft facts.\n- `/help` has separate Minecraft pages, and a list of handy console commands.\n- When Minecraft refuses a command, the bot now says so instead of showing a green check mark.\n\n## 2.9.1\n- `/bot changelog` now shows the newest update to **everyone** in the channel where you type it.\n- In other Discord servers (like a friend's), updates are posted in the **chat** channel instead of the console channel. Pick another one there with `/bot changelog channel:`.\n\n## 2.9.0\n- **The bot can have its own container**, so it stays online when you switch a game's container off. On the Proxmox host: `bash install.sh --move` (undo: `--move-back`). Settings, channels, stats and the Minecraft connection move along; the world and its backups stay with the game. The old bot is only switched off after the new one has been checked, and comes back by itself if the new one doesn't get online.\n  - Everything under `/7dtd` keeps working: live console, chat, backups (also the uploads), repair, restore, updates and diagnose. A small helper next to the game does the work there. The bot reaches it with an SSH key that can start only that helper; the game console goes through the same connection, so no settings of the game change.\n  - A repair, restore or backup that is running finishes even when the bot restarts or the connection drops.\n- **Switch the containers on and off from Discord**: `/7dtd server off` and `/mc server off` stop the game, save the world and shut the container down (frees its memory); `start` switches it on again. The bot gets a Proxmox key that can only do this, for these containers only.\n- **What's new, in Discord**: after every bot update the bot posts the changelog, in the console channel or in a channel you pick with `/bot changelog channel:`. `/bot changelog` shows it any time.\n- While 7 Days to Die is switched off there are no warnings or failed backups, the info display says *Switched off*, and the status line shows other facts (also when the game is stopped while Minecraft is running).\n- `7dtd link` in the bot's container checks the connections. `/bot settings` shows them too.\n- The installer picks the container template for this computer's processor (it could pick ARM on a normal PC).\n\n## 2.8.0\n- **Minecraft** under `/mc`: the same bot now also manages a Minecraft Java server (Paper or vanilla) that runs in its **own** container. The bot reaches it over the network: RCON for commands, the server list ping for status, and an SSH key that may only run the server's `mcctl` tool (no shell).\n  - Channels per Discord server: `/mc setup console` (live log; admins type Minecraft commands), `chat` (chat, joins, leaves, deaths, advancements, both ways), `info` (live display: address, version, players, whitelist, top players) and `backups`.\n  - `/mc status`, `players`, `info`, `stats`, `top` for everyone; `/mc server start|stop|restart` (warns players first), `cmd`, `announce`, `kick`, `ban`, `unban`, `whitelist add|remove|list|on|off`, `time`, `weather`, `update`, `diagnose` (with Claude) for admins; `/mc op` for Administrators.\n  - Backups every 6 hours (when someone played), `/mc backup now|list|keep`, and `/mc backup restore` for the server owner (always makes a safety backup first).\n  - Says when the Minecraft server is starting, ready, stopped or crashed, and warns when it takes long to start.\n  - Minecraft facts in the bot's status line, Minecraft in `/help` and `/bot settings`.\n- The installer adds the SSH client the bot needs for this.\n- Setting it up: see SETUP-GUIDE.md, Part M. The Minecraft server itself is installed by a separate script, not by this bot.\n\n## 2.7.0\n- **`/7dtd stats`**: a player's stats card. Zombie kills (and rank), deaths and kills per death, time played, level and score, distance travelled, longest session, PvP kills, nemesis and favourite victim, blood moon time and deaths, height records, chat messages, a survivor title, badges and a random fun fact. Without a name it shows you, if your Discord name matches your game name.\n- **`/7dtd top`**: leaderboards for zombie kills, time played, deaths, kills per death, distance, level, player kills, blood moon time and chat messages.\n- The bot now also records distance travelled, PvP kills, score, height records, night and blood moon play time, chat messages and who killed whom. These start counting from this version; kills, deaths, level and play time keep their history.\n\n## 2.6.1\n- `ALLOWED_GUILD_IDS`: the only Discord servers the bot works in. Every one of them gets all commands, each with its own setup; any other server gets nothing (the bot doesn't leave it, so a bot sharing the token keeps working).\n- `OWNER_IDS`: Discord user IDs that always have owner rights in those servers.\n- Each server can have its own shell channel (`/bot shell`); output goes back to the channel the command came from.\n- Backup files are uploaded in every server's backups channel.\n\n## 2.6.0\n- **The bot works fully in more than one Discord server, each with its own setup.** No buttons:\n  - In every server you (the bot's owner) are a member of, all commands work. Each server has its **own** console, chat, info and backups channels and its **own** admin role (`/7dtd setup …`, `/bot admin-role` in that server). Settings of other servers are kept in `guilds.json`; the home server's stay in `config.env`.\n  - The owner or an Administrator of such a server can set up its channels and admin role. Things that affect everything (shell, restoring backups, `/bot update`, the status line, the server address) stay with you.\n  - Game chat, server messages and the info display go to every server; what people type in a server's chat channel goes to the game.\n  - Backup files are only uploaded in the home server; other servers get the report.\n  - Servers you're not in only get `/lol` and `/help`.\n- Removed the \"Make this the home server\" and \"Turn on all commands here\" buttons and `/bot trust-server`.\n\n## 2.5.3\n- Use the bot fully in more than one Discord server. In another server, the bot's owner types `/help` and presses **Turn on all commands here** (undo: `/bot trust-server trusted:False`). Your home server keeps working exactly as before.\n  - Players there get the player commands, people with *Manage Server* there get the admin commands.\n  - Setup, restoring backups, `/bot` and the shell stay with the bot's owner only.\n  - Each channel (console, chat, info, backups, shell) can be in either server: run its `/7dtd setup …` in the server where you want it.\n- Replaces the \"Make this the home server\" button from 2.5.2.\n- `/help` shows channels from another server as text, and hides the shell channel from people who can't use it.\n\n## 2.5.2\n- `/help` in a server that isn't the bot's home now only shows the League commands, also for the bot's owner (it showed the home server's channels).\n- Moving to another Discord server: in that server, `/help` gives the bot's owner a **Make this the home server** button. The game and bot commands move there and leave the old server; the old channels and admin role are forgotten, so you pick them again with `/7dtd setup`.\n\n## 2.5.1\n- **Safe to add the bot to other Discord servers.** Your server is now the bot's home server (`HOME_GUILD_ID`, found by itself). In any other server the bot only has `/lol` and `/help`; owners and admins there get **no** control over the game server, backups or the shell.\n- `/lol leaderboard` shows only the people who linked in that server.\n- An empty `/lol link` now explains how to link instead of unlinking you. To unlink: `/lol link unlink:True`.\n\n## 2.5.0\n- **League of Legends** commands under `/lol`:\n  - `/lol champion` (abilities with cooldowns, tips, how to play against it, build links), `/lol item`, `/lol patch`, `/lol random` (random champion, by class, with a lane).\n  - `/lol teams`: splits everyone in your voice channel (or a list of names) into two random teams, with random lanes and champions if you want, and a **Reroll** button.\n  - With a free Riot API key: `/lol link` your Riot ID, `/lol profile` (rank, best champions, last games), `/lol live` (who's in the game right now), `/lol rotation` (free champions), `/lol leaderboard` (everyone who linked, by Solo/Duo rank).\n- Ready for a big server:\n  - Cooldowns on the heavier commands, and server info is cached for a few seconds, so 100 people can't flood the game console.\n  - Discord → game chat: at most 5 messages per 15 seconds per person (⏳ = too fast), game colour codes are removed, long names and messages are cut short.\n  - A command that fails now gives a clear message instead of \"The application did not respond\".\n  - `/bot` is only shown to people with *Manage Server*.\n- Code split into smaller files (no changes in behaviour).\n\n## 2.4.0\n- `/7dtd backup restore` can now fix a broken world with a backup you pick: **only the damaged map parts** (the rest of the world keeps all progress since the backup, the default) or **the whole world**. It checks first and only stops the server when there is something to fix. A whole-world restore of a backup that is itself damaged is refused.\n- `/7dtd backup keep`: keep a known-good backup forever, so it's never cleaned up.\n- Backups show when they were made and whether they're ✅ clean or ⚠ damaged; 📌 marks kept ones.\n- Automatic world backups now run every 6 hours, also when nobody played (`BACKUP_ONLY_WHEN_PLAYED=true` for the old behaviour).\n- In the container's shell: `7dtd backups` and `7dtd restore <backup|newest> [--whole-world]`.\n- The bot notices a server restart even when the game rewrites its log file under the same name.\n\n## 2.3.0\n- Only the game server commands still start with `/7dtd`. General bot commands moved out, so the bot can do other things later:\n  - `/help` (was `/7dtd help`): every command of the bot, by category.\n  - `/bot update` (was `/7dtd bot-update`), `/bot settings` (was `/7dtd setup show`), `/bot status-line` (was `/7dtd setup status`).\n  - `/bot shell`, `/bot shell-user`, `/bot admin-role` (were under `/7dtd setup`).\n- If another program on the same bot already has a `/help` or `/bot` command, the bot leaves it alone and tells you in the console channel.\n\n## 2.2.0\n- New `/7dtd help`: an overview with categories and a menu to browse them (Server info, Fun, Players & chat, Server control, Fix & backups, Setup, Game console commands, Channels & automatic). It shows which commands you may use, and `category:` jumps straight to one.\n- The bot's status in the member list now shows a new server fact or stat every hour (players online, blood moon, top zombie slayer, total kills…), and the server state when it's offline, starting or stuck.\n- `/7dtd setup status`: turn the status facts on or off and choose how often they change.\n\n## 2.1.0\n- The bot watches the game's log: it says when the server is starting, when players can join, and warns when it gets stuck while loading.\n- `/7dtd repair` (and `7dtd repair` in the container's shell): finds damaged world files, restores them from backups (or resets those areas only if you allow it), restarts the server and checks it loads.\n- Stuck because of damaged world files? The bot fixes it by itself when the backups have good copies.\n- Automatic world backups every 6 hours (when someone played), before game updates and before repairs. `/7dtd backup now|list|restore`. Posted in a backups channel, with the file when it fits Discord's limit.\n- Live info display (`/7dtd setup info`): address, port, password, players, day, blood moon, uptime, top zombie slayers and rotating facts. `/7dtd info` shows it to you.\n- `/7dtd diagnose`: checks the server; with an Anthropic API key, Claude explains what's wrong and how to fix it.\n- The game service now saves the world before it stops (also when the container shuts down) and restarts after a crash.\n- Disk-almost-full warning. `/7dtd bot-update` also accepts an uploaded `install.sh`.\n- Uninstalling keeps the world backups.\n\n## 2.0.0\n- The bot now updates itself: new versions install automatically (`/7dtd bot-update` to do it by hand).\n- If a new version doesn't start, the previous one is put back automatically.\n- `/7dtd update`: update the game server to the newest 7 Days to Die version from Discord.\n- `/7dtd help`, colour-coded embeds for console, chat and shell.\n- Start/stop/restart, kick/ban, fun commands, channel setup from Discord, shell channel.\n"      # filled in by build.sh with the newest entries of CHANGELOG.md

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


# --------------------------------------------------------------------------- telnet

# Log lines start with a timestamp: "2024-05-01T12:00:00 1234.567 INF ..."
# Command output does not, which is how we capture the response of a command.
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\s")
IAC_RE = re.compile(rb"\xff[\xfb-\xfe].|\xff[\xf0-\xfa]", re.S)
CHAT_RE = re.compile(
    r"Chat \(from '(?P<src>[^']*)', entity id '(?P<eid>[^']*)', to '(?P<to>[^']*)'\): "
    r"'(?P<name>.*?)': (?P<msg>.*)$"
)
GMSG_RE = re.compile(r"\bGMSG: (?P<msg>.*)$")
PLAYER_RE = re.compile(r"^\s*\d+\. id=(?P<id>\d+), (?P<name>.*?), pos=")
TOTAL_RE = re.compile(r"Total of (\d+) in the game")
TIME_RE = re.compile(r"Day (\d+), (\d{1,2}:\d{2})")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class AuthError(Exception):
    pass


class TelnetClient:
    """Keeps a connection to the 7DTD telnet console open, reconnecting forever."""

    def __init__(self, host, port, password, on_line, on_state):
        self.host, self.port, self.password = host, port, password
        self._on_line = on_line
        self._on_state = on_state
        self.connected = False
        self._writer = None
        self._lock = asyncio.Lock()
        self._capture = None
        self._capture_last = 0.0
        self._quiet = False
        self.gate = None          # optional: only connect while this returns True (the game runs elsewhere)
        self.tunnel = False       # through SSH: a connection without any greeting isn't a game console

    async def run(self):
        delay = 5
        said = None
        while True:
            if self.gate is not None and not self.gate():
                await asyncio.sleep(2)
                continue
            wait = delay
            try:
                await self._session()
                reason = "connection closed by server"
                delay = 5
            except AuthError as e:
                reason = str(e)
                wait = 300  # don't get our IP blocked for too many failed logins
            except asyncio.CancelledError:
                raise
            except (OSError, ConnectionError, asyncio.TimeoutError) as e:
                reason = str(e) or e.__class__.__name__
                delay = min(delay * 2, 30)
            except Exception as e:  # pragma: no cover - safety net
                log.exception("Unexpected telnet error")
                reason = repr(e)
            if reason != said:
                log.warning("Telnet: %s (retrying in %ss)", reason, wait)
                said = reason
            await self._on_state(False, reason)
            await asyncio.sleep(wait)

    async def _session(self):
        log.debug("Connecting to telnet %s:%s", self.host, self.port)
        reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 10)
        try:
            buf = await self._login(reader, writer)
            self._writer = writer
            self.connected = True
            log.info("Telnet connected")
            await self._on_state(True, None)
            while True:
                *lines, buf = buf.split(b"\n")
                for raw in lines:
                    self._handle(raw)
                chunk = await reader.read(65536)
                if not chunk:
                    return
                buf += IAC_RE.sub(b"", chunk)
        finally:
            self.connected = False
            self._writer = None
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _login(self, reader, writer):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 20
        buf, sent = b"", False
        while loop.time() < deadline:
            try:
                chunk = await asyncio.wait_for(reader.read(4096), 3)
            except asyncio.TimeoutError:
                if not sent and self.tunnel and not buf:
                    raise ConnectionError("no answer from the game console yet")
                if not sent:
                    return buf  # no password prompt: console is open
                continue
            if not chunk:
                raise ConnectionError("server closed the connection during login")
            buf += IAC_RE.sub(b"", chunk)
            low = buf.lower()
            if b"incorrect" in low or b"wrong password" in low:
                raise AuthError("telnet login failed: wrong TELNET_PASSWORD")
            if sent and b"logon successful" in low:
                end = buf.find(b"\n", low.find(b"logon successful"))
                return buf[end + 1:] if end >= 0 else b""
            if not sent and b"password" in low:
                if not self.password:
                    raise AuthError("server asks for a telnet password but TELNET_PASSWORD is empty")
                writer.write(self.password.encode("utf-8") + b"\r\n")
                await writer.drain()
                sent, buf = True, b""
            elif not sent and b"connected with" in low:
                return buf
        raise ConnectionError("timed out during telnet login")

    def _handle(self, raw):
        line = raw.decode("utf-8", "replace").rstrip()
        if not line.strip():
            return
        if self._capture is not None:
            if not TS_RE.match(line):
                self._capture.append(line)
                self._capture_last = time.monotonic()
                if self._quiet:
                    return
            elif self._quiet and "Executing command '" in line and "by Telnet" in line:
                return
        self._on_line(line)

    def _write(self, cmd):
        if not self.connected or self._writer is None:
            raise ConnectionError("not connected to the game server")
        cmd = cmd.replace("\r", " ").replace("\n", " ")
        self._writer.write((cmd + "\r\n").encode("utf-8"))

    async def send(self, cmd):
        async with self._lock:
            self._write(cmd)
            await self._writer.drain()

    async def run_command(self, cmd, timeout=3.0, quiet=False):
        """Send a command and return the (un-timestamped) output lines it produced."""
        async with self._lock:
            self._capture, self._quiet, self._capture_last = [], quiet, 0.0
            try:
                self._write(cmd)
                await self._writer.drain()
                start = time.monotonic()
                while time.monotonic() - start < timeout:
                    await asyncio.sleep(0.1)
                    if self._capture and time.monotonic() - self._capture_last > 0.6:
                        break
                return list(self._capture)
            finally:
                self._capture, self._quiet = None, False


# --------------------------------------------------------------------------- world: startup watch, backups, repair
import fcntl
import glob
import hashlib
import io
import json
import tarfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
UPD_DIR = os.path.join(APP_DIR, "updates")

GAME_BINARY = b"7DaysToDieServer.x86_64"
LOGLINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+[\d.]+\s+([A-Z]{3})\s?(.*)$")
REGION_NAME_RE = re.compile(r"^r\.-?\d+\.-?\d+\.7rg$")
REGION_ERR_RE = re.compile(r"Incorrect region file header!?\s*(\S+\.7rg)")
INIT_KICK_RE = re.compile(r"Kicking player \(Server is still initializing\)")
LEFTOVER_RE = re.compile(r"^error_backup_.*|.*\.bak$")
BACKUP_RE = re.compile(r"^world-(\d{8}-\d{6})(?:-([a-z-]+))?\.tar\.gz$")
LP_LINE_RE = re.compile(r"^\s*\d+\. id=(\d+), (.*?), pos=\((.*?)\), rot=\(.*?\), (.*)$")
PRIVATE_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def ts_to_epoch(ts):
    try:
        return time.mktime(time.strptime(ts, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return time.time()


def ago(seconds):
    seconds = int(max(seconds, 0))
    if seconds < 90:
        return "%ds" % seconds
    if seconds < 5400:
        return "%dm" % (seconds // 60)
    if seconds < 172800:
        return "%dh %dm" % (seconds // 3600, seconds % 3600 // 60)
    return "%dd %dh" % (seconds // 86400, seconds % 86400 // 3600)


# ---- game process / files

def game_pids():
    pids = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == str(os.getpid()):
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                if GAME_BINARY in f.read().split(b"\0")[0]:
                    pids.append(int(pid))
        except OSError:
            pass
    return pids


def game_process_running():
    """True if the 7 Days to Die server process runs (here, or in the game's own container)."""
    if GAME:
        return GAME.running
    return bool(game_pids())


def game_user_ids(cfg):
    try:
        pw = pwd.getpwnam(cfg.game_user or "root")
        return pw.pw_uid, pw.pw_gid, pw.pw_dir
    except KeyError:
        return 0, 0, "/root"


def chown_tree(cfg, path):
    """Give restored files the owner of the folder they're in (the game's user)."""
    if os.geteuid() != 0:
        return
    try:
        st = os.stat(os.path.dirname(path.rstrip("/")))
        uid, gid = st.st_uid, st.st_gid
    except OSError:
        uid, gid, _ = game_user_ids(cfg)
    for root, dirs, files in os.walk(path):
        for n in [root] + [os.path.join(root, x) for x in dirs + files]:
            try:
                os.lchown(n, uid, gid)
            except OSError:
                pass


def find_server_config(cfg):
    if GAME:
        return GAME.get("config")
    for p in (cfg.server_config_file, os.path.join(cfg.server_dir, "serverconfig.xml") if cfg.server_dir else ""):
        if p and os.path.isfile(p):
            return p
    return None


def xml_props(path):
    """All <property name=".." value=".."/> of serverconfig.xml (commented-out ones skipped)."""
    if GAME:
        return GAME.get("props", {})
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
    except OSError:
        return {}
    return {m.group(1): m.group(2) for m in re.finditer(r'<property\s+name="([^"]+)"\s+value="([^"]*)"', text)}


def find_save_dir(cfg, hint=None):
    """The folder of the world save (…/Saves/<World>/<GameName>), which holds Region/."""
    if GAME:
        return GAME.get("save")
    if cfg.save_dir:
        return cfg.save_dir
    if hint:
        d = os.path.dirname(os.path.dirname(hint))
        if os.path.isdir(os.path.join(d, "Region")):
            return d
    props = xml_props(find_server_config(cfg))
    name = props.get("GameName") or "MyGame"
    world = props.get("GameWorld") or ""
    bases = []

    def absolute(p):
        return p if os.path.isabs(p) else os.path.join(cfg.server_dir or "/", p)
    if props.get("SaveGameFolder"):
        bases.append(absolute(props["SaveGameFolder"]))
    if props.get("UserDataFolder"):
        bases.append(os.path.join(absolute(props["UserDataFolder"]), "Saves"))
    homes = [game_user_ids(cfg)[2]]
    for owned in (find_server_config(cfg), cfg.server_dir):
        try:
            homes.append(pwd.getpwuid(os.stat(owned).st_uid).pw_dir)
        except (TypeError, OSError, KeyError):
            pass
    for h in dict.fromkeys(homes):
        bases.append(os.path.join(h, ".local", "share", "7DaysToDie", "Saves"))
    for b in bases:
        if world and world.upper() != "RWG" and os.path.isdir(os.path.join(b, world, name, "Region")):
            return os.path.join(b, world, name)
        found = [d for d in glob.glob(os.path.join(glob.escape(b), "*", glob.escape(name)))
                 if os.path.isdir(os.path.join(d, "Region"))]
        if found:
            return max(found, key=os.path.getmtime)
    return None


def find_log_file(cfg):
    if cfg.log_file:
        return cfg.log_file
    for pid in game_pids():
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                args = [a.decode(errors="replace") for a in f.read().split(b"\0")]
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            continue
        for i, a in enumerate(args):
            if a == "-logfile" and i + 1 < len(args):
                return args[i + 1] if os.path.isabs(args[i + 1]) else os.path.join(cwd, args[i + 1])
    if cfg.server_dir:
        logs = glob.glob(os.path.join(glob.escape(cfg.server_dir), "output_log*.txt"))
        if logs:
            return max(logs, key=os.path.getmtime)
    return None


# ---- damaged world files

def region_problem(path):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:
        return "can't be read"
    if size == 0:
        return "empty"
    if not head.startswith(b"7rg"):
        return "damaged header"
    return None


def scan_save(save_dir, reported=()):
    """-> ({file: why}, [leftover files]) for the world's Region folder."""
    region = os.path.join(save_dir, "Region")
    damaged, leftovers = {}, []
    try:
        names = sorted(os.listdir(region))
    except OSError:
        return damaged, leftovers
    for f in names:
        p = os.path.join(region, f)
        if not os.path.isfile(p):
            continue
        if REGION_NAME_RE.match(f):
            why = region_problem(p)
            if why:
                damaged[f] = why
        elif LEFTOVER_RE.match(f):
            leftovers.append(f)
    for path in reported:
        f = os.path.basename(path)
        if f not in damaged and os.path.exists(os.path.join(region, f)):
            damaged[f] = "the game said it's damaged"
    return damaged, leftovers


class RepairLock:
    """One repair/restore at a time, also between the bot and `7dtd repair` in a shell."""

    def __init__(self):
        self.f = None

    def acquire(self):
        os.makedirs(UPD_DIR, exist_ok=True)
        self.f = open(os.path.join(UPD_DIR, ".world-lock"), "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def release(self):
        if self.f:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
            self.f = None


# ---- backups

def backup_folder(cfg):
    if GAME:
        return GAME.get("backup_folder", "")
    return cfg.backup_dir or os.path.join(APP_DIR, "world-backups")


def list_backups(cfg):
    """Newest first: [{'path','name','time','size','tag','damaged'}]"""
    if GAME:
        return list(GAME.get("backups", []))
    folder = backup_folder(cfg)
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        m = BACKUP_RE.match(n)
        if not m:
            continue
        p = os.path.join(folder, n)
        info = {}
        try:
            with open(p + ".json", encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            pass
        try:
            size = os.path.getsize(p)
        except OSError:
            continue
        out.append({"path": p, "name": n, "time": ts_to_epoch(time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.strptime(m.group(1), "%Y%m%d-%H%M%S"))),
            "size": size, "tag": m.group(2) or "", "damaged": info.get("damaged", []),
            "keep": bool(info.get("keep")), "checked": "damaged" in info})
    return sorted(out, key=lambda b: b["name"][7:22], reverse=True)


async def make_backup(cfg, save_dir, tag="", prune=True):
    """tar.gz of the whole save folder. -> backup dict"""
    if GAME:
        return await GAME.call("backup", tag=tag, prune=prune)
    folder = backup_folder(cfg)
    os.makedirs(folder, exist_ok=True)
    damaged, _ = scan_save(save_dir)
    name = "world-%s%s.tar.gz" % (time.strftime("%Y%m%d-%H%M%S"), "-" + tag if tag else "")
    final = os.path.join(folder, name)
    tmp = os.path.join(folder, "." + name + ".part")
    parent, base = os.path.split(save_dir.rstrip("/"))
    args = ["tar", "-C", parent, "-I", "gzip -1", "-cf", tmp, base]
    if shutil.which("ionice"):
        args = ["ionice", "-c3"] + args
    if shutil.which("nice"):
        args = ["nice", "-n", "10"] + args
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    # tar exits 1 when a file changed while it was read (the game saving): the archive is still usable
    if proc.returncode not in (0, 1) or not os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("tar failed: %s" % err.decode(errors="replace").strip()[-300:])
    os.replace(tmp, final)
    with open(final + ".json", "w", encoding="utf-8") as f:
        json.dump({"save_dir": save_dir, "damaged": sorted(damaged), "made": time.time()}, f)
    if prune:
        prune_backups(cfg)
    return {"path": final, "name": name, "size": os.path.getsize(final), "damaged": sorted(damaged),
            "time": time.time(), "tag": tag}


async def keep_backup(backup, keep):
    if GAME:
        await GAME.call("keep", name=backup["name"], keep=bool(keep))
    else:
        set_backup_keep(backup, keep)


def set_backup_keep(backup, keep):
    """Mark a backup as one to keep forever (a known-good world), or not."""
    p = backup["path"] + ".json"
    try:
        with open(p, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        info = {}
    info["keep"] = bool(keep)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(p + ".tmp", p)


def backup_label(b):
    """Short one-line description for lists and menus."""
    return "%s%s · %s ago · %s%s · %s" % (
        "\U0001F4CC " if b.get("keep") else "", time.strftime("%d %b %H:%M", time.localtime(b["time"])),
        ago(time.time() - b["time"]), human_size(b["size"]), " · " + b["tag"] if b["tag"] else "",
        "\u26A0 %d damaged" % len(b["damaged"]) if b["damaged"] else "\u2705 clean" if b.get("checked", True) else "?")


def prune_backups(cfg):
    """Keep the newest BACKUP_KEEP, plus one per day for a week, plus the newest 3 safety backups,
    plus every backup marked to keep."""
    items = [b for b in list_backups(cfg) if not b.get("keep")]
    plain = [b for b in items if not b["tag"]]
    safety = [b for b in items if b["tag"]]
    keep = {b["path"] for b in plain[:max(cfg.backup_keep, 1)]}
    days = set()
    for b in plain:
        day = time.strftime("%Y%m%d", time.localtime(b["time"]))
        if day not in days and len(days) < 7:
            days.add(day)
            keep.add(b["path"])
    keep |= {b["path"] for b in safety[:3]}
    for b in items:
        if b["path"] not in keep:
            for p in (b["path"], b["path"] + ".json"):
                try:
                    os.remove(p)
                except OSError:
                    pass


def file_hash(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def restore_plan(cfg, names, save_dir=None, backups=None):
    """For each damaged region file: the newest backup with a healthy copy (or None).
    backups: only look in these (default: all, newest first).
    A copy identical to the damaged file is skipped (damage deeper than the header looks healthy otherwise)."""
    plan = {n: None for n in names}
    wanted = set(names)
    current = {n: file_hash(os.path.join(save_dir, "Region", n)) for n in names} if save_dir else {}
    for b in (list_backups(cfg) if backups is None else backups):
        if not wanted:
            break
        todo = wanted - set(b["damaged"])
        if not todo:
            continue
        try:
            with tarfile.open(b["path"], "r:gz") as t:
                for m in t:
                    base = os.path.basename(m.name)
                    if base in todo and m.isfile() and m.name.split("/")[-2:-1] == ["Region"] and m.size > 0:
                        f = t.extractfile(m)
                        data = f.read() if f else b""
                        if data.startswith(b"7rg") and hashlib.sha256(data).hexdigest() != current.get(base):
                            plan[base] = b
                            todo.discard(base)
                            wanted.discard(base)
        except (OSError, tarfile.TarError, EOFError):
            log.warning("Backup %s can't be read", b["name"])
    return plan


def restore_region_files(save_dir, plan):
    """Write the healthy copies from `plan` ({name: backup}) into the Region folder."""
    region = os.path.join(save_dir, "Region")
    by_backup = collections.defaultdict(set)
    for name, b in plan.items():
        if b:
            by_backup[b["path"]].add(name)
    done = []
    for path, names in by_backup.items():
        with tarfile.open(path, "r:gz") as t:
            for m in t:
                base = os.path.basename(m.name)
                if base in names and m.isfile() and m.name.split("/")[-2:-1] == ["Region"]:
                    tmp = os.path.join(region, "." + base + ".restore")
                    with t.extractfile(m) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(tmp, os.path.join(region, base))
                    names.discard(base)
                    done.append(base)
    return done


def move_aside(cfg, save_dir, names):
    """Move damaged/leftover files out of the world (kept in the backup folder, never deleted)."""
    if not names:
        return None
    dst = os.path.join(backup_folder(cfg), "damaged-files", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(dst, exist_ok=True)
    for n in names:
        try:
            shutil.move(os.path.join(save_dir, "Region", n), os.path.join(dst, n))
        except OSError:
            log.warning("Could not move %s", n, exc_info=True)
    return dst


async def restore_full(cfg, save_dir, backup):
    """Replace the whole save folder with the one in `backup`."""
    parent = os.path.dirname(save_dir.rstrip("/"))
    tmpd = os.path.join(parent, ".7dtd-restore-%d" % int(time.time()))
    os.makedirs(tmpd)
    try:
        proc = await asyncio.create_subprocess_exec("tar", "-xzf", backup["path"], "-C", tmpd,
                                                    stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError("tar failed: %s" % err.decode(errors="replace").strip()[-300:])
        tops = os.listdir(tmpd)
        if len(tops) != 1 or not os.path.isdir(os.path.join(tmpd, tops[0], "Region")):
            raise RuntimeError("that backup doesn't contain a world folder")
        old = save_dir.rstrip("/") + ".old-%d" % int(time.time())
        os.rename(save_dir, old)
        os.rename(os.path.join(tmpd, tops[0]), save_dir)
        chown_tree(cfg, save_dir)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def split_file(path, part_size):
    """Yield (index, bytes) chunks of a file."""
    with open(path, "rb") as f:
        i = 0
        while True:
            data = f.read(part_size)
            if not data:
                return
            i += 1
            yield i, data


# ---- watching the game log: starting / ready / stuck

class StartupWatch:
    """Reads game log lines and works out whether the server is starting, ready or stuck."""

    def __init__(self, on_event=None):
        self.on_event = on_event or (lambda kind, info, live: None)
        self.state = "unknown"      # unknown, starting, ready, stuck, offline
        self.runs = 0
        self.started_at = None
        self.ready_at = None
        self.region_errors = []
        self.init_kicks = 0
        self.errors = collections.deque(maxlen=40)
        self.slow_warned = False

    def _emit(self, kind, info, live):
        try:
            self.on_event(kind, info, live)
        except Exception:
            log.exception("watch event failed")

    def feed(self, line, live=True):
        m = LOGLINE_RE.match(line)
        msg = m.group(3).strip() if m else line.strip()
        when = ts_to_epoch(m.group(1)) if m else time.time()
        if m and msg == "StartGame":
            self.state, self.runs, self.started_at, self.ready_at = "starting", self.runs + 1, when, None
            self.region_errors, self.init_kicks, self.slow_warned = [], 0, False
            self.errors.clear()
            self._emit("starting", {}, live)
            return
        if m and msg.startswith("StartGame done"):
            if self.state in ("starting", "unknown"):
                self.state, self.ready_at = "ready", when
                self._emit("ready", {"took": when - (self.started_at or when)}, live)
            return
        if (m and m.group(2) in ("ERR", "EXC")) or msg.startswith("Exception"):
            self.errors.append(line.strip()[:400])
        r = REGION_ERR_RE.search(line)
        if r:
            if r.group(1) not in self.region_errors:
                self.region_errors.append(r.group(1))
                if self.state in ("starting", "unknown", "stuck"):
                    self.state = "stuck"
                    self._emit("stuck", {"why": "region", "files": list(self.region_errors)}, live)
            return
        if INIT_KICK_RE.search(line):
            self.init_kicks += 1
            if self.state == "starting" and when - (self.started_at or when) > 300:
                self.state = "stuck"
                self._emit("stuck", {"why": "kicks"}, live)

    def check_slow(self, minutes):
        if self.state == "starting" and not self.slow_warned and self.started_at \
                and time.time() - self.started_at > minutes * 60:
            self.slow_warned = True
            self._emit("slow", {"minutes": int((time.time() - self.started_at) // 60)}, True)


class GameLog:
    """Follows the game's log file (also across restarts, which start a new file)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.path = None
        self.ident = None
        self.pos = 0
        self.partial = b""
        self.head = b""
        self._found_at = 0.0

    def read_new(self):
        """-> (lines, replay). replay=True when a file is read from the start for the first time."""
        if self.path is None or time.monotonic() - self._found_at > 15:
            self.path, self._found_at = find_log_file(self.cfg), time.monotonic()
        if not self.path:
            return [], False
        try:
            st = os.stat(self.path)
        except OSError:
            return [], False
        replay = False
        ident = (self.path, st.st_ino)
        try:
            with open(self.path, "rb") as f:
                head = f.read(64)          # a rewritten file (same name, same inode) starts differently
        except OSError:
            return [], False
        if ident != self.ident or st.st_size < self.pos or (self.pos and head != self.head[:len(head)]):
            replay = self.ident is None        # first file we see: catch up quietly
            self.ident, self.pos, self.partial = ident, 0, b""
        self.head = head
        if st.st_size == self.pos:
            return [], replay
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(64 * 1024 * 1024 if replay else 4 * 1024 * 1024)
        self.pos += len(data)
        data = self.partial + data
        lines = data.split(b"\n")
        self.partial = lines.pop()
        return [l.decode("utf-8", "replace").rstrip("\r") for l in lines], replay


# ---- stopping / starting the game (shared by the bot and the `7dtd` shell command)

def game_unit(cfg):
    m = re.match(r"^\s*systemctl\s+start\s+(\S+)\s*$", cfg.start_cmd or "")
    return m.group(1) if m else None


async def telnet_oneshot(cfg, commands, wait=5):
    """Send console commands without the bot (used by the shell command)."""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(cfg.telnet_host, cfg.telnet_port), 5)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        await asyncio.sleep(1)
        if cfg.telnet_password:
            w.write((cfg.telnet_password + "\r\n").encode())
            await asyncio.sleep(1)
        for c in commands:
            w.write((c + "\r\n").encode())
            await w.drain()
            await asyncio.sleep(wait)
        return True
    except OSError:
        return False
    finally:
        w.close()


class GameControl:
    def __init__(self, cfg, telnet=None):
        self.cfg = cfg
        self.telnet = telnet

    async def wait_gone(self, seconds):
        for _ in range(seconds):
            if not game_process_running():
                return True
            await asyncio.sleep(1)
        return not game_process_running()

    async def stop(self, save=True):
        """save=True: save + clean shutdown. save=False (stuck start): stop it without letting it save."""
        if not game_process_running():
            return True
        unit = game_unit(self.cfg)
        if save:
            sent = False
            if self.telnet is not None and self.telnet.connected:
                try:
                    await self.telnet.run_command("saveworld", timeout=20)
                    await self.telnet.send("shutdown")
                    sent = True
                except Exception:
                    pass
            elif self.telnet is None:
                sent = await telnet_oneshot(self.cfg, ["saveworld", "shutdown"])
            if sent and await self.wait_gone(120):
                if unit:
                    await run_shell("systemctl stop %s" % unit, timeout=30)
                return True
            if self.cfg.stop_cmd:
                await run_shell(self.cfg.stop_cmd, timeout=240)
            elif unit:
                await run_shell("systemctl stop %s" % unit, timeout=240)
            if await self.wait_gone(30):
                return True
        # hard stop: for a server that is stuck (or ignores the shutdown)
        if unit:
            await run_shell("systemctl kill --signal=SIGKILL %s; systemctl stop %s" % (unit, unit), timeout=60)
        for pid in game_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        return await self.wait_gone(30)

    async def start(self):
        if not self.cfg.start_cmd:
            return 1, "START_CMD isn't set"
        return await run_shell(self.cfg.start_cmd)


async def wait_for_start(watch, runs_before, pump, timeout=1800):
    """After starting the game: -> 'ready' | 'stuck' | 'crashed' | 'timeout'"""
    end = time.monotonic() + timeout
    begun = time.monotonic()
    while time.monotonic() < end:
        await pump()
        if watch.runs > runs_before and watch.state in ("ready", "stuck"):
            return watch.state
        if time.monotonic() - begun > 90 and not game_process_running():
            return "crashed"
        await asyncio.sleep(2)
    return "timeout"


async def repair_world(cfg, ctl, watch, pump, progress, allow_reset=False, only_restorable=False):
    """The all-in-one fix. Returns a dict describing what happened (see repair_embed)."""
    rep = {"save": None, "found": {}, "restored": {}, "reset": [], "leftovers": [], "moved_to": None,
           "safety_backup": None, "result": None, "error": None, "needs_ok": [], "rounds": 0}
    hint = watch.region_errors[0] if watch.region_errors else None
    save = find_save_dir(cfg, hint)
    rep["save"] = save
    if not save:
        rep["error"] = "Couldn't find the world's save folder. Set `SAVE_DIR=` in config.env."
        return rep
    was_running = game_process_running()
    for round_ in range(3):
        rep["rounds"] = round_ + 1
        damaged, leftovers = scan_save(save, watch.region_errors if (round_ or watch.state == "stuck") else ())
        if not damaged and not leftovers:
            if round_ == 0:
                rep["result"] = "clean"
            break
        rep["found"].update(damaged)
        await progress("\U0001F50E Found %d damaged file(s). Looking for good copies in the backups…" % len(damaged))
        plan = await asyncio.get_running_loop().run_in_executor(None, restore_plan, cfg, list(damaged), save)
        missing = [n for n, b in plan.items() if not b]
        if missing and (only_restorable or not allow_reset):
            rep["needs_ok"] = missing
            rep["result"] = "needs_ok"
            return rep
        await progress("\U0001F6D1 Stopping the game server…")
        if not await ctl.stop(save=watch.state == "ready"):
            rep["error"] = "The game server didn't stop, so I didn't touch any files."
            return rep
        if round_ == 0:
            await progress("\U0001F4BE Safety backup of the world as it is now…")
            try:
                rep["safety_backup"] = (await make_backup(cfg, save, "before-repair"))["name"]
            except Exception as ex:
                rep["error"] = "Safety backup failed (%s), so I didn't touch any files." % ex
                return rep
        await progress("\U0001FA79 Fixing %d file(s)…" % len(damaged))
        moved = move_aside(cfg, save, [n for n in damaged] + leftovers)
        rep["moved_to"] = rep["moved_to"] or moved
        done = await asyncio.get_running_loop().run_in_executor(None, restore_region_files, save, plan)
        for n in done:
            rep["restored"][n] = plan[n]["name"]
        rep["reset"] += [n for n in damaged if n not in done]
        rep["leftovers"] += leftovers
        chown_tree(cfg, os.path.join(save, "Region"))
        if not cfg.start_cmd:
            rep["result"] = "not_started"
            return rep
        if not was_running and round_ == 0 and watch.state not in ("stuck",):
            rep["result"] = "fixed_offline"
            return rep
        await progress("▶ Starting the game server and watching it load…")
        runs = watch.runs
        rc, out = await ctl.start()
        if rc != 0:
            rep["error"] = "Start command failed: %s" % out[-300:]
            return rep
        rep["result"] = await wait_for_start(watch, runs, pump)
        if rep["result"] != "stuck" or not watch.region_errors:
            break
    return rep


async def restore_world(cfg, ctl, watch, pump, progress, backup, only_damaged=False, allow_reset=False):
    """Put a backup back: the whole world, or only the damaged map parts (the rest of the world keeps
    everything that happened since the backup). Returns a dict (see restore_summary)."""
    rep = {"mode": "damaged" if only_damaged else "full", "backup": backup, "save": None, "found": {},
           "restored": [], "reset": [], "missing": [], "leftovers": [], "moved_to": None,
           "safety_backup": None, "result": None, "error": None}
    hint = watch.region_errors[0] if watch.region_errors else None
    save = find_save_dir(cfg, hint)
    rep["save"] = save
    if not save:
        rep["error"] = "Couldn't find the world's save folder. Set `SAVE_DIR=` in config.env."
        return rep
    loop = asyncio.get_running_loop()
    plan = {}
    if only_damaged:
        await progress("\U0001F50E Checking the world for damaged map parts…")
        damaged, leftovers = await loop.run_in_executor(None, scan_save, save, watch.region_errors)
        rep["found"], rep["leftovers"] = damaged, leftovers
        if not damaged and not leftovers:
            rep["result"] = "clean"
            return rep
        await progress("\U0001F50E Found %d damaged file(s). Looking for good copies in `%s`…" % (
            len(damaged), backup["name"]))
        plan = await loop.run_in_executor(None, restore_plan, cfg, list(damaged), save, [backup])
        rep["missing"] = [n for n, b in plan.items() if not b]
        if rep["missing"] and not allow_reset:
            rep["result"] = "needs_ok"
            return rep
    was_running = game_process_running()
    await progress("\U0001F6D1 Stopping the game server…")
    if not await ctl.stop(save=watch.state == "ready"):
        rep["error"] = "The game server didn't stop, so I didn't touch any files."
        return rep
    await progress("\U0001F4BE Safety backup of the world as it is now…")
    safety = await make_backup(cfg, save, "before-restore", prune=False)
    rep["safety_backup"] = safety["name"]
    if only_damaged:
        await progress("\U0001F4E6 Putting back the damaged map parts from `%s`…" % backup["name"])
        rep["restored"] = await loop.run_in_executor(None, restore_region_files, save, plan)
        aside = list(rep["leftovers"]) + (list(rep["missing"]) if allow_reset else [])
        rep["reset"] = list(rep["missing"]) if allow_reset else []
        rep["moved_to"] = await loop.run_in_executor(None, move_aside, cfg, save, aside)
        await loop.run_in_executor(None, chown_tree, cfg, os.path.join(save, "Region"))
    else:
        await progress("\U0001F4E6 Putting back the whole world from `%s`…" % backup["name"])
        await restore_full(cfg, save, backup)
    if was_running and cfg.start_cmd:
        await progress("\u25B6 Starting the game server and watching it load…")
        runs = watch.runs
        await ctl.start()
        rep["result"] = await wait_for_start(watch, runs, pump)
    else:
        rep["result"] = "not_started"
    return rep


def restore_summary(rep, N):
    """-> (title, text, colour) for a restore_world() result."""
    b = rep["backup"]
    when = "%s (%s ago)" % (time.strftime("%d %b %H:%M", time.localtime(b["time"])), ago(time.time() - b["time"]))
    if rep.get("error"):
        return "\u26A0\uFE0F Restore stopped", rep["error"], RED
    if rep["result"] == "clean":
        return "\u2705 No damaged map parts found", (
            "Every region file of the world looks healthy, so I didn't change anything.\n"
            "To go back to that backup completely, use `what: whole world`."), GREEN
    if rep["result"] == "needs_ok":
        text = ("The backup from %s has **no good copy** of:\n%s\n\nPick an older backup, or add `allow_reset:True` "
                "to rebuild those areas fresh (anything built there is lost)." % (
                    when, "\n".join("\u2022 `%s`" % n for n in rep["missing"][:15])))
        ok = [n for n in rep["found"] if n not in rep["missing"]]
        if ok:
            text += "\n\nThese would be restored from it: %s" % ", ".join("`%s`" % n for n in ok)
        return "\u270B I need your OK", text, ORANGE
    if rep["mode"] == "full":
        text = "The whole world is back to how it was on **%s**." % when
    else:
        text = "Fixed the damaged map parts with the backup from **%s**. The rest of the world kept everything " \
               "since then." % when
        if rep["restored"]:
            text += "\n**Restored:** %s" % ", ".join("`%s`" % n for n in rep["restored"][:20])
        if rep["reset"]:
            text += "\n**Reset** (rebuilt fresh): %s" % ", ".join("`%s`" % n for n in rep["reset"][:20])
        if rep["leftovers"]:
            text += "\nRemoved %d leftover file(s) the game left behind." % len(rep["leftovers"])
        if rep["moved_to"]:
            text += "\nThe removed files are kept in `%s`." % rep["moved_to"]
    text += "\nSafety backup of the world before this: `%s`" % rep["safety_backup"]
    text += "\n\n" + {
        "ready": "\U0001F7E2 **The server is up.** Players can join.",
        "stuck": "\U0001F534 The server got stuck while loading. Try `/%s repair` or an older backup." % N,
        "crashed": "\U0001F534 The server stopped while loading. Check the console, or try `/%s diagnose`." % N,
        "timeout": "\U0001F7E1 The server is still loading; watch the console.",
        "not_started": "The server was not running, so I left it stopped. Start it with `/%s server start`." % N,
    }.get(rep["result"], "")
    colour = GREEN if rep["result"] in ("ready", "not_started", "timeout") else RED
    return "\u2705 World restored" if colour == GREEN else "\u26A0\uFE0F World restored, but…", text, colour


# ---- player statistics (for the info display)

class Stats:
    def __init__(self, path):
        self.path = path
        self.data = {"players": {}, "peak": 0, "peak_at": 0, "joins": 0, "since": time.time(), "max_day": 0}
        try:
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.online = set()
        self.last_poll = 0.0

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError:
            log.warning("Could not save stats", exc_info=True)

    MAX_SPEED = 45          # m/s; faster than any vehicle = a teleport or respawn, not counted as travel

    def player_key(self, name):
        """Stats key of the player with this name (names come from the game log)."""
        best = None
        for key, p in self.data["players"].items():
            if p.get("name") == name and (best is None or p.get("last", 0) > self.data["players"][best].get("last", 0)):
                best = key
        return best

    def event(self, kind, name, other=None):
        """Something from the game log: a death (other = the killer, for PvP) or a chat message."""
        key = self.player_key(name)
        if key is None:
            return
        p = self.data["players"][key]
        if kind == "chat":
            p["chats"] = p.get("chats", 0) + 1
        elif kind == "death":
            if self.data.get("bloodmoon_now"):
                p["bm_deaths"] = p.get("bm_deaths", 0) + 1
            if other:
                killed_by = p.setdefault("killed_by", {})
                killed_by[other] = killed_by.get(other, 0) + 1
                k = self.player_key(other)
                if k is not None:
                    victims = self.data["players"][k].setdefault("victims", {})
                    victims[name] = victims.get(name, 0) + 1
        # saved with the next player poll (every minute), not on every chat line

    def update(self, lp_lines, day=None, hour=None, bloodmoon=False):
        now = time.time()
        step = now - self.last_poll if self.last_poll and now - self.last_poll < 600 else 0
        self.last_poll = now
        seen = set()
        for line in lp_lines:
            m = LP_LINE_RE.match(line)
            if not m:
                continue
            kv = dict(re.findall(r"(\w+)=([^,]*)", m.group(3)))
            kv = dict(re.findall(r"(\w+)=([^,]*)", m.group(4)))
            key = kv.get("pltfmid") or kv.get("crossid") or m.group(2)
            seen.add(key)
            p = self.data["players"].setdefault(key, {"name": m.group(2), "time": 0, "zombies": 0, "deaths": 0,
                                                      "level": 0, "first": now, "sessions": 0})
            p["name"] = m.group(2)
            p["last"] = now
            try:
                pos = [float(x) for x in m.group(3).split(",")]
            except ValueError:
                pos = None
            if key in self.online:
                p["time"] += step
                if hour is not None and (hour >= 22 or hour < 4):
                    p["night"] = p.get("night", 0) + step
                if bloodmoon:
                    p["bm_time"] = p.get("bm_time", 0) + step
                old = p.get("pos")
                if pos and old and step:
                    moved = math.dist(pos, old)
                    if moved / step < self.MAX_SPEED:
                        p["dist"] = p.get("dist", 0) + moved
                p["longest"] = max(p.get("longest", 0), now - p.get("session_start", now))
            else:
                p["sessions"] += 1
                p["session_start"] = now
                self.data["joins"] += 1
            if pos and len(pos) == 3:
                p["pos"] = pos
                p["max_y"] = max(p.get("max_y", pos[1]), pos[1])
                p["min_y"] = min(p.get("min_y", pos[1]), pos[1])
            for k, field in (("zombies", "zombies"), ("deaths", "deaths"), ("level", "level"),
                             ("players", "pvp"), ("score", "score")):
                try:
                    p[field] = max(p.get(field, 0), int(kv.get(k, 0)))
                except ValueError:
                    pass
        self.online = seen
        self.data["bloodmoon_now"] = bool(bloodmoon)
        if len(seen) > self.data["peak"]:
            self.data["peak"], self.data["peak_at"] = len(seen), now
        if day and day > self.data.get("max_day", 0):
            self.data["max_day"] = day
        self.save()
        return len(seen)

    def top(self, key, n=3):
        ps = [p for p in self.data["players"].values() if p.get(key)]
        return sorted(ps, key=lambda p: p[key], reverse=True)[:n]


ZOMBIE_SPEED = {"0": "walk", "1": "jog", "2": "run", "3": "sprint", "4": "go nightmare-fast"}
DROP_ON_DEATH = {"0": "keep everything", "1": "drop everything", "2": "drop your toolbelt",
                 "3": "drop your backpack", "4": "lose everything (deleted!)"}
PVP_MODE = {"0": "no player killing", "1": "only allies can hurt each other", "2": "only strangers can hurt each other",
            "3": "everyone can kill everyone"}


def server_facts(props, stats):
    f = []
    p = props.get
    if p("BloodMoonFrequency"):
        f.append("\U0001F315 Blood moon hordes come every **%s** days here." % p("BloodMoonFrequency"))
    if p("ZombieMoveNight") in ZOMBIE_SPEED:
        f.append("\U0001F319 At night zombies **%s**. By day they **%s**." % (
            ZOMBIE_SPEED[p("ZombieMoveNight")], ZOMBIE_SPEED.get(p("ZombieMove"), "move")))
    if p("DropOnDeath") in DROP_ON_DEATH:
        f.append("\U0001F480 When you die you **%s**." % DROP_ON_DEATH[p("DropOnDeath")])
    if p("LootRespawnDays"):
        f.append("\U0001F4E6 Loot respawns every **%s** days." % p("LootRespawnDays"))
    if p("DayNightLength"):
        f.append("⏱ One in-game day lasts **%s real minutes**." % p("DayNightLength"))
    if p("AirDropFrequency") and p("AirDropFrequency") != "0":
        f.append("\U0001FA82 Supply drops arrive every **%s** in-game hours." % p("AirDropFrequency"))
    if p("PlayerKillingMode") in PVP_MODE:
        f.append("⚔ PvP: **%s**." % PVP_MODE[p("PlayerKillingMode")])
    if p("MaxSpawnedZombies"):
        f.append("\U0001F9DF Up to **%s** zombies can be alive at once." % p("MaxSpawnedZombies"))
    d = stats.data
    for who in stats.top("zombies", 1):
        f.append("\U0001F3C6 Top zombie slayer: **%s** with **%d** kills." % (esc(who["name"]), who["zombies"]))
    for who in stats.top("time", 1):
        f.append("⌛ Most time survived: **%s**, %s on the server." % (esc(who["name"]), ago(who["time"])))
    for who in stats.top("deaths", 1):
        f.append("\U0001FAA6 Most deaths: **%s** (%d). Stay strong." % (esc(who["name"]), who["deaths"]))
    if d.get("peak"):
        f.append("\U0001F4C8 Busiest moment: **%d** players online at once." % d["peak"])
    if d.get("players"):
        f.append("\U0001F465 **%d** different survivors have played here." % len(d["players"]))
    if d.get("max_day"):
        f.append("\U0001F4C5 This world has reached **day %d**." % d["max_day"])
    return f


# ---- Claude: explain what's wrong (optional, needs ANTHROPIC_API_KEY)

DIAGNOSE_SYSTEM = (
    "You help the owner of a 7 Days to Die dedicated server. It runs in a Linux container (LXC) on Proxmox and is "
    "managed through a Discord bot. You get a status report and the newest errors from the game log; IP addresses "
    "and player IDs are removed. Explain in plain language what is wrong and exactly what to do about it. "
    "When one of the bot's commands fixes it, say which: /7dtd repair (finds damaged world region files, restores "
    "them from backups or resets those areas, restarts the server and checks it loads), /7dtd backup restore "
    "(puts back a whole world backup), /7dtd server restart, /7dtd update (game update via SteamCMD). If shell "
    "commands are needed, give the exact commands for the container. If nothing in the evidence points to a "
    "problem, say so. Don't guess beyond the evidence; say what information would settle it. "
    "Write at most 1500 characters in Discord markdown with two short sections: **What's wrong** and **Fix**."
)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}


def redact(text, secrets=()):
    text = PRIVATE_IP_RE.sub("<ip>", text)
    text = re.sub(r"\b(Steam|EOS|XBL|PSN)_[0-9A-Za-z]+", r"\1_<id>", text)
    text = re.sub(r"\b[0-9a-f]{32}\b", "<id>", text)
    for s in secrets:
        if s and len(s) >= 3:
            text = text.replace(s, "<secret>")
    return text


def diagnosis_report(cfg, watch, telnet_up):
    props = xml_props(find_server_config(cfg))
    save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
    lines = ["Server state (from the game log): %s" % watch.state,
             "Game process running: %s" % game_process_running(),
             "Console (telnet) connected: %s" % telnet_up]
    if watch.started_at:
        lines.append("Last start: %s ago" % ago(time.time() - watch.started_at))
    if watch.ready_at:
        lines.append("Finished loading: %s ago" % ago(time.time() - watch.ready_at))
    if watch.init_kicks:
        lines.append("Players kicked with 'Server is still initializing' since that start: %d" % watch.init_kicks)
    if watch.region_errors:
        lines.append("Region files the game reported as damaged: %s" % ", ".join(
            os.path.basename(p) for p in watch.region_errors))
    if save:
        damaged, leftovers = scan_save(save)
        lines.append("Header check of the world's region files: %s" % (
            ", ".join("%s (%s)" % kv for kv in damaged.items()) or "all fine"))
        if leftovers:
            lines.append("Leftover files in Region/: %s" % ", ".join(leftovers))
        du = shutil.disk_usage(save)
        lines.append("Disk: %.1f GB free of %.1f GB" % (du.free / 1e9, du.total / 1e9))
    backups = list_backups(cfg)
    lines.append("World backups: %d%s" % (len(backups), ", newest %s ago" % ago(time.time() - backups[0]["time"])
                                          if backups else ""))
    for k in ("GameWorld", "GameName", "ServerMaxPlayerCount"):
        if props.get(k):
            lines.append("%s: %s" % (k, props[k]))
    lines.append("\nNewest errors from the game log (oldest first):")
    lines += list(watch.errors)[-30:] or ["(none)"]
    return redact("\n".join(lines), (cfg.telnet_password, props.get("ServerPassword", "")))


async def ask_claude(cfg, report, question="", system=None):
    """-> (title, text). Never raises."""
    try:
        import anthropic
    except ImportError:
        return "Claude isn't installed", "Run the installer again (it installs the `anthropic` package)."
    client = anthropic.AsyncAnthropic(api_key=cfg.anthropic_key)
    prompt = "Status report:\n```\n%s\n```" % report
    if question:
        prompt += "\n\nThe owner asks: %s" % question
    kw = dict(model=cfg.claude_model, max_tokens=16000, system=system or DIAGNOSE_SYSTEM, thinking={"type": "adaptive"},
              output_config={"effort": "high"}, messages=[{"role": "user", "content": prompt}])
    try:
        if cfg.claude_model in FALLBACK_MODELS:
            resp = await client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        else:
            resp = await client.messages.create(**kw)
    except anthropic.AuthenticationError:
        return "Claude: API key rejected", "Check `ANTHROPIC_API_KEY` in config.env."
    except anthropic.RateLimitError:
        return "Claude is busy", "Rate limited. Try again in a minute."
    except anthropic.APIStatusError as ex:
        return "Claude error", "The API answered %s: %s" % (ex.status_code, str(ex.message)[:300])
    except anthropic.APIConnectionError:
        return "Can't reach Claude", "No connection to api.anthropic.com from this container."
    finally:
        await client.close()
    if resp.stop_reason == "refusal":
        return "Claude declined", "Claude didn't answer this one. Try `/%s diagnose` with a question." % cfg.command_name
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return "\U0001F916 Claude's diagnosis", text or "(no answer)"


def repair_summary(rep, N):
    """-> (title, text, colour) for a repair_world() result."""
    def files(names, extra=None):
        return "\n".join("• `%s`%s" % (n, extra(n) if extra else "") for n in names[:15]) + (
            "\n• … and %d more" % (len(names) - 15) if len(names) > 15 else "")
    if rep.get("error") and not rep.get("restored") and not rep.get("reset"):
        return "⚠️ Repair stopped", rep["error"], RED
    if rep.get("result") == "clean":
        return "✅ No damaged world files found", (
            "Every region file of the world looks healthy, so I didn't change anything.\n"
            "If the server still misbehaves, try `/%s diagnose`." % N), GREEN
    if rep.get("result") == "needs_ok":
        ok = [n for n in rep["found"] if n not in rep["needs_ok"]]
        text = ("These damaged files have **no good copy in any backup**:\n%s\n\n"
                "To fix them I have to **reset those areas** of the map: they're rebuilt fresh, and anything "
                "built there is lost. The rest of the world stays as it is, and I make a full safety backup first.\n\n"
                "Run `/%s repair allow_reset:True` to go ahead." % (files(rep["needs_ok"]), N))
        if ok:
            text += "\n\nThese will be restored from backups: %s" % ", ".join("`%s`" % n for n in ok)
        return "✋ I need your OK", text, ORANGE
    parts = []
    if rep.get("restored"):
        parts.append("**Restored from backup** (nothing lost there):\n" + files(
            list(rep["restored"]), lambda n: " ← %s" % rep["restored"][n].replace("world-", "").replace(".tar.gz", "")))
    if rep.get("reset"):
        parts.append("**Reset** (rebuilt fresh, buildings there are gone):\n" + files(rep["reset"]))
    if rep.get("leftovers"):
        parts.append("Removed %d leftover file(s) the game left behind." % len(rep["leftovers"]))
    if rep.get("moved_to"):
        parts.append("The damaged files are kept in `%s`." % rep["moved_to"])
    if rep.get("safety_backup"):
        parts.append("\U0001F4BE Safety backup first: `%s`" % rep["safety_backup"])
    result = rep.get("result")
    end = {
        "ready": ("\U0001F7E2 **The server is up and players can join.**", GREEN, "✅ World repaired"),
        "stuck": ("\U0001F534 **The server is still stuck.** Try `/%s diagnose`." % N, RED, "⚠️ Repaired, but still stuck"),
        "crashed": ("\U0001F534 **The server stopped while loading.** Try `/%s diagnose`." % N, RED, "⚠️ Server stopped"),
        "timeout": ("\U0001F7E1 The server is still loading after 30 minutes. Keep an eye on the console.", YELLOW,
                    "\U0001F7E1 Repaired, still loading"),
        "fixed_offline": ("The server was off. Start it with `/%s server start`." % N, GREEN, "✅ World repaired"),
        "not_started": ("Start the server yourself (starting from Discord isn't set up).", GREEN, "✅ World repaired"),
    }.get(result, (rep.get("error") or "", RED, "⚠️ Repair stopped"))
    if rep.get("error"):
        parts.append("⚠️ " + rep["error"])
    parts.append(end[0])
    if rep.get("rounds", 1) > 1:
        parts.append("(took %d rounds: more damaged files showed up while loading)" % rep["rounds"])
    return end[2], "\n\n".join(parts), end[1]


# --------------------------------------------------------------------------- the game in ANOTHER container
# The bot can live in its own container, so it stays online while the game's container is switched off.
# Next to the game runs this same bot.py as a helper (`--agent`), started over SSH with a key that can start
# nothing else. They exchange one JSON message per line. The helper reads the game's log and files, and makes
# backups, repairs and updates there. The game console (telnet) goes through the same SSH connection.
#
# GAME is None when the game runs on this machine (then everything below is skipped).
import base64
import ssl
import urllib.parse
import urllib.request

GAME = None

# settings that belong to the game's machine: the helper has them in its own game.env and tells the bot
GAME_CFG = ("start_cmd", "stop_cmd", "restart_cmd", "update_cmd", "steamcmd", "server_dir", "server_config_file",
            "steam_branch", "backup_keep")
WATCH_FIELDS = ("state", "runs", "started_at", "ready_at", "region_errors", "init_kicks")
READ_SIZE = 1024 * 1024


class GameUnreachable(ConnectionError):
    pass


async def game_shell(cfg, which, timeout=900):
    """Run the configured start/stop/restart/update command, on the machine the game runs on."""
    if GAME:
        return tuple(await GAME.call("shell", which=which, timeout=timeout))
    return await run_shell(getattr(cfg, which + "_cmd"), timeout=timeout)


async def backup_chunks(b, part_size):
    """Yield (index, bytes) parts of a backup file, wherever it is."""
    if not GAME:
        for item in split_file(b["path"], part_size):
            yield item
        return
    i, pos = 0, 0
    while pos < b["size"]:
        data = b""
        while len(data) < part_size and pos < b["size"]:
            piece = base64.b64decode(await GAME.call("read", name=b["name"], pos=pos,
                                                     size=min(READ_SIZE, part_size - len(data))))
            if not piece:
                raise RuntimeError("the backup file ended early")
            data += piece
            pos += len(piece)
        i += 1
        yield i, data


# ---- the helper, next to the game

class Agent:
    def __init__(self, cfg):
        self.cfg = cfg
        self.since = time.time()
        self.watch = StartupWatch(self.on_event)
        self.gamelog = GameLog(cfg)
        self.jobs = set()
        self.gone = False
        self._write_lock = asyncio.Lock()
        self._sent_watch = None

    async def send(self, msg):
        if self.gone:
            return
        data = (json.dumps(msg) + "\n").encode()

        def write():
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        async with self._write_lock:
            try:
                await asyncio.get_running_loop().run_in_executor(None, write)
            except (OSError, ValueError):
                self.gone = True         # the bot is gone; running jobs still finish

    def on_event(self, kind, info, live):
        if live:
            self._events.append((kind, info))

    async def run(self):
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=4 * 1024 * 1024)
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
        try:
            hello = json.loads(await asyncio.wait_for(reader.readline(), 30))
            self.since = float(hello.get("since") or time.time())
        except (ValueError, AttributeError, asyncio.TimeoutError):
            print("This is the helper of the 7 Days to Die Discord bot; it only talks to the bot.", file=sys.stderr)
            return 1
        await self.send({"hello": BOT_VERSION})
        loops = [loop.create_task(self.log_loop()), loop.create_task(self.snap_loop())]
        while True:
            try:
                raw = await reader.readline()
            except (OSError, ValueError):
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            job = loop.create_task(self.handle(msg))
            self.jobs.add(job)
            job.add_done_callback(self.jobs.discard)
        self.gone = True
        for t in loops:
            t.cancel()
        if self.jobs:                    # never stop halfway a repair, restore or update
            await asyncio.wait(set(self.jobs))
        return 0

    async def log_loop(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                self._events = []
                lines, _ = await loop.run_in_executor(None, self.gamelog.read_new)
                for line in lines:
                    m = LOGLINE_RE.match(line)
                    # news = written since the bot last heard from us
                    self.watch.feed(line, live=ts_to_epoch(m.group(1)) >= self.since if m else False)
                if self.watch.state not in ("offline", "unknown") and not game_process_running():
                    self.watch.state = "offline"
                now = self.watch_state()
                if now != self._sent_watch:
                    self._sent_watch = now
                    await self.send({"watch": now})
                for kind, info in self._events:
                    await self.send({"event": kind, "info": info})
            except Exception as ex:
                await self.send({"warn": "reading the game log failed: %r" % ex})
            await asyncio.sleep(2)

    def watch_state(self):
        w = {k: getattr(self.watch, k) for k in WATCH_FIELDS}
        w["region_errors"] = list(w["region_errors"])
        w["log"] = self.gamelog.path
        return w

    def snapshot(self):
        cfg = self.cfg
        path = find_server_config(cfg)
        save = find_save_dir(cfg, self.watch.region_errors[0] if self.watch.region_errors else None)
        snap = {"running": game_process_running(), "config": path, "props": xml_props(path), "save": save,
                "backups": list_backups(cfg), "backup_folder": backup_folder(cfg),
                "cfg": {k: getattr(cfg, k) for k in GAME_CFG}}
        try:
            du = shutil.disk_usage(save or cfg.server_dir or "/")
            snap["disk"] = [du.total, du.free]
        except OSError:
            snap["disk"] = None
        return snap

    async def snap_loop(self):
        last, last_at = None, 0.0
        while True:
            try:
                snap = await asyncio.get_running_loop().run_in_executor(None, self.snapshot)
                key = {k: v for k, v in snap.items() if k != "disk"}
                if key != last or time.monotonic() - last_at > 60:
                    last, last_at = key, time.monotonic()
                    await self.send({"snap": snap})
            except Exception as ex:
                await self.send({"warn": "looking at the game's files failed: %r" % ex})
            await asyncio.sleep(3)

    async def handle(self, msg):
        rid, what, args = msg.get("id"), str(msg.get("do")), msg.get("args") or {}
        try:
            fn = getattr(self, "do_" + what, None)
            if fn is None:
                raise RuntimeError("the helper next to the game doesn't know '%s' (it's v%s)" % (what, BOT_VERSION))

            async def progress(text):
                await self.send({"id": rid, "progress": text})
            result = await fn(progress, **args)
            if what in ("backup", "keep", "repair", "restore", "shell", "steam"):
                await self.send({"snap": await asyncio.get_running_loop().run_in_executor(None, self.snapshot)})
            await self.send({"id": rid, "ok": result})
        except Exception as ex:
            await self.send({"id": rid, "error": str(ex) or repr(ex)})

    async def locked(self, make):
        lock = RepairLock()
        if not lock.acquire():
            raise RuntimeError("a repair, restore, backup or update is already running")
        try:
            return await make()
        finally:
            lock.release()

    def backup_named(self, name):
        b = next((x for x in list_backups(self.cfg) if x["name"] == name), None)
        if not b:
            raise RuntimeError("there is no backup called %s" % name)
        return b

    async def pump(self):
        await asyncio.sleep(0)           # log_loop feeds the watch

    # ---- what the bot may ask for
    async def do_shell(self, progress, which, timeout=900):
        if which not in ("start", "stop", "restart", "update"):
            raise RuntimeError("not allowed")
        cmd = getattr(self.cfg, which + "_cmd")
        if not cmd:
            return 1, "%s_CMD isn't set in %s" % (which.upper(), self.cfg.path)
        return await run_shell(cmd, timeout=min(float(timeout), 3600))

    async def do_backup(self, progress, tag="", prune=True):
        save = find_save_dir(self.cfg)
        if not save:
            raise RuntimeError("couldn't find the world's save folder (SAVE_DIR in %s)" % self.cfg.path)
        if not re.fullmatch(r"[a-z-]{0,30}", tag):
            raise RuntimeError("wrong tag")
        return await self.locked(lambda: make_backup(self.cfg, save, tag, prune))

    async def do_keep(self, progress, name, keep):
        set_backup_keep(self.backup_named(name), keep)

    async def do_read(self, progress, name, pos, size):
        path = self.backup_named(name)["path"]

        def read():
            with open(path, "rb") as f:
                f.seek(int(pos))
                return base64.b64encode(f.read(min(int(size), READ_SIZE))).decode()
        return await asyncio.get_running_loop().run_in_executor(None, read)

    async def do_repair(self, progress, allow_reset=False, only_restorable=False):
        return await self.locked(lambda: repair_world(
            self.cfg, GameControl(self.cfg), self.watch, self.pump, progress, allow_reset, only_restorable))

    async def do_restore(self, progress, name, only_damaged=False, allow_reset=False):
        b = self.backup_named(name)
        return await self.locked(lambda: restore_world(
            self.cfg, GameControl(self.cfg), self.watch, self.pump, progress, b, only_damaged, allow_reset))

    async def do_diagnose(self, progress, telnet_up=None):
        return await asyncio.get_running_loop().run_in_executor(
            None, diagnosis_report, self.cfg, self.watch, telnet_up)

    async def do_manifest(self, progress):
        return read_manifest(self.cfg.server_dir)

    async def do_latest_build(self, progress, branch):
        return await latest_build(self.cfg, self.good_branch(branch))

    @staticmethod
    def good_branch(branch):
        if not re.fullmatch(r"[\w.-]{1,60}", branch or "") or branch.startswith("-"):
            raise RuntimeError("wrong branch name")
        return branch

    async def do_steam(self, progress, branch, force=False):
        loop, last = asyncio.get_running_loop(), [0.0]

        def on_line(line):
            if PROGRESS_RE.search(line) and time.monotonic() - last[0] > 3:
                last[0] = time.monotonic()
                loop.create_task(progress(line))
        return await self.locked(lambda: steam_update(self.cfg, self.good_branch(branch), force, on_line))

    async def do_config_backup(self, progress):
        return backup_server_config(self.cfg)

    async def do_config_restore(self, progress, name):
        path = os.path.join(config_backup_folder(self.cfg), os.path.basename(str(name)))
        return restore_server_config(self.cfg, path)

    async def do_self_update(self, progress, version):
        """Bring this helper to the bot's version. It downloads from its OWN address (UPDATE_URL in game.env)."""
        script = await http_get(self.cfg.update_url + "/install.sh", timeout=120)
        if ('BOT_VERSION = "%s"' % version) not in script or ("__7DTD_" + "BOT_PY__") not in script:
            raise RuntimeError("v%s isn't at the update address" % version)
        os.makedirs(UPD_DIR, exist_ok=True)
        path = os.path.join(UPD_DIR, "install.sh")
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        rc, lines = await stream_process(["/bin/bash", path, "--update"], timeout=900)
        if rc:
            raise RuntimeError("the installer failed: %s" % " / ".join(lines[-3:]))
        return True


# ---- the bot's side

class RemoteGame:
    CACHE = "game-last.json"             # what we last knew, for while the game's container is off

    def __init__(self, cfg, on_watch=None, on_event=None, power=None):
        self.cfg, self.on_watch, self.on_event, self.power = cfg, on_watch, on_event, power
        self.connected = False
        self.version = None
        self.error = ""
        self.host = cfg.game_host
        self.last_heard = time.time() - 5
        self.last_snap = {}
        self.watching = False            # has the helper found the game's log
        self._proc = None
        self._calls = {}
        self._next = 0
        self._tried_update = None
        self._ready = asyncio.Event()
        try:
            with open(os.path.join(APP_DIR, self.CACHE), encoding="utf-8") as f:
                self.last_snap = json.load(f)
            self.apply_cfg()
        except (OSError, ValueError):
            pass

    @property
    def running(self):
        return bool(self.connected and self.last_snap.get("running"))

    @property
    def off(self):
        """The game's container is switched off."""
        return not self.connected and self.power is not None and self.power.is_off("game")

    def get(self, key, default=None):
        value = self.last_snap.get(key)
        return default if value is None else value

    def why(self):
        if self.off:
            return "The 7 Days to Die container is switched off. Start it with `/%s server start`." % self.cfg.command_name
        return "Can't reach the 7 Days to Die container%s." % (" (%s)" % self.error if self.error else "")

    def apply_cfg(self):
        for k, v in self.get("cfg", {}).items():
            if k in GAME_CFG:
                setattr(self.cfg, k, v)

    def ssh_args(self):
        c = self.cfg
        return ["ssh", "-T", "-i", c.game_ssh_key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlias=7dtd-game",
                "-o", "UserKnownHostsFile=%s" % os.path.join(APP_DIR, "game_known_hosts"),
                "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
                "-o", "LogLevel=ERROR", "-o", "ExitOnForwardFailure=no",
                "-L", "127.0.0.1:%d:127.0.0.1:%d" % (c.game_tunnel_port, c.game_telnet_port),
                "%s@%s" % (c.game_ssh_user, self.host), "agent"]

    async def run(self):
        delay, said = 5, None
        while True:
            if self.power is not None and self.power.is_off("game"):
                await asyncio.sleep(3)
                delay = 5
                continue
            begun = time.monotonic()
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                self.error = str(ex) or repr(ex)
            finally:
                self._closed()
            delay = 5 if time.monotonic() - begun > 60 else min(delay * 2, 30)
            if self.error != said:       # say it once, not every 30 seconds for months
                said = self.error
                log.warning("Game container: not connected (%s); I keep trying", self.error or "connection closed")
            await self.find_new_address()
            await asyncio.sleep(delay)

    async def find_new_address(self):
        """The game's container got another IP address (DHCP): ask Proxmox. The host key stays the same."""
        if self.power is None:
            return
        ip = await self.power.address("game", self.host)
        if ip and ip != self.host:
            log.info("The game's container moved from %s to %s", self.host, ip)
            self.host = self.cfg.game_host = ip
            self.cfg.save("GAME_HOST", ip)

    async def _session(self):
        self.error = ""
        proc = self._proc = await asyncio.create_subprocess_exec(
            *self.ssh_args(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=32 * 1024 * 1024)
        errors = asyncio.get_running_loop().create_task(self._read_errors(proc))
        try:
            await self._send({"hello": BOT_VERSION, "since": self.last_heard})
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                self.last_heard = time.time()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                try:
                    self._handle(msg)
                except Exception:
                    log.exception("Message from the game container failed")
            await proc.wait()
            await asyncio.wait_for(errors, 5)
        finally:
            errors.cancel()
            if proc.returncode is None:
                proc.kill()

    async def _read_errors(self, proc):
        while True:
            raw = await proc.stderr.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").strip()
            if line and not line.startswith("channel "):   # "channel 3: open failed" = game console not up (yet)
                self.error = line[:300]

    async def _send(self, msg):
        self._proc.stdin.write((json.dumps(msg) + "\n").encode())
        await self._proc.stdin.drain()

    def _closed(self):
        if self.connected:
            log.info("Game container: disconnected")
        self.connected = False
        self._ready.clear()
        calls, self._calls = self._calls, {}
        for fut, _ in calls.values():
            if not fut.done():
                fut.set_exception(GameUnreachable(
                    "The connection to the 7 Days to Die container was lost. What was running there is still being "
                    "finished; check with `/%s status`." % self.cfg.command_name))

    def _handle(self, msg):
        if "hello" in msg:
            self.version = msg["hello"]
            log.info("Game container: connected (helper v%s)", self.version)
            if self.version != BOT_VERSION and self._tried_update != BOT_VERSION:
                self._tried_update = BOT_VERSION
                asyncio.get_running_loop().create_task(self._update_helper())
        elif "snap" in msg:
            old = self.last_snap
            self.last_snap = msg["snap"]
            self.apply_cfg()
            self.connected = True
            self._ready.set()
            if any(old.get(k) != self.last_snap.get(k) for k in ("props", "backups", "cfg", "save")):
                try:
                    write_small(os.path.join(APP_DIR, self.CACHE), json.dumps(dict(self.last_snap, running=False)))
                    os.chmod(os.path.join(APP_DIR, self.CACHE), 0o600)
                except OSError:
                    pass
        elif "watch" in msg:
            self.watching = bool(msg["watch"].get("log"))
            if self.on_watch:
                self.on_watch(msg["watch"])
        elif "event" in msg:
            if self.on_event:
                self.on_event(msg["event"], msg.get("info") or {}, True)
        elif "warn" in msg:
            log.warning("Game container: %s", msg["warn"])
        elif msg.get("id") in self._calls:
            fut, progress = self._calls[msg["id"]]
            if "progress" in msg:
                if progress:
                    asyncio.get_running_loop().create_task(progress(msg["progress"]))
                return
            del self._calls[msg["id"]]
            if not fut.done():
                if "error" in msg:
                    fut.set_exception(RuntimeError(msg["error"]))
                else:
                    fut.set_result(msg.get("ok"))

    def drop(self):
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()

    async def _update_helper(self):
        try:
            await self.wait_ready(30)
            log.info("Updating the helper next to the game: v%s -> v%s", self.version, BOT_VERSION)
            await self.call("self_update", version=BOT_VERSION)
            self.drop()                  # connect again: that starts the new version
        except Exception as ex:
            log.warning("The helper next to the game stays v%s: %s", self.version, ex)

    async def wait_ready(self, seconds):
        try:
            await asyncio.wait_for(self._ready.wait(), seconds)
            return True
        except asyncio.TimeoutError:
            return False

    async def call(self, what, progress=None, **args):
        if not self.connected:
            raise GameUnreachable(self.why())
        self._next += 1
        rid, fut = self._next, asyncio.get_running_loop().create_future()
        self._calls[rid] = (fut, progress)
        try:
            await self._send({"id": rid, "do": what, "args": args})
        except (OSError, AttributeError):
            self._calls.pop(rid, None)
            raise GameUnreachable(self.why())
        return await fut


# ---- switching the game containers on and off (Proxmox)

class Power:
    """Start and shut down the game containers through Proxmox's API. The token may do that for these containers
    only: no other containers, no settings, no console."""
    POLL = 20

    def __init__(self, cfg):
        self.cfg = cfg
        self.ids = {k: v for k, v in (("game", cfg.game_ct), ("mc", cfg.mc_ct)) if v}
        self.states = {}                 # which -> running | stopped | None (unknown)
        self.error = ""
        # Proxmox signs its own certificate: trust exactly that authority, which the installer copied here.
        # The name isn't checked (we connect by IP address).
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls.check_hostname = False
        self.tls.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0x80000)
        self.tls.load_verify_locations(cfg.pve_ca)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPSHandler(context=self.tls))

    @classmethod
    def make(cls, cfg):
        if not (cfg.pve_host and cfg.pve_token and cfg.pve_node and (cfg.game_ct or cfg.mc_ct)):
            return None
        try:
            return cls(cfg)
        except (OSError, ssl.SSLError) as ex:
            log.warning("Switching containers on/off is not available: %s", ex)
            return None

    def can(self, which):
        return which in self.ids

    def is_off(self, which):
        return self.states.get(which) == "stopped"

    def _request(self, method, which, path, data=None):
        c = self.cfg
        req = urllib.request.Request(
            "https://%s:%d/api2/json/nodes/%s/lxc/%d/%s" % (c.pve_host, c.pve_port, c.pve_node, self.ids[which], path),
            method=method, data=urllib.parse.urlencode(data or {}).encode() if method == "POST" else None,
            headers={"Authorization": "PVEAPIToken=" + c.pve_token})
        with self.opener.open(req, timeout=10) as r:
            return json.load(r).get("data")

    async def request(self, *args):
        return await asyncio.get_running_loop().run_in_executor(None, self._request, *args)

    async def refresh(self, which):
        try:
            state = (await self.request("GET", which, "status/current")).get("status")
            self.error = ""
        except Exception as ex:
            state = None
            if str(ex) != self.error:
                self.error = str(ex)
                log.warning("Proxmox: can't read container %s: %s", self.ids[which], ex)
        self.states[which] = state
        if state == "stopped" and which == "game" and GAME and GAME.connected:
            GAME.drop()                  # don't wait until SSH notices
        return state

    async def run(self):
        while True:
            for which in self.ids:
                await self.refresh(which)
            await asyncio.sleep(self.POLL)

    async def address(self, which, current):
        """The container's IPv4 address, or None. The current one wins when the container still has it."""
        if not self.can(which) or self.states.get(which) != "running":
            return None
        try:
            found = [i["inet"].split("/")[0] for i in await self.request("GET", which, "interfaces") or []
                     if i.get("inet") and i.get("name") != "lo"]
        except Exception:
            return None
        return current if current in found else found[0] if found else None

    async def _wait(self, which, state, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if await self.refresh(which) == state:
                return True
            await asyncio.sleep(2)
        return False

    async def switch_on(self, which):
        """-> error text or None"""
        try:
            await self.request("POST", which, "status/start")
        except Exception as ex:
            return "Proxmox said: %s" % ex
        return None if await self._wait(which, "running", 60) else \
            "Container %d didn't start. Look in Proxmox, under the container's Task History." % self.ids[which]

    async def switch_off(self, which):
        """A clean shutdown: never forced, so nothing is cut off while it saves. -> error text or None"""
        try:
            await self.request("POST", which, "status/shutdown", {"timeout": 300, "forceStop": 0})
        except Exception as ex:
            return "Proxmox said: %s" % ex
        return None if await self._wait(which, "stopped", 310) else \
            "Container %d is still running after 5 minutes. Look at it in Proxmox." % self.ids[which]
# --------------------------------------------------------------------------- look & feel

GREEN, RED, YELLOW, BLURPLE, ORANGE = 0x57F287, 0xED4245, 0xFEE75C, 0x5865F2, 0xF0A030
SLATE, DARK, TEAL = 0x4F545C, 0x2B2D31, 0x1ABC9C
EMBED_TEXT_LIMIT = 3900      # per embed description (Discord max 4096)
MESSAGE_TEXT_LIMIT = 5800    # all embeds in one message together (Discord max 6000)

# Discord "ansi" code block colours
GRAY_, RED_, GREEN_, YELLOW_, BLUE_, PINK_, CYAN_, WHITE_ = "30", "31", "32", "33", "34", "35", "36", "37"
RESET = "\x1b[0m"


def ansi(code, text):
    return "\x1b[%sm%s%s" % (code, text, RESET)


def embed(title=None, text=None, color=BLURPLE, output=None, footer=None):
    """Standard embed. `output` (list of lines) is shown in a code block under the text."""
    desc = text or ""
    if output is not None:
        block = "\n".join(console_safe(l) for l in output) or "(no output)"
        room = EMBED_TEXT_LIMIT - len(desc) - 20
        if len(block) > room:
            block = block[:max(room, 0)] + "\n… (truncated)"
        desc = (desc + "\n" if desc else "") + "```\n%s\n```" % block
    e = discord.Embed(title=title, description=desc or None, color=color)
    if footer:
        e.set_footer(text=footer)
    return e


def ok_embed(title, text=None, **kw):
    return embed("✅ " + title, text, GREEN, **kw)


def err_embed(text, title="Can't do that"):
    return embed("⛔ " + title, text, RED)


def info_embed(title, text=None, **kw):
    return embed(title, text, BLURPLE, **kw)


async def send_embeds(channel, embeds):
    """Send embeds packed into as few messages as Discord allows (10 per message, 6000 chars)."""
    batch, size = [], 0
    for e in embeds:
        n = len(e)
        if batch and (len(batch) == 10 or size + n > MESSAGE_TEXT_LIMIT):
            await channel.send(embeds=batch)
            batch, size = [], 0
        batch.append(e)
        size += n
    if batch:
        await channel.send(embeds=batch)


# --------------------------------------------------------------------------- helpers

BAN_RE = re.compile(r"\b((?:EOS|Steam|XBL|PSN|EGS)_[0-9A-Za-z]+)\b(?:[^(\n]*\(([^)]*)\))?")
ENTITY_RE = re.compile(r"^\s*(\d+)\s*[-:=.]\s*([A-Za-z][\w]*)\s*$")
LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2}:\d{2})\s+[\d.]+\s+([A-Z]{3})\s?(.*)$")
EXEC_RE = re.compile(r"^Executing command '(.*)' by (\w+)")
PLAYER_EVENT_RE = re.compile(r"^Player '(.+?)' (joined the game|left the game|died|killed by '?(.*?)'?)$")

# Creatures offered by /7dtd spawn when the server's own list can't be read
DEFAULT_CREATURES = [
    "animalChicken", "animalRabbit", "animalBoar", "animalStag", "animalWolf", "animalBear",
    "animalZombieDog", "animalZombieVulture", "zombieBoe", "zombieJoe", "zombieArlene",
    "zombieMarlene", "zombieFatHawaiian", "zombieNurse", "zombieScreamer", "zombieSpider",
    "zombieBiker", "zombieUtilityWorker", "zombieDemolition", "zombieWight",
]

SLAP_OBJECTS = [
    "a large trout", "a rotten zombie arm", "a wet sock", "an expired can of chili",
    "a rubber chicken", "a stack of 40 raw iron", "a crumpled duct tape roll",
    "a zombie dog's chew toy", "a cactus", "the entire patch notes", "a soggy boiled-water jar",
    "a traffic cone", "a frozen lemon", "a very confused vulture",
]


def esc(text):
    return discord.utils.escape_markdown(text)


def console_safe(line, limit=400):
    line = line.replace("`", "ˋ")
    return line if len(line) <= limit else line[:limit] + " …"


def chunk_lines(lines, limit=1900):
    chunks, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) + 1 > limit:
            chunks.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def pretty_console_line(line, colors=True):
    """Raw telnet line -> (short readable line, severity 0/1/2)."""
    m = LOG_RE.match(line)
    if not m:  # output of a command
        return ("  " + console_safe(line)), 0
    clock, level, msg = m.groups()
    sev = 2 if level in ("ERR", "EXC") else 1 if level == "WRN" else 0
    c, tag = WHITE_, None
    chat = CHAT_RE.search(msg)
    gmsg = GMSG_RE.search(msg)
    ex = EXEC_RE.match(msg)
    if chat:
        to = chat.group("to")
        tag, c = "chat", GREEN_
        msg = "%s%s: %s" % ("" if to.lower() == "global" else "(%s) " % to, chat.group("name"), chat.group("msg"))
    elif gmsg:
        tag, c, msg = "game", CYAN_, gmsg.group("msg")
    elif ex:
        tag, c, msg = "cmd", PINK_, "%s  (via %s)" % (ex.group(1), ex.group(2))
    msg = console_safe(msg)
    if sev == 2:
        c = RED_
    elif sev == 1:
        c = YELLOW_
    lvl_color = RED_ if sev == 2 else YELLOW_ if sev == 1 else BLUE_
    label = tag or level
    if not colors:
        return "%s %-4s %s" % (clock, label, msg), sev
    return "%s %s %s" % (ansi(GRAY_, clock), ansi(lvl_color, "%-4s" % label), ansi(c, msg) if c != WHITE_ else msg), sev


def game_event(msg):
    """GMSG text -> (kind, pretty text)"""
    m = PLAYER_EVENT_RE.match(msg)
    if m:
        name, what = esc(m.group(1)), m.group(2)
        if what == "joined the game":
            return "join", "\U0001F7E2 **%s** joined the game" % name
        if what == "left the game":
            return "leave", "\U0001F534 **%s** left the game" % name
        if what == "died":
            return "death", "\U0001F480 **%s** died" % name
        return "death", "\U0001F480 **%s** was killed by **%s**" % (name, esc(m.group(3) or "?"))
    low = msg.lower()
    if "died" in low or "killed" in low:
        return "death", "\U0001F480 " + esc(msg)
    return "event", "\U0001F4E2 " + esc(msg)


CHAT_KINDS = {  # kind: (title, colour)
    "chat": (None, BLURPLE),
    "join": (None, GREEN),
    "leave": (None, RED),
    "death": (None, SLATE),
    "event": (None, YELLOW),
}


def parse_player_list(lines):
    """[(entity_id, name), ...] from 'lp' output"""
    return [(m.group("id"), m.group("name")) for m in (PLAYER_RE.match(l) for l in lines) if m]


def parse_players(lines):
    names = [n for _, n in parse_player_list(lines)]
    total = len(names)
    for l in lines:
        m = TOTAL_RE.search(l)
        if m:
            total = int(m.group(1))
    return total, names


def parse_time(lines):
    for l in lines:
        m = TIME_RE.search(l)
        if m:
            return int(m.group(1)), m.group(2)
    return None, None


def quote(text):
    return '"%s"' % " ".join(text.replace('"', "'").split())


async def run_shell(cmd, timeout=900):
    proc = await asyncio.create_subprocess_shell(
        cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return -1, "(timed out after %ss)" % timeout
    text = ANSI_RE.sub("", out.decode("utf-8", "replace")).replace("\r", "\n")
    text = "\n".join(l for l in text.splitlines() if l.strip())
    return proc.returncode, text[-1500:]



# --------------------------------------------------------------------------- game updates (SteamCMD)

APP_ID = "294420"  # 7 Days to Die Dedicated Server
PROGRESS_RE = re.compile(r"Update state \(0x[0-9a-fA-F]+\) ([\w ,]+?), progress: ([\d.]+) \((\d+) / (\d+)\)")
VERSION_RE = re.compile(r"Game version:\s*(.+?)\s*(?:Compatibility|$)")


def read_manifest(server_dir):
    """-> (installed build id or None, installed branch)"""
    try:
        with open(os.path.join(server_dir, "steamapps", "appmanifest_%s.acf" % APP_ID), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None, "public"
    build = re.search(r'"buildid"\s+"(\d+)"', text)
    beta = re.search(r'"BetaKey"\s+"([^"]+)"', text)
    return (build.group(1) if build else None), (beta.group(1) if beta else "public")


def as_game_user(cfg, args):
    """Run SteamCMD as the owner of the game files (never leave root-owned files behind)."""
    user = cfg.game_user or "root"
    if user != "root" and os.geteuid() == 0:
        try:
            home = pwd.getpwnam(user).pw_dir
        except KeyError:
            return list(args)
        return ["runuser", "-u", user, "--", "env", "HOME=" + home] + list(args)
    return list(args)


async def stream_process(args, on_line=None, timeout=3600, keep=60):
    """Run a program, calling on_line for every output line (also '\r' progress lines)."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    lines = collections.deque(maxlen=keep)

    async def pump():
        buf = b""
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for part in parts:
                line = ANSI_RE.sub("", part.decode("utf-8", "replace")).strip()
                if line:
                    lines.append(line)
                    if on_line:
                        on_line(line)
        await proc.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        lines.append("(stopped: took longer than %d minutes)" % (timeout // 60))
        return -1, list(lines)
    return proc.returncode, list(lines)


async def latest_build(cfg, branch):
    """Newest build id Steam offers for this branch (None if unknown)."""
    if GAME:
        return await GAME.call("latest_build", branch=branch)
    args = as_game_user(cfg, [cfg.steamcmd, "+login", "anonymous", "+app_info_update", "1",
                              "+app_info_print", APP_ID, "+quit"])
    _, lines = await stream_process(args, timeout=300, keep=100000)
    text = "\n".join(lines)
    i = text.rfind('"branches"')
    if i < 0:
        return None
    m = re.search(r'"%s"\s*\{[^{}]*?"buildid"\s+"(\d+)"' % re.escape(branch), text[i:])
    return m.group(1) if m else None


async def game_manifest(cfg):
    """-> (installed build id or None, installed branch), wherever the game is"""
    return tuple(await GAME.call("manifest")) if GAME else read_manifest(cfg.server_dir)


async def steam_update(cfg, branch, force, on_line):
    """Let SteamCMD install the newest build. on_line gets its output. -> (exit code, last lines)"""
    if GAME:
        async def progress(line):
            on_line(line)
        return tuple(await GAME.call("steam", progress=progress, branch=branch, force=force))
    args = [cfg.steamcmd, "+force_install_dir", cfg.server_dir, "+login", "anonymous", "+app_update", APP_ID]
    if branch and branch != "public":
        args += ["-beta", branch]
    if force:
        args.append("validate")
    args.append("+quit")
    return await stream_process(as_game_user(cfg, args), on_line, timeout=3600)


def config_backup_folder(cfg):
    return os.path.join(os.path.dirname(os.path.abspath(cfg.path)), "backups")


def backup_server_config(cfg):
    path = cfg.server_config_file
    if not path or not os.path.isfile(path):
        return None
    folder = config_backup_folder(cfg)
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), os.path.basename(path)))
    shutil.copy2(path, dst)
    for old in sorted(os.listdir(folder))[:-15]:  # keep the last 15
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass
    return dst


def restore_server_config(cfg, backup):
    """Steam may replace serverconfig.xml with the default one: put the user's version back."""
    path = cfg.server_config_file
    if not backup:
        return False
    try:
        with open(backup, "rb") as a:
            mine = a.read()
        try:
            with open(path, "rb") as b:
                if b.read() == mine:
                    return False
        except OSError:
            pass
        with open(path, "wb") as b:
            b.write(mine)
        try:
            pw = pwd.getpwnam(cfg.game_user)
            os.chown(path, pw.pw_uid, pw.pw_gid)
        except (KeyError, OSError):
            pass
        return True
    except OSError:
        log.exception("Could not restore %s", path)
        return False


def progress_bar(pct, width=18):
    full = int(round(pct / 100.0 * width))
    return "█" * full + "░" * (width - full)


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%d B" % n if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


# --------------------------------------------------------------------------- bot self-update


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4]) or (0,)


def read_small(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def write_small(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")


def http_get(url, timeout=30):
    """Download a URL (runs in a thread so the bot keeps going)."""
    import urllib.request

    def get():
        req = urllib.request.Request(url, headers={"User-Agent": "7dtd-discord-bot", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8")
    return asyncio.get_running_loop().run_in_executor(None, get)


def changes_since(changelog, current, limit=1000):
    """The changelog sections ('## 2.1.0 ...') for versions newer than `current`."""
    out, keep = [], False
    for line in changelog.splitlines():
        m = re.match(r"#+\s*v?(\d+(?:\.\d+)+)", line)
        if m:
            keep = version_tuple(m.group(1)) > version_tuple(current)
            if keep:
                out.append("**v%s**" % m.group(1))
            continue
        if keep and line.strip():
            out.append(line.rstrip())
    text = "\n".join(out)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


def changelog_embeds(since=""):
    """What's new in this version (and in the ones skipped since `since`), as embeds."""
    versions = re.findall(r"(?m)^## (\d+(?:\.\d+)+)", CHANGELOG)
    if not since:                        # not known: only this version
        since = versions[1] if len(versions) > 1 else "0"
    text = changes_since(CHANGELOG, since, limit=9000)
    if version_tuple(since) >= version_tuple(BOT_VERSION) or not text:
        return []
    first = "**v%s**\n" % BOT_VERSION
    if text.startswith(first) and text.count("\n**v") == 0:
        text = text[len(first):]         # one version: it's in the title already
    out = [embed("\U0001F195 Bot updated to v%s" % BOT_VERSION if i == 0 else None, part, TEAL)
           for i, part in enumerate(chunk_lines(text.split("\n"), EMBED_TEXT_LIMIT))]
    out[-1].set_footer(text="Everything the bot can do: /help")
    return out


# --------------------------------------------------------------------------- shell channel

SHELL_MARK = "__7DTD_SHELL_DONE__"


class ShellSession:
    """One long-lived bash process. Messages are typed into it; output is streamed back."""

    def __init__(self, on_text):
        self._on_text = on_text
        self.proc = None
        self._lock = asyncio.Lock()

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    async def _start(self):
        home = os.path.expanduser("~") or "/"
        env = dict(os.environ)
        env.update(TERM="dumb", NO_COLOR="1", SYSTEMD_COLORS="0", PAGER="cat", SYSTEMD_PAGER="",
                   GIT_PAGER="cat", DEBIAN_FRONTEND="noninteractive", HOME=home)
        self.proc = await asyncio.create_subprocess_exec(
            "/bin/bash", "--noprofile", "--norc",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            cwd=home, env=env, start_new_session=True,
        )
        asyncio.get_running_loop().create_task(self._read(self.proc))
        self._on_text("[new shell on %s: user %s, folder %s]\n" % (os.uname().nodename, getpass.getuser(), home))

    async def _read(self, proc):
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            self._on_text(ANSI_RE.sub("", chunk.decode("utf-8", "replace")).replace("\r\n", "\n"))
        await proc.wait()
        self._on_text("\n[shell closed (exit %s). A new one starts with your next command.]\n" % proc.returncode)

    async def run(self, text):
        async with self._lock:
            if not self.alive:
                await self._start()
            data = text.rstrip("\n") + '\necho "%s $? $PWD"\n' % SHELL_MARK
            self.proc.stdin.write(data.encode("utf-8"))
            await self.proc.stdin.drain()

    def _children(self):
        kids = []
        if not self.alive:
            return kids
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open("/proc/%s/stat" % pid) as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            if ppid == self.proc.pid:
                kids.append(int(pid))
        return kids

    def signal_running(self, sig):
        """Send a signal to whatever command is running (not to the shell itself)."""
        n = 0
        for pid in self._children():
            try:
                os.kill(pid, sig)
                n += 1
            except OSError:
                pass
        return n

    def reset(self):
        if self.alive:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass


# --------------------------------------------------------------------------- discord


class GuildSettings:
    """Channels and admin role of one Discord server other than the home server (the home server's are in
    config.env). Same attribute names and save() as Config, so code can use either."""
    KEYS = {"CONSOLE_CHANNEL_ID": "console_channel", "CHAT_CHANNEL_ID": "chat_channel",
            "INFO_CHANNEL_ID": "info_channel", "INFO_MESSAGE_ID": "info_message", "SHELL_CHANNEL_ID": "shell_channel",
            "BACKUP_CHANNEL_ID": "backup_channel", "CHANGELOG_CHANNEL_ID": "changelog_channel", "ADMIN_ROLE_ID": "admin_role",
            "MC_CONSOLE_CHANNEL_ID": "mc_console_channel", "MC_CHAT_CHANNEL_ID": "mc_chat_channel",
            "MC_INFO_CHANNEL_ID": "mc_info_channel", "MC_INFO_MESSAGE_ID": "mc_info_message",
            "MC_BACKUP_CHANNEL_ID": "mc_backup_channel"}
    FILE = "guilds.json"

    def __init__(self, gid, data, write):
        self.gid, self._write = gid, write
        for attr in self.KEYS.values():
            try:
                setattr(self, attr, int(data.get(attr) or 0))
            except (TypeError, ValueError):
                setattr(self, attr, 0)

    def as_dict(self):
        return {attr: getattr(self, attr) for attr in self.KEYS.values() if getattr(self, attr)}

    def save(self, key, value):
        attr = self.KEYS.get(key)
        if attr is None:
            return
        try:
            setattr(self, attr, int(value or 0))
        except (TypeError, ValueError):
            setattr(self, attr, 0)
        self._write()


class Bridge(discord.Client):
    MAX_BUFFER = 5000

    def __init__(self, cfg):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.cfg = cfg
        self.power = Power.make(cfg)          # switches the game containers on/off through Proxmox, or None
        if GAME:                              # the game runs in another container: its console comes through SSH
            cfg.telnet_host, cfg.telnet_port = "127.0.0.1", cfg.game_tunnel_port
            GAME.power, GAME.on_watch, GAME.on_event = self.power, self.on_game_watch, self.on_watch_event
        self.tree = app_commands.CommandTree(self)
        self.tree.on_error = self.on_command_error
        self.tree.interaction_check = self.check_guild
        self._cache = {}             # key -> (time, value): shared answers so many players don't flood the console
        self._chat_times = {}        # user id -> recent chat message times (spam limit for the chat relay)
        self.telnet = TelnetClient(
            cfg.telnet_host, cfg.telnet_port, cfg.telnet_password, self.on_game_line, self.on_telnet_state
        )
        if GAME:
            self.telnet.tunnel = True
            self.telnet.gate = lambda: GAME.running
        self.shell = ShellSession(self.on_shell_text)
        self.exclude = re.compile(cfg.console_exclude) if cfg.console_exclude else None
        self.console_lines = collections.deque()
        self.chat_events = collections.deque(maxlen=500)   # (kind, text)
        self.notes = collections.deque(maxlen=50)           # embeds for the console channel
        self.shell_buf = ""
        self.shell_last = 0.0
        self.dropped = 0
        self.owner_ids = set(cfg.extra_owners)
        self.shell_out = 0              # channel the running shell command came from
        self._announced = None
        self._warned = set()
        self.guild_settings = {}
        try:
            with open(os.path.join(APP_DIR, GuildSettings.FILE), encoding="utf-8") as f:
                for gid, data in json.load(f).items():
                    self.guild_settings[int(gid)] = GuildSettings(int(gid), data, self.write_guild_settings)
        except (OSError, ValueError, AttributeError):
            pass
        self._players, self._players_at = [], 0.0
        self._creatures = None
        self._cooldowns = {}
        self.updating = False
        self.steam_lock = asyncio.Lock()
        self._notified_build = None
        self.bot_updating = False
        self._notified_bot = None
        self._status_text, self._status_at, self._status_state = "", 0.0, None
        self._status_shown, self._status_recent = None, collections.deque(maxlen=6)
        self.world_init()
        self.mc = Minecraft(self) if cfg.mc_enabled else None

    # ---- lifecycle
    async def setup_hook(self):
        register_commands(self)
        if self.power is not None:
            self.loop.create_task(self.power.run())
        if GAME:
            self.loop.create_task(GAME.run())
        self.loop.create_task(self.telnet.run())
        self.loop.create_task(self.flusher())
        self.loop.create_task(self.status_loop())
        self.loop.create_task(self.command_watchdog())
        self.loop.create_task(self.update_check_loop())
        self.loop.create_task(self.bot_update_loop())
        self.loop.create_task(self.log_loop())
        self.loop.create_task(self.health_loop())
        self.loop.create_task(self.info_loop())
        if self.mc is not None:
            self.mc.start(self.loop)

    async def on_ready(self):
        log.info("Logged in to Discord as %s (id %s), bot version %s", self.user, self.user.id, BOT_VERSION)
        await self.report_self_update()
        try:
            info = await self.application_info()
            if info.team:
                self.owner_ids = {m.id for m in info.team.members} | self.cfg.extra_owners
            elif info.owner:
                self.owner_ids = {info.owner.id} | self.cfg.extra_owners
        except Exception:
            log.warning("Could not read the bot's owner", exc_info=True)
        try:
            await self.post_changelog()
        except Exception:
            log.warning("Could not post the changelog", exc_info=True)
        if not (self.cfg.console_channel or self.cfg.chat_channel):
            log.warning("No channels configured yet: use /%s setup in Discord", self.cfg.command_name)
        for name, cid in (("console", self.cfg.console_channel), ("chat", self.cfg.chat_channel),
                          ("shell", self.cfg.shell_channel)):
            if cid and self.get_channel(cid) is None:
                log.error("%s channel %s not found or the bot cannot see it", name, cid)

    async def on_guild_join(self, guild):
        await self.auto_trust(guild)
        await self.sync_guild(guild)

    OWNED_FILE = "commands-owned.json"

    def owned_commands(self):
        try:
            with open(os.path.join(APP_DIR, self.OWNED_FILE), encoding="utf-8") as f:
                names = set(json.load(f))
        except (OSError, ValueError):
            names = set()
        return names | {self.cfg.command_name}

    def save_owned(self, names):
        try:
            write_small(os.path.join(APP_DIR, self.OWNED_FILE), json.dumps(sorted(names)))
        except OSError:
            log.warning("Could not save the list of our commands", exc_info=True)

    async def sync_guild(self, guild, only_if_missing=False):
        """Add/update OUR commands in this guild without removing any other commands
        (a bulk sync would delete the commands of another program using the same bot).
        A top-level name that another program already uses (e.g. its own /help) is left alone."""
        try:
            existing = await self.http.get_guild_commands(self.application_id, guild.id)
            names = {c.get("name") for c in existing}
            if not hasattr(self, "_global_names"):
                try:
                    self._global_names = {c.get("name") for c in await self.http.get_global_commands(self.application_id)}
                except Exception:
                    self._global_names = set()
            owned = self.owned_commands()
            mine = []
            # outside the allowed servers: nothing at all (or only /lol and /help when no list is set)
            public = set() if self.cfg.allowed_guilds else {self.cfg.help_command, self.cfg.lol_command}
            home = self.is_trusted(guild)
            if not home:     # remove game/bot commands we may have added here before
                for c in list(existing):
                    if c.get("name") in owned and c.get("name") not in public:
                        await self.http.delete_guild_command(self.application_id, guild.id, c["id"])
                        names.discard(c.get("name"))
            for command in self.tree.get_commands():
                if not home and command.name not in public:
                    continue
                if command.name not in owned and (command.name in names or command.name in self._global_names):
                    if (guild.id, command.name) not in self._warned:
                        self._warned.add((guild.id, command.name))
                        log.warning("/%s is already used by another program on this bot: not replacing it", command.name)
                        self.notes.append(embed("\u26A0 /%s is taken" % command.name, (
                            "Another program on this bot already has a `/%s` command, so I left it alone. "
                            "To use mine, give it another name in config.env (`%s=`) and restart the bot.") % (
                            command.name, "HELP_COMMAND" if command.name == self.cfg.help_command else "BOT_COMMAND"),
                            ORANGE))
                    continue
                mine.append(command)
            if only_if_missing and all(c.name in names for c in mine):
                return
            for command in mine:
                await self.http.upsert_guild_command(self.application_id, guild.id, command.to_dict(self.tree))
            if not owned.issuperset(c.name for c in mine):
                self.save_owned(owned | {c.name for c in mine})
            log.info("Slash commands (%s) registered in %s", " ".join("/" + c.name for c in mine), guild.name)
        except Exception:
            log.exception("Could not register slash commands in %s", guild.name)

    async def command_watchdog(self):
        """Register commands at start, then re-add them if something removed them."""
        await self.wait_until_ready()
        self.find_home_guild()
        first = True
        while not self.is_closed():
            for guild in list(self.guilds):
                if first:
                    await self.auto_trust(guild)
                await self.sync_guild(guild, only_if_missing=not first)
            first = False
            await asyncio.sleep(600)

    # ---- permissions
    def is_home(self, guild):
        """Is this the bot's own Discord server? Owners and admins of any OTHER server the bot is in get
        no power over the game server or the container: there only the public commands exist."""
        gid = getattr(guild, "id", guild)
        return bool(gid) and gid == self.cfg.home_guild

    def find_home_guild(self):
        """HOME_GUILD_ID not set yet: it's the server with the bot's channels, or the only server it is in."""
        if self.cfg.home_guild:
            return
        home = None
        c = self.cfg
        for cid in (c.console_channel, c.chat_channel, c.shell_channel, c.info_channel, c.backup_channel,
                    c.mc_console_channel, c.mc_chat_channel, c.mc_info_channel, c.mc_backup_channel):
            channel = self.get_channel(cid) if cid else None
            if channel is not None and getattr(channel, "guild", None):
                home = channel.guild
                break
        if home is None and len(self.guilds) == 1:
            home = self.guilds[0]
        if home is None:
            log.warning("The bot is in %d Discord servers and HOME_GUILD_ID is not set: game and bot commands are "
                        "off until you set HOME_GUILD_ID in config.env", len(self.guilds))
            return
        c.home_guild = home.id
        c.save("HOME_GUILD_ID", home.id)
        log.info("Home Discord server: %s (%s)", home.name, home.id)

    def write_guild_settings(self):
        data = {str(g): s.as_dict() for g, s in self.guild_settings.items() if s.as_dict()}
        try:
            write_small(os.path.join(APP_DIR, GuildSettings.FILE), json.dumps(data, indent=1))
        except OSError:
            log.warning("Could not save the server settings", exc_info=True)

    def gs(self, guild):
        """Settings (channels, admin role) of this Discord server: config.env for the home server."""
        gid = getattr(guild, "id", guild)
        if not gid or self.is_home(gid):
            return self.cfg
        if gid not in self.guild_settings:
            self.guild_settings[gid] = GuildSettings(gid, {}, self.write_guild_settings)
        return self.guild_settings[gid]

    def all_settings(self):
        """Settings of every server where all commands work: the home server first."""
        out = [self.cfg]
        for gid in sorted(self.cfg.allowed_guilds or self.cfg.trusted_guilds):
            if not self.is_home(gid) and self.get_guild(gid) is not None:
                out.append(self.gs(gid))
        return out

    def channels(self, attr, name):
        """This kind of channel (console, chat…) in every server that has one."""
        out, seen = [], set()
        for st in self.all_settings():
            cid = getattr(st, attr, 0)
            if cid and cid not in seen:
                seen.add(cid)
                ch = self.channel(cid, name)
                if ch is not None:
                    out.append(ch)
        return out

    async def auto_trust(self, guild):
        """All commands in a server the bot's owner is a member of; elsewhere only the public ones."""
        if self.cfg.allowed_guilds or self.is_trusted(guild) or not self.owner_ids:
            return
        for uid in self.owner_ids:
            try:
                await guild.fetch_member(uid)
            except discord.HTTPException:
                continue
            self.cfg.trusted_guilds.add(guild.id)
            self.cfg.save("TRUSTED_GUILD_IDS", ",".join(str(g) for g in sorted(self.cfg.trusted_guilds)))
            log.info("All commands on in %s (%s): the bot's owner is a member", guild.name, guild.id)
            return

    def is_trusted(self, guild):
        """The home server, or another server the bot's owner opened up: all commands work there."""
        gid = getattr(guild, "id", guild)
        if self.cfg.allowed_guilds:
            return gid in self.cfg.allowed_guilds
        return self.is_home(gid) or (bool(gid) and gid in self.cfg.trusted_guilds)

    def is_owner(self, user):
        """The bot's owner, or the owner of the bot's home Discord server."""
        if user.id in self.owner_ids:
            return True
        return isinstance(user, discord.Member) and self.is_home(user.guild) and user.guild.owner_id == user.id

    def is_setup_admin(self, user):
        """May set up THIS server's channels and admin role: its owner or an Administrator."""
        if self.is_owner(user):
            return True
        return isinstance(user, discord.Member) and self.is_trusted(user.guild) and (
            user.guild.owner_id == user.id or user.guild_permissions.administrator)

    def is_home_admin(self, user):
        """May change things that affect every server (status line…): Administrator in the home server."""
        return self.is_owner(user) or (isinstance(user, discord.Member) and self.is_home(user.guild)
                                       and user.guild_permissions.administrator)

    def is_admin(self, member):
        if self.is_setup_admin(member):
            return True
        if not isinstance(member, discord.Member) or not self.is_trusted(member.guild):
            return False
        role = self.gs(member.guild).admin_role
        if role:
            return any(r.id == role for r in member.roles)
        return member.guild_permissions.manage_guild

    def can_shell(self, user):
        return self.is_owner(user) or user.id in self.cfg.shell_users

    # ---- game -> discord
    def on_game_line(self, line):
        if not (self.exclude and self.exclude.search(line)):
            if len(self.console_lines) >= self.MAX_BUFFER:
                self.console_lines.popleft()
                self.dropped += 1
            self.console_lines.append(line)
        relay = any(st.chat_channel for st in self.all_settings())
        m = CHAT_RE.search(line)
        if m:
            if m.group("src") == "-non-player-" or m.group("eid") == "-1":
                return  # server messages, including our own relayed Discord chat
            self.stats.event("chat", m.group("name"))
            if not relay or (m.group("to").lower() != "global" and not self.cfg.relay_all_chat):
                return
            tag = "" if m.group("to").lower() == "global" else "*(%s)* " % m.group("to")
            self.chat_events.append(("chat", "%s**%s**: %s" % (tag, esc(m.group("name")), esc(m.group("msg")))))
            return
        m = GMSG_RE.search(line)
        if m:
            d = PLAYER_EVENT_RE.match(m.group("msg"))
            if d and d.group(2) not in ("joined the game", "left the game"):
                self.stats.event("death", d.group(1), d.group(3) or None)
            if relay:
                self.chat_events.append(game_event(m.group("msg")))

    async def on_telnet_state(self, up, reason):
        if up:
            self._creatures = None  # re-read the creature list after a (re)start
        if up == self._announced:
            return
        if up and self.watch_active():
            note = embed("\U0001F50C Console connected", "Connected to the server console.", BLURPLE)
        elif not up and self.watch_active() and self._announced:
            note = embed("\U0001F50C Console disconnected", "The server console closed (server stopping or restarting?).",
                         SLATE, footer=reason)
        elif up:
            note = embed("\U0001F7E2 Server online", "Connected to the 7 Days to Die server console.", GREEN)
        elif self._announced:
            note = embed("\U0001F534 Server offline", "Lost connection to the server console.\nReconnecting automatically…",
                         RED, footer=reason)
        else:
            note = embed("\U0001F534 Server not reachable", "Can't reach the server console. Retrying automatically…",
                         RED, footer=reason)
        self._announced = up
        self.notes.append(note)
        # run in the background: the telnet reader must not wait on this
        asyncio.get_running_loop().create_task(self._safe_presence())

    async def _safe_presence(self):
        try:
            await self.refresh_status()
        except Exception:
            log.debug("presence update failed", exc_info=True)

    def on_shell_text(self, text):
        self.shell_buf = (self.shell_buf + text)[-200000:]
        self.shell_last = time.monotonic()

    def channel(self, cid, name):
        if not cid:
            return None
        ch = self.get_channel(cid)
        if ch is None and (name, cid) not in self._warned:
            self._warned.add((name, cid))
            log.error("Cannot find %s channel %s", name, cid)
        return ch

    async def flusher(self):
        await self.wait_until_ready()
        while not self.is_closed():
            for part in (self.flush_console, self.flush_chat, self.flush_shell):
                try:
                    await part()
                except Exception:
                    log.exception("Failed to post to Discord")
            await asyncio.sleep(1.5)

    async def flush_console(self):
        consoles = self.channels("console_channel", "console")
        embeds = []
        while self.notes:
            embeds.append(self.notes.popleft())
        if self.console_lines:
            raw = list(self.console_lines)
            self.console_lines.clear()
            pretty = [pretty_console_line(l, self.cfg.console_colors) for l in raw]
            chunks, cur, size, sev = [], [], 0, 0
            for text, s in pretty:  # chunk while remembering the worst severity per chunk
                if cur and size + len(text) + 1 > EMBED_TEXT_LIMIT - 20:
                    chunks.append(("\n".join(cur), sev))
                    cur, size, sev = [], 0, 0
                cur.append(text)
                size += len(text) + 1
                sev = max(sev, s)
            if cur:
                chunks.append(("\n".join(cur), sev))
            skipped = sum(c.count("\n") + 1 for c, _ in chunks[:-3]) + self.dropped
            chunks = chunks[-3:]  # at most 3 big embeds per flush
            self.dropped = 0
            if skipped:
                embeds.append(embed(None, "*… %d console lines skipped (too much output)*" % skipped, YELLOW))
            lang = "ansi" if self.cfg.console_colors else ""
            for text, s in chunks:
                embeds.append(discord.Embed(description="```%s\n%s\n```" % (lang, text),
                                            color=RED if s == 2 else ORANGE if s == 1 else DARK))
        for console in consoles if embeds else ():
            try:
                await send_embeds(console, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the console channel %s", console.id, exc_info=True)

    async def flush_chat(self):
        if not self.chat_events:
            return
        events = list(self.chat_events)
        self.chat_events.clear()
        chats = self.channels("chat_channel", "chat")
        if not chats:
            return
        embeds, kind, lines = [], None, []
        for k, text in events[-60:]:  # group consecutive events of the same kind into one embed
            if lines and (k != kind or sum(len(l) + 1 for l in lines) + len(text) > EMBED_TEXT_LIMIT):
                embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
                lines = []
            kind = k
            lines.append(text)
        if lines:
            embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
        for chat in chats:
            try:
                await send_embeds(chat, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the chat channel %s", chat.id, exc_info=True)

    async def flush_shell(self):
        if not self.shell_buf:
            return
        buf = self.shell_buf
        if "\n" in buf:
            text, rest = buf.rsplit("\n", 1)
        else:
            text, rest = "", buf
        # a half line is only posted once the command has been quiet for a moment (e.g. a prompt)
        if rest and time.monotonic() - self.shell_last > 2:
            text, rest = (text + "\n" + rest) if text else rest, ""
        if not text:
            return
        self.shell_buf = rest
        ch = self.channel(self.shell_out or self.cfg.shell_channel, "shell")
        if not ch:
            return
        # one embed per finished command: output + "exit code · folder" footer
        embeds, cur = [], []

        def close(code=None, cwd=None):
            if not cur and code is None:
                return
            for part in chunk_lines(cur or ["(no output)"], EMBED_TEXT_LIMIT - 20)[-3:]:
                e = discord.Embed(description="```\n%s\n```" % part,
                                  color=SLATE if code is None else GREEN if code == "0" else RED)
                embeds.append(e)
            if code is not None:
                embeds[-1].set_footer(text="%s exit %s  ·  %s" % ("✔" if code == "0" else "✖", code, cwd))
            cur.clear()

        for line in text.split("\n"):
            if line.startswith(SHELL_MARK):
                parts = line.split(" ", 2)
                close(parts[1] if len(parts) > 1 else "?", parts[2] if len(parts) > 2 else "")
            else:
                cur.append(console_safe(line, 1000))
        close()
        await send_embeds(ch, embeds[-10:])

    # ---- status line in the member list ("Playing …" / custom status)
    STATUS_BY_STATE = {
        "offline": ("\U0001F534 Server offline", "dnd"),
        "starting": ("\U0001F7E1 Server is starting…", "idle"),
        "stuck": ("\U0001F534 Server stuck while starting · admins are on it", "dnd"),
        "repairing": ("\U0001F6E0 Repairing the world…", "idle"),
        "updating": ("\u2B07 Updating the game…", "idle"),
    }

    def taking_a_break(self):
        """7 Days to Die is off on purpose (its container is off), or off while people play Minecraft:
        then its status isn't the bot's status."""
        state = self.server_state()
        return state == "off" or (state == "offline" and self.mc is not None and self.mc.state == "ready")

    async def status_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(20)          # let the first stats poll finish
        while not self.is_closed():
            try:
                await self.refresh_status()
            except Exception:
                log.debug("status update failed", exc_info=True)
            await asyncio.sleep(30)

    def status_candidates(self):
        """Short plain-text facts and stats for the status line (max 128 characters each)."""
        props = xml_props(find_server_config(self.cfg))
        out = []
        resting = self.taking_a_break()
        total, _ = parse_players(self._lp_cache) if self._lp_cache else (0, [])
        if total:
            out.append("\U0001F465 %d/%s survivors online right now" % (total, props.get("ServerMaxPlayerCount", "?")))
        day, clock = self._game_time
        if day:
            freq = int(props.get("BloodMoonFrequency") or 7) or 7
            left = (freq - day % freq) % freq
            out.append("\U0001F315 Blood moon TONIGHT · day %d" % day if left == 0 else
                       "\U0001F4C5 Day %d · blood moon in %d day%s" % (day, left, "" if left == 1 else "s"))
        if self.cfg.server_address and not resting:
            out.append("\U0001F310 Join us: %s" % self.cfg.server_address)
        if self.watch.ready_at and self.server_state() == "ready":
            up = time.time() - self.watch.ready_at
            if up > 3600:
                out.append("\u23F1 Online for %s without a break" % ago(up))
        players = self.stats.data.get("players", {}).values()
        kills = sum(p.get("zombies", 0) for p in players)
        if kills:
            out.append("\U0001F9DF %s zombies killed on this server so far" % format(kills, ","))
        played = sum(p.get("time", 0) for p in players)
        if played > 3600:
            out.append("\u231B %s survived here in total" % ago(played))
        deaths = sum(p.get("deaths", 0) for p in players)
        if deaths:
            out.append("\u26B0 %s deaths on this server. Respect the dead." % format(deaths, ","))
        for f in server_facts(props, self.stats) if not resting else ():
            out.append(re.sub(r"\*\*|\\", "", f))
        if self.mc is not None:
            out.extend(self.mc.status_facts())
        return [t[:128] for t in out if t]

    def pick_status_fact(self):
        cands = self.status_candidates()
        if not cands:
            return "\U0001F9DF 7 Days to Die · /%s" % self.cfg.help_command
        fresh = [t for t in cands if t.split(" ")[0] not in self._status_recent] or cands
        text = random.choice(fresh)
        self._status_recent.append(text.split(" ")[0])   # don't repeat the same kind of fact soon
        return text

    async def refresh_status(self):
        if not self.is_ready():
            return
        if not self.cfg.status_facts:
            if self._status_shown is not None:
                self._status_shown = None
                await self.change_presence(status=discord.Status.online, activity=None)
            return
        state = "ready" if self.taking_a_break() else self.server_state()
        if state == "ready":
            if (self._status_state != "ready" or not self._status_text
                    or time.time() - self._status_at >= self.cfg.status_minutes * 60):
                self._status_text, self._status_at = self.pick_status_fact(), time.time()
            text, status = self._status_text, "online"
        else:
            text, status = self.STATUS_BY_STATE.get(state, ("\u2754 Server status unknown", "idle"))
        self._status_state = state
        if (text, status) != self._status_shown:
            await self.change_presence(status=discord.Status(status), activity=discord.CustomActivity(name=text))
            self._status_shown = (text, status)

    # ---- game updates
    def updates_configured(self):
        c = self.cfg
        return bool(c.update_cmd or (c.steamcmd and c.server_dir))

    async def check_for_update(self):
        """-> (installed, latest, branch); latest None = couldn't ask Steam"""
        installed, branch = await game_manifest(self.cfg)
        branch = self.cfg.steam_branch or branch
        async with self.steam_lock:
            latest = await latest_build(self.cfg, branch)
        return installed, latest, branch

    async def update_check_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(180)
        while not self.is_closed():
            hours = self.cfg.update_check_hours
            if hours > 0 and self.cfg.steamcmd and self.cfg.server_dir and not self.updating \
                    and not (GAME and not GAME.connected):
                try:
                    installed, latest, branch = await self.check_for_update()
                    if latest and installed and int(latest) > int(installed) and latest != self._notified_build:
                        self._notified_build = latest
                        for ch in self.channels("console_channel", "console"):
                            await ch.send(embed=embed(
                                "\U0001F195 Game update available",
                                "A new version of 7 Days to Die is out (branch `%s`).\n"
                                "Installed build **%s** → new build **%s**\n\n"
                                "Run `/%s update` to install it." % (branch, installed, latest, self.cfg.command_name),
                                TEAL))
                except Exception:
                    log.warning("Update check failed", exc_info=True)
            await asyncio.sleep(max(hours, 0.5) * 3600)

    async def cached(self, key, max_age, make):
        """Reuse a recent answer: with 100+ users, the same question shouldn't hit the game console 100 times."""
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        value = await make()
        self._cache[key] = (time.monotonic(), value)
        return value

    async def console_lines_cached(self, command, max_age=10):
        return await self.cached(("console", command), max_age,
                                 lambda: self.telnet.run_command(command, quiet=True))

    async def check_guild(self, inter):
        """Second lock (the commands aren't even registered there): game and bot commands only in the home server."""
        root = inter.command.root_parent or inter.command if inter.command else None
        public = () if self.cfg.allowed_guilds else (self.cfg.help_command, self.cfg.lol_command)
        if root is None or root.name in public or self.is_trusted(inter.guild):
            return True
        if inter.user.id in self.owner_ids and not self.cfg.allowed_guilds:
            return True
        await inter.response.send_message(embed=err_embed("This bot doesn't work in this server."), ephemeral=True)
        return False

    async def on_command_error(self, inter, error):
        """One friendly answer for any command that fails, instead of Discord's 'The application did not respond'."""
        if isinstance(error, app_commands.CommandOnCooldown):
            text, title = "Slow down a bit: try again in %d seconds." % (error.retry_after + 1), "Cooldown"
        elif isinstance(error, app_commands.CheckFailure):
            text, title = "You can't use this command here.", "No permission"
        else:
            original = getattr(error, "original", error)
            log.error("Command /%s failed", getattr(inter.command, "qualified_name", "?"), exc_info=original)
            text, title = "Something went wrong while running that command. The admins can see the details in " \
                          "the bot's log.", "Command failed"
        try:
            if inter.response.is_done():
                await inter.followup.send(embed=err_embed(text, title), ephemeral=True)
            else:
                await inter.response.send_message(embed=err_embed(text, title), ephemeral=True)
        except discord.HTTPException:
            pass

    async def game_version(self):
        if not self.telnet.connected:
            return None
        hit = self._cache.get("version")
        if hit and time.monotonic() - hit[0] < 600:
            return hit[1]
        version = await self._read_version()
        self._cache["version"] = (time.monotonic(), version)
        return version

    async def _read_version(self):
        for line in await self.telnet.run_command("version", quiet=True):
            m = VERSION_RE.search(line)
            if m:
                return m.group(1)
        return None

    async def shut_down_for_update(self, warning, report):
        """Warn players, save, stop the server. Returns an error text or None."""
        players = [n for _, n in await self.online_players(max_age=0)]
        if players and warning > 0:
            steps = [s for s in (300, 120, 60, 30, 10) if s <= warning]
            if warning not in steps:
                steps.insert(0, warning)
            for i, left in enumerate(steps):
                txt = "%d minute(s)" % (left // 60) if left >= 60 else "%d seconds" % left
                await report(embed("⏳ Updating soon", "Players online: %s\nWarning them: server update in **%s**." % (
                    esc(", ".join(players)), txt), YELLOW))
                try:
                    await self.telnet.send('say "[ffaa00]Server update in %s. The server will restart, find a safe spot![-]"' % txt)
                except Exception:
                    pass
                await asyncio.sleep(left - (steps[i + 1] if i + 1 < len(steps) else 0))
        await report(embed("\U0001F4BE Saving and stopping the server…", None, YELLOW))
        if self.telnet.connected:
            try:
                await self.telnet.run_command("saveworld", timeout=15)
            except Exception:
                pass
        if self.cfg.stop_cmd:
            await game_shell(self.cfg, "stop")
        elif self.telnet.connected:
            try:
                await self.telnet.send("shutdown")
            except Exception:
                pass
        for _ in range(240):  # up to 4 minutes for the process to really exit
            if not self.telnet.connected and not game_process_running():
                return None
            await asyncio.sleep(1)
        return "The server didn't stop within 4 minutes, so I didn't touch the game files."

    async def backup_before_update(self, report):
        save = find_save_dir(self.cfg)
        if not save or not self.world_lock.acquire():
            return
        try:
            await report(embed("\U0001F4BE World backup before the update…", None, YELLOW))
            await make_backup(self.cfg, save, "before-update")
        except Exception:
            log.warning("World backup before the update failed", exc_info=True)
        finally:
            self.world_lock.release()

    async def run_update(self, report, warning=60, force=False, by_text=""):
        """The whole update. `report(embed)` shows progress (edits one Discord message)."""
        c = self.cfg
        was_running = self.telnet.connected or game_process_running()
        old_version = await self.game_version()

        # LinuxGSM (or another tool) knows how to update by itself
        if c.update_cmd:
            if was_running:
                err = await self.shut_down_for_update(warning, report)
                if err:
                    return embed("⚠️ Update cancelled", err, RED, footer=by_text)
            await report(embed("⬇ Updating…", "Running `%s`" % c.update_cmd, YELLOW))
            rc, out = await game_shell(c, "update", timeout=3600)
            lines = out.splitlines()[-15:]
            started = None
            if was_running and c.start_cmd and not self.telnet.connected:
                await game_shell(c, "start")
                started = "The server is starting again (1-3 minutes)."
            return embed("✅ Update finished" if rc == 0 else "⚠️ Update failed",
                         started, GREEN if rc == 0 else RED, output=lines, footer=by_text)

        await report(embed("\U0001F50D Checking for updates…", "Asking Steam for the newest version.", BLURPLE))
        installed, latest, branch = await self.check_for_update()
        if latest and installed and latest == installed and not force:
            return embed("✅ Already up to date", "Build **%s** (branch `%s`)%s\nNothing to do." % (
                installed, branch, "\nVersion: **%s**" % old_version if old_version else ""), GREEN, footer=by_text)

        if was_running:
            err = await self.shut_down_for_update(warning, report)
            if err:
                return embed("⚠️ Update cancelled", err, RED, footer=by_text)

        backup = await GAME.call("config_backup") if GAME else backup_server_config(c)
        await self.backup_before_update(report)
        state = {"last": 0.0}
        loop = asyncio.get_running_loop()

        def on_line(line):
            m = PROGRESS_RE.search(line)
            if not m:
                return
            pct, done, total = float(m.group(2)), int(m.group(3)), int(m.group(4))
            what = m.group(1).strip()
            text = "`%s` %5.1f%%\n%s%s" % (progress_bar(pct), pct, what.capitalize(),
                                          "  ·  %s / %s" % (human_size(done), human_size(total)) if total else "")
            if time.monotonic() - state["last"] > 4:  # Discord rate limits: edit at most every 4 s
                state["last"] = time.monotonic()
                loop.create_task(report(embed("⬇ Downloading update…", text, BLURPLE,
                                              footer="branch %s · this can take a while" % branch)))

        await report(embed("⬇ Downloading update…", "Starting SteamCMD (the first run can take a minute)…", BLURPLE))
        async with self.steam_lock:
            rc, lines = await steam_update(c, branch, force, on_line)
        ok = any("Success! App '%s'" % APP_ID in l for l in lines)
        restored = await GAME.call("config_restore", name=os.path.basename(backup or "-")) if GAME \
            else restore_server_config(c, backup)
        new_build, _ = await game_manifest(c)
        if not ok:
            hint = ""
            joined = " ".join(lines).lower()
            if "0x202" in joined or "disk" in joined:
                hint = "\n\U0001F4A1 Probably not enough disk space in the container."
            elif "0x6" in joined or "timeout" in joined or "network" in joined:
                hint = "\n\U0001F4A1 Looks like a network problem. Try again in a few minutes."
            if was_running and c.start_cmd:
                await game_shell(c, "start")
                hint += "\nStarted the server again on the old version."
            return embed("⚠️ Update failed", "SteamCMD didn't finish the update.%s" % hint, RED,
                         output=lines[-12:], footer=by_text)

        details = "Build **%s** → **%s** (branch `%s`)" % (installed or "?", new_build or latest or "?", branch)
        if restored:
            details += "\n\U0001F6E1 Steam replaced your server config. I put your own settings back."
        if backup:
            details += "\n\U0001F4BE Config backup: `%s`" % backup
        if was_running:
            if c.start_cmd:
                await game_shell(c, "start")
                details += "\n\n▶ The server is starting again. It needs 1-3 minutes; the console channel says when it's online."
            else:
                details += "\n\n⚠️ Start the server yourself (starting from Discord isn't set up)."
        for chat in self.channels("chat_channel", "chat"):
            try:
                await chat.send(embed=embed("\U0001F195 Server updated", "The server was updated to the newest version "
                                            "of 7 Days to Die%s." % (" and is starting again" if was_running else ""), TEAL))
            except discord.HTTPException:
                pass
        return embed("✅ Update installed", details, GREEN, footer=by_text)

    # ---- what's new
    CHANGELOG_FILE = "changelog-posted"  # the version whose changelog was posted last

    def changelog_channel_id(self, st):
        """Where a server gets what's new: the channel picked there. Not picked: the console channel in the home
        server, the chat channel in other servers (their members read that one)."""
        if st.changelog_channel:
            return st.changelog_channel
        return st.console_channel if st is self.cfg else st.chat_channel or st.console_channel

    def changelog_channels(self):
        out = {}
        for st in self.all_settings():
            ch = self.channel(self.changelog_channel_id(st), "changelog") or self.channel(st.console_channel, "console")
            if ch is not None:
                out[ch.id] = ch
        return list(out.values())

    def changelog_due(self):
        return read_small(os.path.join(APP_DIR, self.CHANGELOG_FILE)) != BOT_VERSION

    async def post_changelog(self):
        """After every update: say what's new, once."""
        if not self.changelog_due() or getattr(self, "_posting_changelog", False):
            return
        self._posting_changelog = True
        try:
            path = os.path.join(APP_DIR, self.CHANGELOG_FILE)
            embeds = changelog_embeds(read_small(path))
            sent = not embeds            # e.g. back on an older version: nothing to tell
            for ch in self.changelog_channels() if embeds else ():
                try:
                    await send_embeds(ch, embeds)
                    sent = True
                except discord.HTTPException:
                    log.warning("Could not post the changelog in channel %s", ch.id, exc_info=True)
            if sent:                     # no channel yet: try again at the next start
                write_small(path, BOT_VERSION)
        finally:
            self._posting_changelog = False

    # ---- bot self-update
    async def report_self_update(self):
        """Runs at start: say whether a self-update worked, and tell self-update.sh we're up."""
        if getattr(self, "_reported_self_update", False):
            return
        self._reported_self_update = True
        try:
            write_small(os.path.join(APP_DIR, ".ready"), BOT_VERSION)
        except OSError:
            log.warning("Could not write the .ready file", exc_info=True)
        pending = read_small(os.path.join(UPD_DIR, "pending"))
        if not pending:
            return
        version, _, cid = pending.partition(" ")
        result = read_small(os.path.join(UPD_DIR, "result"))
        if version == BOT_VERSION:
            e = ok_embed("Bot updated to v%s" % BOT_VERSION, "The update was installed and the bot restarted. "
                         "`/%s` shows all commands." % self.cfg.help_command)
        elif result.startswith("rolled-back"):
            e = embed("⚠️ Bot update failed", "v%s did not start, so v%s was put back. Nothing else changed; "
                      "I won't try v%s again automatically.\n```%s```" % (
                          version, BOT_VERSION, version, result[:500]), RED)
        else:
            return      # update still running (installer restarted us); wait for the next start
        for f in ("pending", "result"):
            try:
                os.remove(os.path.join(UPD_DIR, f))
            except OSError:
                pass
        ch = self.get_channel(int(cid)) if cid.isdigit() else None
        ch = ch or self.channel(self.cfg.console_channel, "console")
        if version == BOT_VERSION and self.changelog_due() and ch in self.changelog_channels():
            return      # the changelog, posted there in a moment, says the same and more
        if ch:
            try:
                await ch.send(embed=e)
            except discord.HTTPException:
                log.warning("Could not post the update result", exc_info=True)

    async def check_bot_update(self):
        """-> (latest version or None, what changed)"""
        base = self.cfg.update_url
        latest = (await http_get(base + "/version.txt")).strip()
        if not re.fullmatch(r"\d+(\.\d+)+", latest):
            raise ValueError("version.txt doesn't contain a version number")
        notes = ""
        if version_tuple(latest) > version_tuple(BOT_VERSION):
            try:
                notes = changes_since(await http_get(base + "/CHANGELOG.md"), BOT_VERSION)
            except Exception:
                pass
        return latest, notes

    async def install_bot_update(self, version, channel_id=0, script=None):
        """Download (or take) the new installer and run it outside this service (it restarts the bot)."""
        if self.bot_updating:
            raise RuntimeError("a bot update is already running")
        self.bot_updating = True
        try:
            if script is None:
                script = await http_get(self.cfg.update_url + "/install.sh", timeout=120)
            if not script.startswith("#!") or ("__7DTD_" + "BOT_PY__") not in script \
                    or ('BOT_VERSION = "%s"' % version) not in script:
                raise RuntimeError("the downloaded installer looks incomplete; try again later")
            os.makedirs(UPD_DIR, exist_ok=True)
            path = os.path.join(UPD_DIR, "install.sh")
            with open(path, "w", encoding="utf-8") as f:
                f.write(script)
            os.chmod(path, 0o700)
            helper = os.path.join(APP_DIR, "self-update.sh")
            if not os.path.exists(helper):
                raise RuntimeError("self-update.sh is missing; run the installer once by hand")
            write_small(os.path.join(UPD_DIR, "pending"), "%s %d" % (version, channel_id or 0))
            try:
                os.remove(os.path.join(UPD_DIR, "result"))
            except OSError:
                pass
            args = ["/bin/bash", helper, path, version]
            if shutil.which("systemd-run") and os.path.isdir("/run/systemd/system"):
                # its own unit: restarting this service must not kill the update
                args = ["systemd-run", "--quiet", "--collect", "--unit",
                        "7dtd-discord-update-%d" % int(time.time())] + args
            log.info("Installing bot update %s: %s", version, " ".join(args))
            proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE, start_new_session=True)
            if args[0] == "systemd-run":
                _, err = await proc.communicate()
                if proc.returncode:
                    raise RuntimeError("systemd-run failed: %s" % err.decode(errors="replace").strip()[:300])
        except Exception:
            self.bot_updating = False
            raise

    async def bot_update_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(300)
        while not self.is_closed():
            hours = self.cfg.bot_update_check_hours
            if hours > 0 and self.cfg.update_url and not self.bot_updating:
                try:
                    latest, notes = await self.check_bot_update()
                    failed = read_small(os.path.join(UPD_DIR, "failed-version"))
                    if version_tuple(latest) > version_tuple(BOT_VERSION) and latest != failed \
                            and latest != self._notified_bot:
                        self._notified_bot = latest
                        ch = self.channel(self.cfg.console_channel, "console")
                        auto = self.cfg.auto_update_bot and not self.updating
                        if ch:
                            await ch.send(embed=embed(
                                "\U0001F916 Bot update v%s %s" % (latest, "— installing" if auto else "available"),
                                "The bot restarts in a moment and then posts what's new." if auto else
                                "%s\n\nRun `/%s update` to install it." % (notes or "*(no notes)*", self.cfg.bot_command),
                                TEAL, footer="installed: v%s" % BOT_VERSION))
                        if auto:
                            await self.install_bot_update(latest, ch.id if ch else 0)
                except Exception:
                    log.warning("Bot update check failed", exc_info=True)
            await asyncio.sleep(max(hours, 0.5) * 3600)

    # ---- world: startup watch, backups, repair, info display
    def world_init(self):
        self.watch = StartupWatch(self.on_watch_event)
        self.gamelog = GameLog(self.cfg)
        self.stats = Stats(os.path.join(APP_DIR, "stats.json"))
        self.world_lock = RepairLock()
        self.repairing = False
        self.backing_up = False
        self.players_since_backup = True
        self._auto_repair_at = 0.0
        self._disk_warned_at = 0.0
        self._stuck_alerted = None
        self._lp_cache = []
        self._game_time = (None, None)
        self._version = None
        self._version_at = 0.0

    def watch_active(self):
        return GAME.watching if GAME else self.gamelog.path is not None

    def on_game_watch(self, data):
        """The helper next to the game follows the log: take over what it knows (first message = after connecting)."""
        w = self.watch
        if data.get("started_at") != w.started_at:
            w.slow_warned = False
        for k in WATCH_FIELDS:
            if k in data:
                setattr(w, k, data[k])
        if w.state == "stuck":           # also when it got stuck while we weren't looking; reported only once
            self.on_watch_event("stuck", {"why": "region", "files": list(w.region_errors)} if w.region_errors
                                else {"why": "kicks"}, True)
        elif w.state == "offline":
            asyncio.get_running_loop().create_task(self.refresh_info())

    def ctl(self):
        return GameControl(self.cfg, self.telnet)

    def server_state(self):
        if self.repairing:
            return "repairing"
        if self.updating:
            return "updating"
        if GAME and not GAME.connected:
            return "ready" if self.telnet.connected else "off" if GAME.off else "offline"
        if self.watch_active() and self.watch.state != "unknown":
            return self.watch.state
        return "ready" if self.telnet.connected else "offline"

    async def post_console(self, e):
        """Post in every console channel; returns the home server's message (for later edits)."""
        first = None
        for ch in self.channels("console_channel", "console"):
            try:
                msg = await ch.send(embed=e)
                first = first or msg
            except discord.HTTPException:
                log.warning("Could not post to the console channel", exc_info=True)
        return first

    async def log_loop(self):
        if GAME:
            return                       # the helper next to the game follows the log
        await self.wait_until_ready()
        loop = asyncio.get_running_loop()
        started = time.time() - 5
        while not self.is_closed():
            try:
                lines, replay = await loop.run_in_executor(None, self.gamelog.read_new)
                live = not replay
                for line in lines:
                    m = LOGLINE_RE.match(line)
                    if replay and m:
                        live = ts_to_epoch(m.group(1)) >= started   # written after the bot started: news
                    self.watch.feed(line, live=live)
                if replay:
                    log.info("Game log %s: server is %s", self.gamelog.path, self.watch.state)
                    if not game_process_running():
                        self.watch.state = "offline"
                    elif self.watch.state == "stuck":
                        info = {"why": "region", "files": list(self.watch.region_errors)} if self.watch.region_errors \
                            else {"why": "kicks"}
                        self.on_watch_event("stuck", info, True)
            except Exception:
                log.warning("Reading the game log failed", exc_info=True)
            await asyncio.sleep(2)

    def on_watch_event(self, kind, info, live):
        if live and self.is_ready():
            asyncio.get_running_loop().create_task(self.handle_watch_event(kind, info))

    async def handle_watch_event(self, kind, info):
        N = self.cfg.command_name
        if kind == "starting":
            self.notes.append(embed("\U0001F7E1 Server is starting…", "Loading the world. I'll tell you when players can join.",
                                    YELLOW))
        elif kind == "ready":
            self.notes.append(embed("\U0001F7E2 Server is ready", "The world is loaded (took %s). Players can join." % ago(
                info.get("took", 0)), GREEN))
            if not self.repairing:
                addr = self.cfg.server_address
                port = xml_props(find_server_config(self.cfg)).get("ServerPort", "26900")
                for chat in self.channels("chat_channel", "chat"):
                    try:
                        await chat.send(embed=embed("✅ The server is online!", "Come and play%s" % (
                            ": `%s` port `%s`" % (addr, port) if addr else "."), GREEN))
                    except discord.HTTPException:
                        pass
            await self.refresh_info()
        elif kind == "slow":
            self.notes.append(embed("\U0001F7E1 Still starting…", "The server has been loading for %d minutes. That's normal "
                                    "while a new world is being generated. Otherwise try `/%s diagnose`." % (
                                        info["minutes"], N), YELLOW))
        elif kind == "stuck":
            key = (self.watch.started_at, tuple(info.get("files", ())))
            if self._stuck_alerted == key or self.repairing:
                return
            self._stuck_alerted = key
            if info["why"] == "region":
                text = ("The server got **stuck while loading the world** because of damaged world file(s):\n%s\n\n"
                        "Until this is fixed, players are kicked with *\"Server is still initializing\"*." % "\n".join(
                            "• `%s`" % os.path.basename(f) for f in info["files"]))
            else:
                text = ("The server started a while ago but is still turning players away with *\"Server is still "
                        "initializing\"*, so it's stuck while loading.")
            auto = self.cfg.auto_repair and info["why"] == "region" and not self.updating \
                and time.time() - self._auto_repair_at > 3600
            text += "\n\n" + ("\U0001F6E0 Trying to fix it automatically from the backups…" if auto else
                              "Run `/%s repair` to fix it." % N)
            await self.post_console(embed("\U0001F534 Server stuck while starting", text, RED))
            await self.refresh_info()
            if auto:
                self._auto_repair_at = time.time()
                msg = await self.post_console(embed("\U0001F6E0 Automatic repair…", None, ORANGE))

                async def progress(t):
                    if msg:
                        try:
                            await msg.edit(embed=embed("\U0001F6E0 Automatic repair…", t, ORANGE))
                        except discord.HTTPException:
                            pass
                result = await self.run_repair(progress, only_restorable=True, by_text="automatic repair")
                if msg:
                    await msg.edit(embed=result)
                else:
                    await self.post_console(result)
            elif self.cfg.anthropic_key and self.cfg.ai_auto_diagnose:
                await self.post_console(await self.claude_embed())

    async def run_repair(self, progress, allow_reset=False, only_restorable=False, by_text=""):
        N = self.cfg.command_name
        if self.updating:
            return err_embed("A game update is running. Try again when it's done.", "Busy")
        if not self.world_lock.acquire():
            return err_embed("A repair, restore or backup is already running.", "Busy")
        self.repairing = True
        log.info("World repair started (%s)", by_text)
        try:
            async def pump():
                await asyncio.sleep(0)      # log_loop feeds the watch
            if GAME:
                rep = await GAME.call("repair", progress=progress, allow_reset=allow_reset,
                                      only_restorable=only_restorable)
            else:
                rep = await repair_world(self.cfg, self.ctl(), self.watch, pump, progress, allow_reset,
                                         only_restorable)
        except GameUnreachable as ex:
            rep = {"error": str(ex)}
        except Exception as ex:
            log.exception("Repair failed")
            rep = {"error": "Something went wrong: `%s`" % ex}
        finally:
            self.repairing = False
            self.world_lock.release()
        title, text, colour = repair_summary(rep, N)
        if rep.get("result") == "needs_ok" and only_restorable:
            title = "✋ Can't fix it automatically"
        await self.refresh_info()
        return embed(title, text, colour, footer=by_text or None)

    async def run_restore(self, backup, progress, by_text="", only_damaged=False, allow_reset=False):
        if self.updating:
            return err_embed("A game update is running. Try again when it's done.", "Busy")
        if not self.world_lock.acquire():
            return err_embed("A repair, restore or backup is already running.", "Busy")
        self.repairing = True
        try:
            async def pump():
                await asyncio.sleep(0)
            if GAME:
                rep = await GAME.call("restore", progress=progress, name=backup["name"], only_damaged=only_damaged,
                                      allow_reset=allow_reset)
            else:
                rep = await restore_world(self.cfg, self.ctl(), self.watch, pump, progress, backup,
                                          only_damaged=only_damaged, allow_reset=allow_reset)
            title, text, colour = restore_summary(rep, self.cfg.command_name)
            return embed(title, text[:EMBED_TEXT_LIMIT], colour, footer=by_text or None)
        except Exception as ex:
            log.exception("Restore failed")
            return embed("\u26A0\uFE0F Restore failed", "Something went wrong: `%s`" % ex, RED, footer=by_text or None)
        finally:
            self.repairing = False
            self.world_lock.release()
            await self.refresh_info()

    async def run_backup(self, tag="", by_text=""):
        if GAME and not GAME.connected:
            raise GameUnreachable(GAME.why())
        save = find_save_dir(self.cfg)
        if not save:
            raise RuntimeError("Couldn't find the world's save folder. Set SAVE_DIR= in config.env.")
        if not self.world_lock.acquire():
            raise RuntimeError("a repair, restore or backup is already running")
        self.backing_up = True
        try:
            if self.telnet.connected and self.watch.state in ("ready", "unknown"):
                try:
                    await self.telnet.run_command("saveworld", timeout=30, quiet=True)
                    await asyncio.sleep(3)
                except Exception:
                    pass
            b = await make_backup(self.cfg, save, tag)
            self.players_since_backup = bool(self.stats.online)
            self.last_backup_error = None
        finally:
            self.backing_up = False
            self.world_lock.release()
        log.info("World backup %s (%s)", b["name"], human_size(b["size"]))
        asyncio.get_running_loop().create_task(self.publish_backup(b, by_text))
        return b

    async def publish_backup(self, b, by_text=""):
        for ch in self.channels("backup_channel", "backups"):
            await self.publish_backup_in(ch, b, by_text, True)

    async def publish_backup_in(self, ch, b, by_text, may_upload):
        n = len(list_backups(self.cfg))
        text = "Size **%s** · %d backup(s) kept on the server" % (human_size(b["size"]), n)
        if b["damaged"]:
            text += "\n⚠️ Damaged files in this backup (not used for repairs): %s" % ", ".join(
                "`%s`" % d for d in b["damaged"])
        limit = getattr(getattr(ch, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024
        part = max(limit - 512 * 1024, 1024 * 1024)
        parts = -(-b["size"] // part)
        upload = may_upload and self.cfg.backup_upload and parts <= self.cfg.backup_upload_max_parts
        if may_upload and self.cfg.backup_upload and not upload:
            text += ("\n\U0001F4E6 Too big to upload here (%d files of %s; the limit is %d). It's kept on the server."
                     % (parts, human_size(part), self.cfg.backup_upload_max_parts))
        elif upload and parts > 1:
            text += "\n\U0001F4E6 Uploaded in %d parts. To use it: download all parts and join them (`cat %s.part* > %s`)." % (
                parts, b["name"], b["name"])
        try:
            await ch.send(embed=embed("\U0001F4BE World backup", "`%s`\n%s" % (b["name"], text), TEAL,
                                      footer=by_text or "automatic backup"))
            if upload:
                async for i, data in backup_chunks(b, part):
                    fname = b["name"] if parts == 1 else "%s.part%d" % (b["name"], i)
                    await ch.send(file=discord.File(io.BytesIO(data), filename=fname))
        except (discord.HTTPException, OSError, RuntimeError) as ex:
            log.warning("Backup upload failed: %s", ex)
            try:
                await ch.send(embed=err_embed("Uploading the backup failed (%s). It's still kept on the server." % ex,
                                              "Upload failed"))
            except discord.HTTPException:
                pass

    async def health_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(60)
        while not self.is_closed():
            try:
                if GAME and not GAME.connected:      # switched off or unreachable: nothing to check
                    await asyncio.sleep(30)
                    continue
                if self.watch_active() and self.watch.state in ("starting", "ready", "stuck") \
                        and not game_process_running():
                    self.watch.state = "offline"
                self.watch.check_slow(self.cfg.startup_warn_minutes)
                await self.check_disk()
                await self.maybe_backup()
            except Exception:
                log.warning("Health check failed", exc_info=True)
            await asyncio.sleep(60)

    async def check_disk(self):
        try:
            if GAME:
                total, free = GAME.last_snap["disk"]
            else:
                du = shutil.disk_usage(find_save_dir(self.cfg) or self.cfg.server_dir or "/")
                total, free = du.total, du.free
        except (OSError, KeyError, TypeError):
            return
        used = 100.0 * (total - free) / total
        if used >= self.cfg.disk_warn_percent and time.time() - self._disk_warned_at > 12 * 3600:
            self._disk_warned_at = time.time()
            await self.post_console(embed("\U0001F4BD Disk almost full", (
                "The game's disk is **%.0f%%** full (%s free).\nA full disk can damage the world while it saves. "
                "Make the container's disk bigger: Proxmox → the container → Resources → Root Disk → Volume Action → "
                "Resize.") % (used, human_size(free)), ORANGE))

    async def maybe_backup(self):
        c = self.cfg
        if c.backup_hours <= 0 or self.repairing or self.updating or self.backing_up:
            return
        if self.server_state() not in ("ready", "offline") or not find_save_dir(c):
            return
        plain = [b for b in list_backups(c) if not b["tag"]]
        last = plain[0]["time"] if plain else 0
        age = time.time() - last
        if age < c.backup_hours * 3600:
            return
        if self.cfg.backup_only_when_played and last and not self.players_since_backup and age < 24 * 3600:
            return      # nobody played since the last one: nothing changed
        try:
            await self.run_backup(by_text="automatic backup")
        except Exception as ex:
            if str(ex) != self.last_backup_error:
                self.last_backup_error = str(ex)
                await self.post_console(err_embed("The automatic world backup failed: `%s`" % ex, "Backup failed"))

    async def info_loop(self):
        await self.wait_until_ready()
        await asyncio.sleep(15)
        while not self.is_closed():
            try:
                await self.poll_stats()
                await self.refresh_info()
            except Exception:
                log.warning("Info display update failed", exc_info=True)
            await asyncio.sleep(60)

    async def poll_stats(self):
        if not self.telnet.connected or self.server_state() != "ready":
            self._lp_cache = []
            return
        self._lp_cache = await self.telnet.run_command("lp", quiet=True)
        self._game_time = parse_time(await self.telnet.run_command("gettime", quiet=True))
        day, hour = self._game_time[0], None
        try:
            hour = int(str(self._game_time[1]).split(":")[0])
        except ValueError:
            pass
        bloodmoon = False
        if day and hour is not None:
            freq = int(xml_props(find_server_config(self.cfg)).get("BloodMoonFrequency") or 7) or 7
            bloodmoon = (day % freq == 0 and hour >= 22) or (day > 1 and (day - 1) % freq == 0 and hour < 4)
        if self.stats.update(self._lp_cache, day, hour, bloodmoon):
            self.players_since_backup = True
        if time.time() - self._version_at > 1800:
            self._version_at = time.time()
            self._version = await self.game_version()

    def build_info_embed(self):
        c = self.cfg
        props = xml_props(find_server_config(c))
        state = self.server_state()
        label, colour = {
            "ready": ("\U0001F7E2 Online", GREEN), "starting": ("\U0001F7E1 Starting…", YELLOW),
            "stuck": ("\U0001F534 Stuck while starting", RED), "offline": ("⚫ Offline", SLATE),
            "off": ("\U0001F4A4 Switched off", SLATE),
            "repairing": ("\U0001F6E0 Being repaired", ORANGE), "updating": ("⬇ Updating", BLURPLE),
        }.get(state, ("❔ Unknown", SLATE))
        name = re.sub(r"\[[0-9a-fA-F]{6}\]|\[-\]", "", props.get("ServerName") or "7 Days to Die server")
        desc = re.sub(r"\[[0-9a-fA-F]{6}\]|\[-\]", "", props.get("ServerDescription") or "")
        e = discord.Embed(title="\U0001F9DF " + name[:240], description=esc(desc)[:500] or None, color=colour)
        e.add_field(name="Status", value=label)
        e.add_field(name="\U0001F310 Address", value="`%s`" % c.server_address if c.server_address else "*not set*")
        e.add_field(name="\U0001F50C Port", value="`%s`" % props.get("ServerPort", "26900"))
        if c.show_password:
            pw = props.get("ServerPassword", "")
            e.add_field(name="\U0001F511 Password", value="`%s`" % pw if pw else "none")
        total, names = parse_players(self._lp_cache) if self._lp_cache else (0, [])
        e.add_field(name="\U0001F465 Players", value="%d / %s%s" % (
            total, props.get("ServerMaxPlayerCount", "?"), ("\n" + esc(", ".join(names))[:300]) if names else ""))
        day, clock = self._game_time
        if day and state == "ready":
            freq = int(props.get("BloodMoonFrequency") or 7) or 7
            left = (freq - day % freq) % freq
            e.add_field(name="\U0001F4C5 Day %d · %s" % (day, clock),
                        value="\U0001F315 Blood moon **tonight!**" if left == 0 else "\U0001F315 Blood moon in %d day%s" % (
                            left, "" if left == 1 else "s"))
        if state == "ready" and self.watch.ready_at:
            e.add_field(name="⏱ Up for", value=ago(time.time() - self.watch.ready_at))
        world = props.get("GameWorld")
        if world:
            e.add_field(name="\U0001F5FA World", value="%s%s" % (esc(world), " · difficulty %s" % props["GameDifficulty"]
                                                                if props.get("GameDifficulty") else ""))
        backups = list_backups(c)
        if backups:
            e.add_field(name="\U0001F4BE Last backup", value="%s ago" % ago(time.time() - backups[0]["time"]))
        if self._version:
            e.add_field(name="\U0001F3F7 Version", value=esc(self._version))
        top = self.stats.top("zombies", 3)
        if top:
            medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
            e.add_field(name="\U0001F3C6 Top zombie slayers", inline=False, value="\n".join(
                "%s **%s** · %d kills" % (medals[i], esc(p["name"]), p["zombies"]) for i, p in enumerate(top)))
        facts = server_facts(props, self.stats)
        if facts:
            e.add_field(name="\U0001F4A1 Did you know?", inline=False, value=facts[int(time.time() // 300) % len(facts)])
        e.set_footer(text="Updates every minute · bot v%s" % BOT_VERSION)
        e.timestamp = discord.utils.utcnow()
        return e

    async def refresh_info(self):
        e = None
        for c in self.all_settings():
            if not c.info_channel:
                continue
            ch = self.get_channel(c.info_channel)
            if ch is None:
                continue
            e = e or self.build_info_embed()
            try:
                await self.refresh_info_in(c, ch, e)
            except discord.HTTPException:
                log.warning("Could not update the info display", exc_info=True)

    async def refresh_info_in(self, c, ch, e):
        if c.info_message:
            try:
                await ch.get_partial_message(c.info_message).edit(embed=e)
                return
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.warning("Could not update the info display", exc_info=True)
                return
        msg = await ch.send(embed=e)
        c.info_message = msg.id
        c.save("INFO_MESSAGE_ID", msg.id)

    async def claude_embed(self, question=""):
        if GAME and not GAME.connected:
            return err_embed(GAME.why(), "Can't check the server")
        if GAME:
            report = await GAME.call("diagnose", telnet_up=self.telnet.connected)
        else:
            report = await asyncio.get_running_loop().run_in_executor(
                None, diagnosis_report, self.cfg, self.watch, self.telnet.connected)
        if not self.cfg.anthropic_key:
            return embed("\U0001FA7A Server check", "Add `ANTHROPIC_API_KEY` to the settings to also get Claude's "
                         "explanation (see the guide).", BLURPLE, output=report.splitlines()[-25:])
        title, text = await ask_claude(self.cfg, report, question)
        return embed(title, text[:EMBED_TEXT_LIMIT], TEAL,
                     footer="Claude can make mistakes · logs are sent without IPs, player IDs or passwords")

    # ---- switching the containers on and off
    async def wake_game(self):
        """Make sure the game's container is on and the helper there answers. -> error text or None"""
        if not GAME or GAME.connected:
            return None
        if self.power is not None and self.power.can("game") and await self.power.refresh("game") == "stopped":
            err = await self.power.switch_on("game")
            if err:
                return err
        return None if await GAME.wait_ready(120) else GAME.why()

    # ---- game info helpers
    async def online_players(self, max_age=8):
        if time.monotonic() - self._players_at < max_age:
            return self._players
        if not self.telnet.connected:
            return []
        self._players = parse_player_list(await self.telnet.run_command("lp", quiet=True))
        self._players_at = time.monotonic()
        return self._players

    async def resolve_player(self, text):
        """Name typed/picked in Discord -> (id-or-name to use in a console command, display name)"""
        for pid, name in await self.online_players(max_age=0):
            if name.lower() == text.lower() or pid == text:
                return pid, name
        return quote(text), text

    async def creatures(self):
        """{name: id-or-name} from the server's 'se' list, falling back to a built-in list."""
        if self._creatures is None and self.telnet.connected:
            found = {}
            for line in await self.telnet.run_command("se", quiet=True):
                m = ENTITY_RE.match(line)
                if m and m.group(2).startswith(("zombie", "animal")):
                    found[m.group(2)] = m.group(1)
            self._creatures = found or {n: n for n in DEFAULT_CREATURES}
        return self._creatures or {n: n for n in DEFAULT_CREATURES}

    def cooldown(self, key, seconds):
        """True if still cooling down; otherwise starts the cooldown."""
        now = time.monotonic()
        if now - self._cooldowns.get(key, 0) < seconds:
            return True
        self._cooldowns[key] = now
        return False

    # ---- discord -> game / shell
    async def on_message(self, message):
        if message.author.bot or message.webhook_id:
            return
        cid = message.channel.id
        if not message.guild or not self.is_trusted(message.guild):
            return
        st = self.gs(message.guild)
        if cid == st.shell_channel:
            await self.handle_shell_input(message)
        elif cid == st.console_channel:
            await self.handle_console_input(message)
        elif cid == st.chat_channel:
            await self.handle_chat_input(message)
        elif self.mc is not None and cid == st.mc_console_channel:
            await self.mc.handle_console_input(message)
        elif self.mc is not None and cid == st.mc_chat_channel:
            await self.mc.handle_chat_input(message)

    async def handle_console_input(self, message):
        if not self.is_admin(message.author):
            await message.add_reaction("⛔")
            return
        commands = [l.strip() for l in message.content.splitlines() if l.strip()]
        if not commands:
            return
        try:
            for cmd in commands:
                log.info("Console command from %s: %s", message.author, cmd)
                await self.telnet.send(cmd)
            await message.add_reaction("✅")
        except (ConnectionError, OSError):
            await message.add_reaction("❌")
            await message.reply(embed=err_embed("The game server console is not connected right now.", "Server offline"))

    CHAT_LIMIT = (5, 15)          # at most 5 messages per 15 seconds per person into the game
    GAME_TAGS_RE = re.compile(r"\[[^\[\]]{0,24}\]")   # [ff0000] colours, [-], [b], [url=…] … in game chat

    def chat_allowed(self, user_id):
        n, seconds = self.CHAT_LIMIT
        now = time.monotonic()
        recent = [t for t in self._chat_times.get(user_id, []) if now - t < seconds]
        if len(recent) >= n:
            self._chat_times[user_id] = recent
            return False
        recent.append(now)
        self._chat_times[user_id] = recent
        if len(self._chat_times) > 2000:            # forget people who stopped chatting
            self._chat_times = {k: v for k, v in self._chat_times.items() if v and now - v[-1] < seconds}
        return True

    async def handle_chat_input(self, message):
        text = " ".join(self.GAME_TAGS_RE.sub("", message.clean_content).split())
        if message.attachments:
            text = (text + " (attachment)").strip()
        if not text:
            return
        if not self.chat_allowed(message.author.id):
            try:
                await message.add_reaction("\u23F3")      # too fast: not sent to the game
            except discord.HTTPException:
                pass
            return
        name = " ".join(self.GAME_TAGS_RE.sub("", message.author.display_name).split())[:32] or "someone"
        line = self.cfg.chat_format.replace("{name}", name).replace("{message}", text[:300])
        line = line.replace('"', "''")[:400]
        try:
            await self.telnet.send('say "%s"' % line)
        except (ConnectionError, OSError):
            await message.add_reaction("❌")

    async def handle_shell_input(self, message):
        if not self.can_shell(message.author):
            await message.add_reaction("⛔")
            return
        text = message.content.strip()
        m = re.match(r"^```[\w-]*\n?(.*?)\n?```$", text, re.S)
        if m:
            text = m.group(1)
        if not text.strip():
            return
        word = text.strip().lower()
        if word in ("^c", "!ctrlc", "!stop", "ctrl+c"):
            n = self.shell.signal_running(signal.SIGINT)
            await message.reply(embed=info_embed("⏹ Ctrl+C", "Stopped %d running process(es)." % n if n else "Nothing is running."))
            return
        if word == "!kill":
            n = self.shell.signal_running(signal.SIGKILL)
            await message.reply(embed=info_embed("☠ Kill", "Killed %d running process(es)." % n if n else "Nothing is running."))
            return
        if word == "!reset":
            self.shell.reset()
            await message.reply(embed=info_embed("\U0001F504 Shell reset", "Your next message starts a fresh shell."))
            return
        if word in ("!help", "help"):
            await message.reply(embed=shell_help_embed())
            return
        log.info("Shell command from %s: %s", message.author, text)
        self.shell_out = message.channel.id       # the output goes back to this server's shell channel
        await self.shell.run(text)
        await message.add_reaction("✅")


def shell_help_embed():
    return info_embed("\U0001F5A5 Shell channel", (
        "Every message here runs as a command on the server, as **%s**.\n\n"
        "• `cd`, variables etc. are remembered between messages\n"
        "• `^C` stops the running command · `!kill` force-kills it · `!reset` starts a new shell\n"
        "• No full-screen programs (nano, top, htop). Use e.g. `top -bn1`, `tail -n 50 file`, "
        "`apt-get install -y …`\n"
        "• Each result shows **✔ exit 0** (success) or **✖ exit N** and the current folder"
    ) % getpass.getuser())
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
         [H] + bc("settings", "changelog", "status-line", "admin-role", "shell", "shell-user", "update")),
        ("info", "\U0001F4CA", "Server info & stats", "Is it up, who's on, how to join, player stats and leaderboards",
         g("status", "players", "info", "stats", "top")),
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
    MC = bot.cfg.mc_command

    def mcc(*names):
        return ["%s %s" % (MC, x) for x in names]
    if bot.mc is not None:
        HELP_CATEGORIES.extend([
            ("mc", "⛏", "Minecraft info & stats", "Is it up, who's on, how to join, player stats and leaderboards",
             mcc("status", "players", "info", "stats", "top")),
            ("mcgame", "\U0001F3AE", "Minecraft world", "Difficulty, game rules, saving, and the server console",
             mcc("world difficulty", "world rule", "world save", "cmd")),
            ("mcplayers", "\U0001F465", "Minecraft players", "Whitelist, kick, ban, announce and operators",
             mcc("whitelist add", "whitelist remove", "whitelist list", "whitelist on", "whitelist off", "kick", "ban",
                 "unban", "announce", "op")),
            ("mcserver", "\U0001F5A5", "Minecraft server", "Start, stop, update, backups, check-up and channels",
             mcc("server", "update", "diagnose", "backup now", "backup list", "backup keep", "backup restore",
                 "setup console", "setup chat", "setup info", "setup backups"))])
    LC = bot.cfg.lol_command
    LOL_CMDS = ["%s %s" % (LC, x) for x in ("champion", "item", "random", "teams", "patch", "profile", "live",
                                             "rotation", "link", "leaderboard", "unlink-user")]
    if bot.cfg.lol_enabled:
        HELP_CATEGORIES.append(("lol", "\u2694", "League of Legends",
                                "Champions, items, custom teams, ranks, live games, leaderboard", LOL_CMDS))
    OWNER_CMDS = set(g("backup restore")) | set(mcc("backup restore"))
    # owner-level commands that affect every server: only the bot's owner / home server owner
    GLOBAL_CMDS = OWNER_CMDS | {"%s %s" % (B, x) for x in ("update", "shell", "shell-user", "status-line")}
    EVERYONE_CMDS = {H, "%s settings" % B} | set(g("status", "players", "info", "slap", "stats", "top")) | set(LOL_CMDS[:-1])
    EVERYONE_CMDS |= set(mcc("status", "players", "info", "stats", "top"))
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

    MC_CONSOLE = [
        ("list", "who is online"),
        ("save-all", "save the world right now"),
        ("say hello", "message everyone in game"),
        ("worldborder set 10000", "limit the size of the world"),
        ("time query day", "which day it is"),
        ("help", "every command of the game"),
    ]

    def help_level(path):
        if path in EVERYONE_CMDS:
            return "all"
        if path.startswith(("%s setup " % N, "%s " % B, "%s setup " % MC)) or path in OWNER_CMDS or path == "%s op" % MC:
            return "owner"
        return "all" if path in EVERYONE_CMDS else "admin"

    def help_allowed(user, level, path=""):
        if level == "owner" and path in GLOBAL_CMDS:
            return bot.is_owner(user) or (path.endswith("status-line") and bot.is_home_admin(user))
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
            if key == "mc":
                game_extras()
                e.add_field(name="\u2501\u2501 ⛏ Minecraft server \u2501\u2501", inline=False,
                            value="Everything for the Minecraft server, under `/%s`" % MC)
            if key == "lol":
                game_extras()
                e.add_field(name="\u2501\u2501 \u2694 League of Legends \u2501\u2501", inline=False,
                            value="Champions, teams and ranks, under `/%s`" % LC)
            have = [p for p in paths if p in cmds]
            mine = sum(1 for p in have if help_allowed(user, help_level(p), p))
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
        if key == "mcconsole":
            e = discord.Embed(title="\U0001F4BB Minecraft console commands", color=TEAL, description=(
                "Type these in the Minecraft console channel, or use `/%s cmd <command>` \U0001F512.\n\n" % MC + "\n".join(
                    "`%s`\n ↳ %s" % (c, d) for c, d in MC_CONSOLE)))
            e.set_footer(text="No / in front needed · bot v%s" % BOT_VERSION)
            return e
        if key == "auto":
            here = bot.gs(getattr(user, "guild", None))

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
            rows = [(here.console_channel, "console", "live server log; admins type game commands here"),
                    (here.chat_channel, "chat", "talk with players in game"),
                    (here.shell_channel, "shell", "a shell on the server (owner only)"),
                    (here.info_channel, "info", "live display: address, password, players, stats"),
                    (here.backup_channel, "backups", "world backup reports and files")]
            if bot.mc is not None:
                rows += [(here.mc_console_channel, "Minecraft console", "live Minecraft log; admins type commands here"),
                         (here.mc_chat_channel, "Minecraft chat", "talk with Minecraft players"),
                         (here.mc_info_channel, "Minecraft info", "live display: address, players, stats"),
                         (here.mc_backup_channel, "Minecraft backups", "Minecraft backup reports and files")]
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
                lock = "" if help_allowed(user, level, p) else " *(not for you)*"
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
            if bot.mc is not None:
                options.insert(-1, discord.SelectOption(label="Minecraft console commands", value="mcconsole",
                                                        emoji="\U0001F4BB", description="Handy commands for /%s cmd" % MC))
            self.select = discord.ui.Select(placeholder="\U0001F4DA Pick a category…", options=options)
            self.select.callback = self.pick
            self.add_item(self.select)

        async def pick(self, inter: discord.Interaction):
            key = self.select.values[0]
            e = help_overview(inter.user) if key == "home" else help_category(inter.user, key)
            await inter.response.edit_message(embed=e, view=self)

    @bot.tree.command(name=H, description="All commands of this bot by category, with a menu to browse them")
    @app_commands.describe(category="Jump straight to a category")
    @app_commands.choices(category=[app_commands.Choice(name=t, value=k) for k, _, t, _, _ in HELP_CATEGORIES] + [
        app_commands.Choice(name="Game console commands", value="console")] + ([
        app_commands.Choice(name="Minecraft console commands", value="mcconsole")] if bot.mc is not None else []) + [
        app_commands.Choice(name="Channels & automatic", value="auto")])
    async def help_cmd(inter: discord.Interaction, category: Optional[app_commands.Choice[str]] = None):
        if not bot.is_trusted(inter.guild):
            # a Discord server without the bot's owner: only the public commands exist there
            e = help_category(inter.user, "lol") if bot.cfg.lol_enabled else info_embed(
                "\U0001F916 Help", "This bot's commands work in its own server.")
            await inter.response.send_message(embed=e, ephemeral=True)
            return
        e = help_category(inter.user, category.value) if category else help_overview(inter.user)
        await inter.response.send_message(embed=e, view=HelpMenu(inter.user), ephemeral=True)

    bot.help_commands = help_commands
    bot.help_categories = HELP_CATEGORIES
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

    @backup.command(name="list", description="Show the world backups kept on the server (admin)")
    async def backup_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        items = list_backups(bot.cfg)
        if not items:
            await inter.response.send_message(embed=info_embed("\U0001F4BE World backups", "No backups yet. Make one with "
                                                               "`/%s backup now`." % N), ephemeral=True)
            return
        rows = [backup_label(b) for b in items[:25]]
        total = sum(b["size"] for b in items)
        await inter.response.send_message(embed=info_embed(
            "\U0001F4BE World backups (%d, %s)" % (len(items), human_size(total)), "\n".join(rows),
            footer="\U0001F4CC = kept forever · every %gh · newest %d kept + one per day for a week · %s" % (
                bot.cfg.backup_hours, bot.cfg.backup_keep, backup_folder(bot.cfg))), ephemeral=True)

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
# --------------------------------------------------------------------------- /lol: League of Legends
# Game data (champions, items, patch) comes from Riot's public Data Dragon: no key needed.
# Player data (profile, rank, live game, rotation, leaderboard) needs RIOT_API_KEY.

DDRAGON = "https://ddragon.leagueoflegends.com"
LOL_PLATFORMS = {  # platform -> (regional routing, friendly name)
    "euw1": ("europe", "EU West"), "eun1": ("europe", "EU Nordic & East"), "tr1": ("europe", "Turkey"),
    "ru": ("europe", "Russia"), "me1": ("europe", "Middle East"), "na1": ("americas", "North America"),
    "br1": ("americas", "Brazil"), "la1": ("americas", "LAN"), "la2": ("americas", "LAS"),
    "kr": ("asia", "Korea"), "jp1": ("asia", "Japan"), "oc1": ("sea", "Oceania"), "sg2": ("sea", "Singapore"),
    "ph2": ("sea", "Philippines"), "th2": ("sea", "Thailand"), "tw2": ("sea", "Taiwan"), "vn2": ("sea", "Vietnam"),
}
LOL_ROLES = ["Top", "Jungle", "Mid", "ADC", "Support"]
LOL_CLASSES = ["Assassin", "Fighter", "Mage", "Marksman", "Support", "Tank"]
LOL_TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER",
             "CHALLENGER"]
LOL_TIER_EMOJI = {"IRON": "⚫", "BRONZE": "\U0001F7E4", "SILVER": "⚪", "GOLD": "\U0001F7E1",
                  "PLATINUM": "\U0001F7E2", "EMERALD": "\U0001F49A", "DIAMOND": "\U0001F48E", "MASTER": "\U0001F7E3",
                  "GRANDMASTER": "\U0001F534", "CHALLENGER": "\U0001F3C6"}
LOL_QUEUES = {400: "Normal Draft", 420: "Ranked Solo/Duo", 430: "Normal Blind", 440: "Ranked Flex", 450: "ARAM",
              480: "Swiftplay", 490: "Quickplay", 700: "Clash", 900: "ARURF", 1700: "Arena", 1900: "URF"}
LOL_GOLD = 0xC8AA6E
OPGG_REGION = {"euw1": "euw", "eun1": "eune", "na1": "na", "kr": "kr", "br1": "br", "jp1": "jp", "la1": "lan",
               "la2": "las", "oc1": "oce", "tr1": "tr", "ru": "ru", "me1": "me", "sg2": "sg", "ph2": "ph",
               "th2": "th", "tw2": "tw", "vn2": "vn"}
HTML_TAG_RE = re.compile(r"<br\s*/?>|<[^>]+>")
RIOT_ID_RE = re.compile(r"^\s*(.{3,16}?)\s*#\s*([A-Za-z0-9]{2,5})\s*$")


class RiotError(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


def lol_text(html, limit=None):
    """Data Dragon descriptions are HTML: make them plain Discord text."""
    text = HTML_TAG_RE.sub(lambda m: "\n" if m.group(0).lower().startswith("<br") else "", html or "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if limit and len(text) > limit:
        text = text[:limit - 1].rsplit(" ", 1)[0] + "…"
    return text


def lol_rank(entry):
    if not entry:
        return "Unranked"
    tier = entry["tier"]
    division = "" if tier in ("MASTER", "GRANDMASTER", "CHALLENGER") else " " + entry.get("rank", "")
    games = entry.get("wins", 0) + entry.get("losses", 0)
    wr = " · %d%% WR" % round(100 * entry["wins"] / games) if games else ""
    return "%s **%s%s** · %d LP%s · %dW %dL" % (LOL_TIER_EMOJI.get(tier, ""), tier.title(), division,
                                                 entry.get("leaguePoints", 0), wr, entry.get("wins", 0),
                                                 entry.get("losses", 0))


def lol_rank_score(entry):
    """Sortable number for a ranked entry (higher = better)."""
    if not entry:
        return -1
    div = {"IV": 0, "III": 1, "II": 2, "I": 3}.get(entry.get("rank"), 0)
    return LOL_TIERS.index(entry["tier"]) * 10000 + div * 1000 + entry.get("leaguePoints", 0)


class LolData:
    """Data Dragon (public) + Riot API (with a key), with caching and a rate limit."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.version = None
        self.champions = {}          # lower-case name or id -> summary dict
        self.by_key = {}             # numeric key -> summary dict
        self.items = None
        self._loaded_at = 0.0
        self._details = {}
        self._lock = asyncio.Lock()
        self._riot_calls = collections.deque()
        self._cache = {}
        self.key_problem = None      # set when Riot says the key is wrong or expired

    # ---- plain HTTP (in a thread, like the rest of the bot)
    @staticmethod
    def fetch_json(url, headers=None, timeout=15):
        import urllib.error
        import urllib.request

        def get():
            req = urllib.request.Request(url, headers=dict({"User-Agent": "7dtd-discord-bot"}, **(headers or {})))
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                raise RiotError(ex.code, "HTTP %d" % ex.code) from None
        return asyncio.get_running_loop().run_in_executor(None, get)

    # ---- Data Dragon
    async def load(self, force=False):
        if self.champions and not force and time.time() - self._loaded_at < 6 * 3600:
            return
        async with self._lock:
            if self.champions and not force and time.time() - self._loaded_at < 6 * 3600:
                return
            versions = await self.fetch_json(DDRAGON + "/api/versions.json")
            version = versions[0]
            data = await self.fetch_json("%s/cdn/%s/data/%s/champion.json" % (DDRAGON, version, self.cfg.lol_language))
            champs, by_key = {}, {}
            for c in data["data"].values():
                champs[c["name"].lower()] = champs[c["id"].lower()] = c
                by_key[str(c["key"])] = c
            if version != self.version:
                self._details, self.items = {}, None
            self.version, self.champions, self.by_key, self._loaded_at = version, champs, by_key, time.time()

    def champion_list(self):
        return sorted({c["name"]: c for c in self.champions.values()}.values(), key=lambda c: c["name"])

    def find_champion(self, text):
        t = re.sub(r"[^a-z0-9]", "", (text or "").lower())
        exact = [c for c in self.champion_list() if re.sub(r"[^a-z0-9]", "", c["name"].lower()) == t or
                 c["id"].lower() == t]
        if exact:
            return exact[0]
        starts = [c for c in self.champion_list() if re.sub(r"[^a-z0-9]", "", c["name"].lower()).startswith(t)]
        return starts[0] if t and starts else None

    async def champion(self, champ_id):
        if champ_id not in self._details:
            data = await self.fetch_json("%s/cdn/%s/data/%s/champion/%s.json" % (
                DDRAGON, self.version, self.cfg.lol_language, champ_id))
            self._details[champ_id] = data["data"][champ_id]
        return self._details[champ_id]

    async def load_items(self):
        await self.load()
        if self.items is None:
            data = await self.fetch_json("%s/cdn/%s/data/%s/item.json" % (DDRAGON, self.version, self.cfg.lol_language))
            items = {}
            for iid, it in data["data"].items():
                if not it.get("gold", {}).get("purchasable", True) or not it.get("maps", {}).get("11", True):
                    continue              # not buyable on Summoner's Rift
                it["id"] = iid
                items.setdefault(it["name"].lower(), it)
            self.items = items
        return self.items

    def icon(self, champ):
        return "%s/cdn/%s/img/champion/%s" % (DDRAGON, self.version, champ["image"]["full"])

    @staticmethod
    def splash(champ_id, skin=0):
        return "%s/cdn/img/champion/splash/%s_%d.jpg" % (DDRAGON, champ_id, skin)

    # ---- Riot API (needs RIOT_API_KEY)
    def platform(self, region=None):
        p = (region or self.cfg.lol_region or "euw1").lower()
        return p if p in LOL_PLATFORMS else "euw1"

    async def _rate_limit(self):
        """Personal/development keys allow 20 calls per second and 100 per 2 minutes: stay under that."""
        while True:
            now = time.monotonic()
            while self._riot_calls and now - self._riot_calls[0] > 120:
                self._riot_calls.popleft()
            last_second = sum(1 for t in self._riot_calls if now - t < 1)
            if len(self._riot_calls) < 95 and last_second < 18:
                self._riot_calls.append(now)
                return
            if len(self._riot_calls) >= 95:
                raise RiotError(429, "busy")
            await asyncio.sleep(0.2)

    async def riot(self, host, path, max_age=60):
        if not self.cfg.riot_key:
            raise RiotError(0, "no key")
        url = "https://%s.api.riotgames.com%s" % (host, path)
        hit = self._cache.get(url)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        await self._rate_limit()
        try:
            data = await self.fetch_json(url, {"X-Riot-Token": self.cfg.riot_key})
        except RiotError as ex:
            if ex.status in (401, 403):
                self.key_problem = time.time()
            raise
        self.key_problem = None
        self._cache[url] = (time.monotonic(), data)
        if len(self._cache) > 3000:
            self._cache.clear()
        return data

    async def account(self, riot_id, region=None):
        m = RIOT_ID_RE.match(riot_id or "")
        if not m:
            raise RiotError(400, "Use your Riot ID with the tag, like **Faker#KR1**.")
        regional = LOL_PLATFORMS[self.platform(region)][0]
        regional = "asia" if regional == "sea" else regional       # account-v1 isn't on the sea cluster
        from urllib.parse import quote as q
        return await self.riot(regional, "/riot/account/v1/accounts/by-riot-id/%s/%s" % (
            q(m.group(1), safe=""), q(m.group(2), safe="")), max_age=3600)

    async def ranked(self, puuid, region=None):
        entries = await self.riot(self.platform(region), "/lol/league/v4/entries/by-puuid/%s" % puuid, max_age=300)
        return {e.get("queueType"): e for e in entries}


def register_lol(bot, k):
    cfg = bot.cfg
    if not cfg.lol_enabled:
        return
    require, by = k.require, k.by
    lol = app_commands.Group(name=cfg.lol_command, description="League of Legends: champions, teams, ranks and more",
                             guild_only=True)
    bot.tree.add_command(lol)
    bot.lol = data = LolData(cfg)
    links_file = os.path.join(APP_DIR, "lol-links.json")
    L = cfg.lol_command

    def links():
        try:
            with open(links_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_links(d):
        tmp = links_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, links_file)

    def riot_problem(ex):
        """A RiotError -> an embed that tells the user (and admins) what to do."""
        if ex.status == 0:
            return err_embed("This needs a Riot API key, and none is set up yet. Ask an admin: it's free at "
                             "developer.riotgames.com, then `RIOT_API_KEY=` in the bot's config.env.",
                             "Not set up")
        if ex.status in (401, 403):
            return err_embed("Riot didn't accept the bot's API key (development keys expire after 24 hours). "
                             "An admin needs to put a new key in `RIOT_API_KEY=`.", "Riot key expired")
        if ex.status == 404:
            return err_embed("Riot couldn't find that. Check the Riot ID (name **and** #tag) and the region.",
                             "Not found")
        if ex.status == 429:
            return err_embed("Lots of people are asking right now. Try again in a minute.", "⏳ Busy")
        if ex.status == 400:
            return err_embed(str(ex), "Riot ID needed")
        return err_embed("Riot's servers didn't answer (%s). Try again in a moment." % ex, "Riot unavailable")

    async def ensure_data(inter):
        try:
            await data.load()
            return True
        except Exception as ex:
            log.warning("Data Dragon unavailable: %s", ex)
            msg = err_embed("Couldn't reach Riot's game data right now. Try again in a moment.", "Riot unavailable")
            if inter.response.is_done():
                await inter.followup.send(embed=msg, ephemeral=True)
            else:
                await inter.response.send_message(embed=msg, ephemeral=True)
            return False

    async def champion_autocomplete(inter, current):
        try:
            await asyncio.wait_for(data.load(), 2.5)
        except Exception:
            return []
        cur = re.sub(r"[^a-z0-9]", "", current.lower())
        names = [c["name"] for c in data.champion_list()]
        first = [n for n in names if re.sub(r"[^a-z0-9]", "", n.lower()).startswith(cur)]
        rest = [n for n in names if cur in re.sub(r"[^a-z0-9]", "", n.lower()) and n not in first]
        return [app_commands.Choice(name=n, value=n) for n in (first + rest)[:25]]

    async def item_autocomplete(inter, current):
        try:
            items = await asyncio.wait_for(data.load_items(), 2.5)
        except Exception:
            return []
        cur = current.lower()
        names = sorted({it["name"] for it in items.values() if cur in it["name"].lower()})
        return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names[:25]]

    region_choices = [app_commands.Choice(name="%s (%s)" % (v[1], p.upper()), value=p)
                      for p, v in list(LOL_PLATFORMS.items())[:25]]

    async def resolve_target(inter, riot_id, region):
        """Riot ID typed, or the Riot ID the user linked. -> (account, platform) or None (already answered)."""
        if not riot_id:
            mine = links().get(str(inter.user.id))
            if not mine:
                await inter.followup.send(embed=err_embed(
                    "Type a Riot ID (like **Faker#KR1**), or link yours once with `/%s link`." % L, "Who?"))
                return None
            riot_id, region = riot_id or mine["riot_id"], region or mine.get("region")
        try:
            account = await data.account(riot_id, region)
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return None
        return account, data.platform(region)

    # ---------------- game data (no key needed)
    @lol.command(name="champion", description="A champion's abilities, tips and build links")
    @app_commands.describe(name="Champion name")
    @app_commands.autocomplete(name=champion_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def champion(inter: discord.Interaction, name: str):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        c = data.find_champion(name)
        if not c:
            await inter.followup.send(embed=err_embed("No champion called **%s**." % esc(name), "Unknown champion"))
            return
        d = await data.champion(c["id"])
        e = discord.Embed(title="%s, %s" % (d["name"], d["title"]), color=LOL_GOLD,
                          description="*%s*" % lol_text(d.get("blurb"), 300))
        e.set_thumbnail(url=data.icon(d))
        info = d.get("info", {})
        e.add_field(name="Class", value=" · ".join(d.get("tags", [])) or "?")
        e.add_field(name="Difficulty", value="⭐" * max(1, round(info.get("difficulty", 0) / 2)) or "?")
        e.add_field(name="Resource", value=d.get("partype") or "none")
        p = d.get("passive", {})
        lines = ["**Passive · %s**: %s" % (p.get("name", "?"), lol_text(p.get("description"), 180))]
        for key, s in zip("QWER", d.get("spells", [])):
            cd = "/".join(str(x).rstrip("0").rstrip(".") if isinstance(x, float) else str(x)
                          for x in s.get("cooldown", [])[:5])
            lines.append("**%s · %s**%s: %s" % (key, s.get("name", "?"), " (%ss)" % cd if cd else "",
                                                lol_text(s.get("description"), 180)))
        e.add_field(name="Abilities", value="\n".join(lines)[:1024], inline=False)
        tips = d.get("allytips", [])[:2]
        if tips:
            e.add_field(name="\U0001F4A1 Tips", value="\n".join("• " + lol_text(t, 200) for t in tips)[:1024],
                        inline=False)
        against = d.get("enemytips", [])[:2]
        if against:
            e.add_field(name="⚔ Playing against", inline=False,
                        value="\n".join("• " + lol_text(t, 200) for t in against)[:1024])
        slug = re.sub(r"[^a-z0-9]", "", d["id"].lower())
        e.add_field(name="\U0001F6E0 Builds & runes", inline=False, value=(
            "[u.gg](https://u.gg/lol/champions/%s/build) · [op.gg](https://www.op.gg/champions/%s/build) · "
            "[mobalytics](https://mobalytics.gg/lol/champions/%s/build)" % (slug, slug, slug)))
        e.set_image(url=data.splash(d["id"]))
        e.set_footer(text="Patch data %s" % data.version)
        await inter.followup.send(embed=e)

    @lol.command(name="item", description="What an item does and what it costs")
    @app_commands.describe(name="Item name")
    @app_commands.autocomplete(name=item_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def item(inter: discord.Interaction, name: str):
        await inter.response.defer()
        try:
            items = await data.load_items()
        except Exception:
            await ensure_data(inter)
            return
        it = items.get(name.lower()) or next((v for n, v in items.items() if name.lower() in n), None)
        if not it:
            await inter.followup.send(embed=err_embed("No item called **%s**." % esc(name), "Unknown item"))
            return
        gold = it.get("gold", {})
        e = discord.Embed(title=it["name"], color=LOL_GOLD, description=lol_text(it.get("description"), 1500))
        e.set_thumbnail(url="%s/cdn/%s/img/item/%s.png" % (DDRAGON, data.version, it["id"]))
        e.add_field(name="\U0001FA99 Cost", value="%d gold (sells for %d)" % (gold.get("total", 0), gold.get("sell", 0)))
        by_id = {v["id"]: v["name"] for v in items.values()}
        parts = [by_id[i] for i in it.get("from", []) if i in by_id]
        if parts:
            e.add_field(name="Built from", value=", ".join(parts)[:1024])
        into = sorted({by_id[i] for i in it.get("into", []) if i in by_id})
        if into:
            e.add_field(name="Builds into", value=", ".join(into)[:1024], inline=False)
        e.set_footer(text="Patch data %s" % data.version)
        await inter.followup.send(embed=e)

    @lol.command(name="patch", description="The current League of Legends patch")
    async def patch(inter: discord.Interaction):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        await inter.followup.send(embed=discord.Embed(
            title="\U0001F4DC Current patch", color=LOL_GOLD, description=(
                "Game data version **%s** · %d champions\n\n"
                "[Read the patch notes](https://www.leagueoflegends.com/en-us/news/tags/patch-notes/)") % (
                data.version, len(data.champion_list()))))

    @lol.command(name="random", description="Can't decide? Get a random champion (and lane)")
    @app_commands.describe(champion_class="Only champions of this class", lane="Also pick a random lane")
    @app_commands.choices(champion_class=[app_commands.Choice(name=c, value=c) for c in LOL_CLASSES])
    async def random_champ(inter: discord.Interaction, champion_class: Optional[app_commands.Choice[str]] = None,
                           lane: bool = False):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        pool = [c for c in data.champion_list() if not champion_class or champion_class.value in c.get("tags", [])]
        c = random.choice(pool)
        role = random.choice(LOL_ROLES) if lane else None
        e = discord.Embed(title="\U0001F3B2 %s%s" % (c["name"], " · %s" % role if role else ""), color=LOL_GOLD,
                          description="*%s*\n%s" % (c["title"], " · ".join(c.get("tags", []))))
        e.set_thumbnail(url=data.icon(c))
        e.set_footer(text="for %s · /%s champion %s for more" % (inter.user.display_name, L, c["name"]))
        await inter.followup.send(embed=e)

    # ---------------- team maker (customs with friends)
    def make_teams(names, roles, champs):
        names = names[:]
        random.shuffle(names)
        half = (len(names) + 1) // 2
        teams = [names[:half], names[half:]]
        pool = data.champion_list()[:]
        random.shuffle(pool)
        out = []
        for team in teams:
            lanes = random.sample(LOL_ROLES, len(LOL_ROLES)) if roles else []
            rows = []
            for i, n in enumerate(team):
                extra = []
                if roles:
                    extra.append(lanes[i] if i < len(lanes) else "Fill")
                if champs and data.champion_list():
                    if not pool:  # more players than champions: start a new shuffled pool
                        pool = random.sample(data.champion_list(), len(data.champion_list()))
                    extra.append(pool.pop()["name"])
                rows.append("**%s**%s" % (esc(n), " · " + " · ".join(extra) if extra else ""))
            out.append(rows)
        return out

    class TeamsView(discord.ui.View):
        def __init__(self, owner_id, names, roles, champs):
            super().__init__(timeout=1800)
            self.owner_id, self.names, self.roles, self.champs = owner_id, names, roles, champs

        def render(self):
            blue, red = make_teams(self.names, self.roles, self.champs)
            e = discord.Embed(title="⚔ Custom game teams", color=LOL_GOLD,
                              description="%d players%s%s" % (len(self.names), " · random lanes" if self.roles else "",
                                                             " · random champions" if self.champs else ""))
            e.add_field(name="\U0001F535 Blue team", value="\n".join(blue) or "-")
            e.add_field(name="\U0001F534 Red team", value="\n".join(red) or "-")
            e.set_footer(text="Press Reroll for new teams")
            return e

        @discord.ui.button(label="Reroll", emoji="\U0001F501", style=discord.ButtonStyle.secondary)
        async def reroll(self, inter: discord.Interaction, button: discord.ui.Button):
            if inter.user.id != self.owner_id and not bot.is_admin(inter.user):
                await inter.response.send_message(embed=err_embed("Only the person who made these teams can reroll."),
                                                  ephemeral=True)
                return
            await inter.response.edit_message(embed=self.render(), view=self)

    @lol.command(name="teams", description="Split the people in your voice channel into two random teams")
    @app_commands.describe(players="Names to use instead (comma separated); empty = everyone in your voice channel",
                           lanes="Give everyone a random lane", champions="Give everyone a random champion")
    async def teams(inter: discord.Interaction, players: Optional[str] = None, lanes: bool = True,
                    champions: bool = False):
        if players:
            names = [n.strip() for n in players.split(",") if n.strip()]
        else:
            voice = getattr(getattr(inter.user, "voice", None), "channel", None)
            if not voice:
                await inter.response.send_message(embed=err_embed(
                    "Join a voice channel first, or list the players: `players: Ann, Bob, Cas, …`", "Who's playing?"),
                    ephemeral=True)
                return
            names = [m.display_name for m in voice.members if not m.bot]
        names = list(dict.fromkeys(names))[:20]
        if len(names) < 2:
            await inter.response.send_message(embed=err_embed("You need at least 2 players for teams."),
                                              ephemeral=True)
            return
        if champions:
            await inter.response.defer()
            if not await ensure_data(inter):
                return
        view = TeamsView(inter.user.id, names, lanes, champions)
        if inter.response.is_done():
            await inter.followup.send(embed=view.render(), view=view)
        else:
            await inter.response.send_message(embed=view.render(), view=view)

    # ---------------- player data (Riot API key)
    @lol.command(name="link", description="Link your Riot ID, so /lol profile and the leaderboard know you")
    @app_commands.describe(riot_id="Your Riot ID with tag, like Faker#KR1", region="Your server",
                           unlink="True = remove your linked Riot ID")
    @app_commands.choices(region=region_choices)
    async def link(inter: discord.Interaction, riot_id: Optional[str] = None,
                   region: Optional[app_commands.Choice[str]] = None, unlink: bool = False):
        uid = str(inter.user.id)
        if unlink:
            d = links()
            had = d.pop(uid, None)
            save_links(d)
            await inter.response.send_message(embed=ok_embed("Riot ID unlinked") if had else info_embed(
                "Nothing to unlink", "You haven't linked a Riot ID."), ephemeral=True)
            return
        if not riot_id:
            now = links().get(uid)
            await inter.response.send_message(embed=info_embed("\U0001F517 Link your Riot ID", (
                "%sType your Riot ID **with the tag** in the `riot_id` option:\n`/%s link riot_id:Faker#KR1`\n\n"
                "You find it in the League client under your profile name. Not on %s? Also pick `region`.\n"
                "To remove it: `/%s link unlink:True`") % (
                "You're linked as **%s** (%s).\n\n" % (esc(now["riot_id"]), now.get("region", "").upper()) if now else "",
                L, cfg.lol_region.upper(), L)), ephemeral=True)
            return
        if not RIOT_ID_RE.match(riot_id):
            await inter.response.send_message(embed=err_embed("Use your Riot ID with the tag, like **Faker#KR1**."),
                                              ephemeral=True)
            return
        await inter.response.defer(ephemeral=True)
        plat = region.value if region else cfg.lol_region
        name = riot_id.strip()
        if cfg.riot_key:
            try:
                acc = await data.account(riot_id, plat)
                name = "%s#%s" % (acc["gameName"], acc["tagLine"])
            except RiotError as ex:
                await inter.followup.send(embed=riot_problem(ex), ephemeral=True)
                return
        d = links()                                   # read again: others may have linked meanwhile
        guilds = set(d.get(uid, {}).get("guilds", []))
        if inter.guild_id:
            guilds.add(inter.guild_id)
        d[uid] = {"riot_id": name, "region": plat, "guilds": sorted(guilds)}
        save_links(d)
        await inter.followup.send(embed=ok_embed("Riot ID linked", "You're **%s** (%s). `/%s profile` now shows you, "
                                                 "and you're on `/%s leaderboard`." % (
                                                     esc(name), plat.upper(), L, L)), ephemeral=True)

    @lol.command(name="profile", description="Rank, level, best champions and recent games of a player")
    @app_commands.describe(riot_id="Riot ID like Faker#KR1 (empty = your linked one)", region="Their server")
    @app_commands.choices(region=region_choices)
    @app_commands.checks.cooldown(2, 20, key=lambda i: i.user.id)
    async def profile(inter: discord.Interaction, riot_id: Optional[str] = None,
                      region: Optional[app_commands.Choice[str]] = None):
        await inter.response.defer()
        target = await resolve_target(inter, riot_id, region.value if region else None)
        if not target:
            return
        acc, plat = target
        regional = LOL_PLATFORMS[plat][0]
        try:
            await data.load()
            summ = await data.riot(plat, "/lol/summoner/v4/summoners/by-puuid/%s" % acc["puuid"], max_age=600)
            ranked = await data.ranked(acc["puuid"], plat)
            mastery = await data.riot(plat, "/lol/champion-mastery/v4/champion-masteries/by-puuid/%s/top?count=3"
                                      % acc["puuid"], max_age=1800)
            ids = await data.riot(regional, "/lol/match/v5/matches/by-puuid/%s/ids?start=0&count=5" % acc["puuid"],
                                  max_age=120)
            matches = []
            for mid in ids[:5]:
                try:
                    matches.append(await data.riot(regional, "/lol/match/v5/matches/%s" % mid, max_age=86400))
                except RiotError as ex:
                    if ex.status == 429:
                        break
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return
        e = discord.Embed(title="%s #%s" % (acc["gameName"], acc["tagLine"]), color=LOL_GOLD,
                          description="Level **%s** · %s" % (summ.get("summonerLevel", "?"), LOL_PLATFORMS[plat][1]))
        if data.version and summ.get("profileIconId") is not None:
            e.set_thumbnail(url="%s/cdn/%s/img/profileicon/%s.png" % (DDRAGON, data.version, summ["profileIconId"]))
        e.add_field(name="Ranked Solo/Duo", value=lol_rank(ranked.get("RANKED_SOLO_5x5")), inline=False)
        e.add_field(name="Ranked Flex", value=lol_rank(ranked.get("RANKED_FLEX_SR")), inline=False)
        if mastery:
            e.add_field(name="\U0001F3C5 Best champions", inline=False, value="\n".join(
                "%s · level %s · %s pts" % (data.by_key.get(str(m["championId"]), {}).get("name", "?"),
                                           m.get("championLevel", "?"), format(m.get("championPoints", 0), ","))
                for m in mastery))
        rows = []
        for m in matches:
            info = m.get("info", {})
            me = next((p for p in info.get("participants", []) if p.get("puuid") == acc["puuid"]), None)
            if not me:
                continue
            rows.append("%s **%s** %d/%d/%d · %s · %dm" % (
                "\U0001F7E2" if me.get("win") else "\U0001F534", me.get("championName", "?"), me.get("kills", 0),
                me.get("deaths", 0), me.get("assists", 0), LOL_QUEUES.get(info.get("queueId"), info.get("gameMode", "")),
                info.get("gameDuration", 0) // 60))
        if rows:
            wins = sum(1 for r in rows if r.startswith("\U0001F7E2"))
            e.add_field(name="Last %d games (%d won)" % (len(rows), wins), value="\n".join(rows), inline=False)
        slug = "%s-%s" % (acc["gameName"], acc["tagLine"])
        from urllib.parse import quote as q
        e.add_field(name="More", inline=False, value="[op.gg](https://www.op.gg/summoners/%s/%s) · [u.gg](https://u.gg/lol"
                    "/profile/%s/%s/overview)" % (OPGG_REGION.get(plat, plat), q(slug), plat, q(slug.lower())))
        await inter.followup.send(embed=e)

    @lol.command(name="live", description="Is this player in a game right now? Shows both teams")
    @app_commands.describe(riot_id="Riot ID like Faker#KR1 (empty = your linked one)", region="Their server")
    @app_commands.choices(region=region_choices)
    @app_commands.checks.cooldown(2, 20, key=lambda i: i.user.id)
    async def live(inter: discord.Interaction, riot_id: Optional[str] = None,
                   region: Optional[app_commands.Choice[str]] = None):
        await inter.response.defer()
        target = await resolve_target(inter, riot_id, region.value if region else None)
        if not target:
            return
        acc, plat = target
        try:
            await data.load()
            game = await data.riot(plat, "/lol/spectator/v5/active-games/by-summoner/%s" % acc["puuid"], max_age=30)
        except RiotError as ex:
            if ex.status == 404:
                await inter.followup.send(embed=info_embed("\U0001F4A4 Not in a game",
                                                           "**%s#%s** isn't playing right now." % (
                                                               esc(acc["gameName"]), esc(acc["tagLine"]))))
                return
            await inter.followup.send(embed=riot_problem(ex))
            return
        minutes = max(0, int(game.get("gameLength", 0))) // 60
        e = discord.Embed(title="\U0001F534 LIVE · %s#%s" % (acc["gameName"], acc["tagLine"]), color=LOL_GOLD,
                          description="%s · %d min in" % (LOL_QUEUES.get(game.get("gameQueueConfigId"),
                                                                         game.get("gameMode", "Game")), minutes))
        for team_id, label in ((100, "\U0001F535 Blue team"), (200, "\U0001F534 Red team")):
            rows = []
            for p in game.get("participants", []):
                if p.get("teamId") != team_id:
                    continue
                champ = data.by_key.get(str(p.get("championId")), {}).get("name", "?")
                who = p.get("riotId") or "?"
                rows.append("%s **%s** · %s" % ("▶" if p.get("puuid") == acc["puuid"] else "•",
                                                esc(champ), esc(who)))
            if rows:
                e.add_field(name=label, value="\n".join(rows)[:1024])
        await inter.followup.send(embed=e)

    @lol.command(name="rotation", description="This week's free champions")
    async def rotation(inter: discord.Interaction):
        await inter.response.defer()
        try:
            await data.load()
            rot = await data.riot(data.platform(), "/lol/platform/v3/champion-rotations", max_age=3600)
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return
        except Exception:
            await ensure_data(inter)
            return
        names = sorted(data.by_key.get(str(i), {}).get("name", "?") for i in rot.get("freeChampionIds", []))
        await inter.followup.send(embed=discord.Embed(title="\U0001F193 Free champions this week", color=LOL_GOLD,
                                                      description=", ".join(names) or "none"))

    @lol.command(name="leaderboard", description="Ranked leaderboard of everyone here who linked their Riot ID")
    @app_commands.checks.cooldown(1, 30, key=lambda i: i.guild_id or 0)
    async def leaderboard(inter: discord.Interaction):
        await inter.response.defer()
        home = bot.cfg.home_guild
        entries = [(uid, v) for uid, v in links().items()        # only people who linked in this server
                   if inter.guild_id in v.get("guilds", [home])]
        if not entries:
            await inter.followup.send(embed=info_embed("\U0001F3C6 Leaderboard", (
                "Nobody linked a Riot ID yet. Use `/%s link` to join the leaderboard." % L)))
            return
        rows, failed = [], 0
        for uid, v in entries[:40]:                     # stays within the API key's limits
            try:
                acc = await data.account(v["riot_id"], v.get("region"))
                ranked = await data.ranked(acc["puuid"], v.get("region"))
            except RiotError as ex:
                if ex.status in (0, 401, 403):
                    await inter.followup.send(embed=riot_problem(ex))
                    return
                failed += 1
                continue
            solo = ranked.get("RANKED_SOLO_5x5")
            rows.append((lol_rank_score(solo), uid, v["riot_id"], solo))
        rows.sort(key=lambda r: r[0], reverse=True)
        medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
        lines = ["%s <@%s> · %s\n %s" % (medals[i] if i < 3 else "`#%d`" % (i + 1), uid, esc(rid), lol_rank(solo))
                 for i, (_, uid, rid, solo) in enumerate(rows[:20])]
        e = discord.Embed(title="\U0001F3C6 Ranked Solo/Duo leaderboard", color=LOL_GOLD,
                          description="\n".join(lines)[:EMBED_TEXT_LIMIT] or "No ranks found.")
        e.set_footer(text="%d linked player(s)%s · join with /%s link" % (
            len(entries), " · %d couldn't be loaded" % failed if failed else "", L))
        await inter.followup.send(embed=e)

    @lol.command(name="unlink-user", description="Remove someone else's linked Riot ID (admin)")
    async def unlink_user(inter: discord.Interaction, user: discord.User):
        if not await require(inter, bot.is_admin, "the admin role"):
            return
        d = links()
        gone = d.pop(str(user.id), None)
        save_links(d)
        await inter.response.send_message(embed=ok_embed("Unlinked" if gone else "Nothing to unlink",
                                                         "%s %s." % (user.mention, "is no longer on the leaderboard"
                                                                     if gone else "had no Riot ID linked"),
                                                         footer=by(inter)), ephemeral=True)

    bot.lol_group = lol
# --------------------------------------------------------------------------- Minecraft (Java edition) server
# The Minecraft server runs in its OWN container/machine. The bot reaches it over the network:
#   * RCON (MC_RCON_PORT)        console commands, player list, chat from Discord into the game
#   * server list ping (MC_PORT) online/offline, version, players, MOTD (works without any password)
#   * SSH (MC_SSH, MC_SSH_KEY)   the live log (chat, joins, deaths), start/stop/restart, backups, updates.
#     The bot's key may only run the server's `mcctl` tool (a forced command set up on the Minecraft side):
#       mcctl status | start | stop | restart | log [lines] | backup [tag] | backups | keep <name>
#             restore <name> | fetch <name> | players | update | properties | diag
# How the Minecraft server itself is installed is not part of this bot.

import json as _json
import struct

MC_LOG_RE = re.compile(r"^\[(?:\d{4}-\d\d-\d\d )?(\d\d:\d\d:\d\d)(?: (\w+))?\]:? (?:\[([^\]]*?)/(\w+)\]:? )?(.*)$")
MC_CHAT_RE = re.compile(r"^(?:\[Not Secure\] )?<([^<>]{1,40})> (.*)$")
MC_JOIN_RE = re.compile(r"^(\w{2,16}) (joined|left) the game")
MC_ADV_RE = re.compile(r"^(\w{2,16}) has (made the advancement|completed the challenge|reached the goal) \[(.+)\]$")
MC_DONE_RE = re.compile(r"^Done \(([\d.,]+)s\)! For help")
MC_STARTING_RE = re.compile(r"^Starting minecraft server version (.+)$")
MC_STOPPING_RE = re.compile(r"^Stopping (?:the )?server")
MC_LIST_RE = re.compile(r"There are (\d+) of a max(?: of)? (\d+) players online:?\s*(.*)", re.S)
MC_COLOR_RE = re.compile(r"\u00a7.")
MC_NAME_RE = re.compile(r"^\w{2,16}$")
MC_FAILED_RE = re.compile(r"<--\[HERE\]|^(?:No (?:player|entity|targets?) (?:was|were|matched)|That player does not exist|"
                          r"Unknown |Incorrect |Expected |Invalid |Can't |Cannot |Could not |Unable to |Nothing changed|"
                          r".* is not a valid|.* must not be |.* cannot support)", re.I)
MC_DEATH_WORDS = (
    "was slain", "was shot", "was killed", "drowned", " died", "blew up", "was blown up", "fell ", "fell off",
    "hit the ground", "burned", "went up in flames", "walked into", "tried to swim in lava", "was struck by lightning",
    "starved", "suffocated", "was squashed", "was squished", "was pricked", "was impaled", "was fireballed",
    "was pummeled", "was stung", "was poked", "froze to death", "was frozen", "withered away", "experienced kinetic",
    "discovered the floor was lava", "was obliterated", "was skewered", "was doomed", "was roasted",
    "didn't want to live", "left the confines", "was sniped", "was speared", "went off with a bang", "was crushed",
    "was burned", "was burnt", "was killed by", "was smashed", "was stomped",
)
MC_NOT_DEATH = ("lost connection", "logged in with entity", "issued server command", "moved too quickly",
                "moved wrongly", "was kicked", "joined the game", "left the game", "has made the advancement",
                "has completed the challenge", "has reached the goal")
MC_STATE_LOOK = {
    "ready": ("\U0001F7E2 Online", GREEN), "starting": ("\U0001F7E1 Starting…", YELLOW),
    "stopping": ("\U0001F7E0 Stopping…", ORANGE), "offline": ("⚫ Offline", SLATE),
    "crashed": ("\U0001F534 Crashed", RED), "unknown": ("❔ Can't reach it", SLATE),
}
MC_DIAGNOSE_SYSTEM = (
    "You help the owner of a Minecraft Java Edition server (Paper or vanilla) that runs in its own Proxmox "
    "container. A Discord bot talks to it through RCON and an SSH key that may only run the `mcctl` tool. "
    "You get a status report with the service state, resources and recent log errors. Explain in plain, "
    "friendly language what is wrong (or that nothing is), the most likely cause, and concrete steps to fix it. "
    "The owner is not a Linux expert: give exact commands for the Proxmox shell where useful "
    "(the container's shell is `pct enter <id>`; the server lives in /opt/minecraft; the tool is `mcctl`; "
    "the service is `minecraft`). Keep it short: at most about 250 words, Discord markdown, no tables."
)


def mc_clean(text):
    return MC_COLOR_RE.sub("", text or "")


class Rcon:
    """Minimal async Minecraft RCON client (one command at a time)."""

    def __init__(self, host, port, password):
        self.host, self.port, self.password = host, port, password
        self.reader = self.writer = None
        self.lock = asyncio.Lock()
        self._id = 0
        self.connected = False
        self.last_error = ""

    async def _packet(self, kind, body):
        self._id = (self._id % 2000000000) + 1
        data = struct.pack("<ii", self._id, kind) + body.encode("utf-8") + b"\x00\x00"
        self.writer.write(struct.pack("<i", len(data)) + data)
        await self.writer.drain()
        return self._id

    async def _read(self, timeout):
        head = await asyncio.wait_for(self.reader.readexactly(4), timeout)
        size = struct.unpack("<i", head)[0]
        if size < 10 or size > 1 << 20:
            raise ConnectionError("bad RCON packet")
        data = await asyncio.wait_for(self.reader.readexactly(size), timeout)
        rid, kind = struct.unpack("<ii", data[:8])
        return rid, kind, data[8:-2].decode("utf-8", "replace")

    def close(self):
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
        self.reader = self.writer = None
        self.connected = False

    async def _connect(self):
        self.close()
        if not self.password:
            raise ConnectionError("no RCON password set (MC_RCON_PASSWORD)")
        self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
        await self._packet(3, self.password)
        while True:
            rid, kind, _ = await self._read(5)
            if kind == 2:
                break
        if rid == -1:
            self.close()
            raise PermissionError("the RCON password was rejected")
        self.connected = True

    async def command(self, cmd, timeout=10):
        """-> the answer text. Raises ConnectionError / PermissionError / asyncio.TimeoutError."""
        async with self.lock:
            for attempt in (1, 2):
                fresh = not self.connected
                try:
                    if fresh:
                        await self._connect()
                    want = await self._packet(2, cmd)
                    parts = []
                    rid, _, body = await self._read(timeout)
                    while rid != want:
                        rid, _, body = await self._read(timeout)
                    parts.append(body)
                    while len(body.encode("utf-8")) >= 4000:     # long answers come in 4096-byte pieces
                        try:
                            _, _, body = await self._read(0.3)
                        except asyncio.TimeoutError:
                            break
                        parts.append(body)
                    self.last_error = ""
                    return mc_clean("".join(parts))
                except PermissionError as ex:
                    self.last_error = str(ex)
                    raise
                except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError, struct.error) as ex:
                    self.close()
                    self.last_error = str(ex) or type(ex).__name__
                    # retry only when an old connection turned out closed (server restarted); after a timeout the
                    # command may have run already, and must not run twice
                    if attempt == 2 or fresh or isinstance(ex, asyncio.TimeoutError):
                        raise ConnectionError(self.last_error)


def _varint(n):
    out = b""
    n &= 0xFFFFFFFF
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


async def _read_varint(reader, timeout):
    n = shift = 0
    for _ in range(5):
        b = (await asyncio.wait_for(reader.readexactly(1), timeout))[0]
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n
        shift += 7
    raise ConnectionError("bad varint")


async def mc_ping(host, port, timeout=4):
    """Server list ping: {"version", "online", "max", "sample": [names], "motd", "ms"} or None when unreachable."""
    start = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        h = host.encode("utf-8")
        hs = b"\x00" + _varint(767) + _varint(len(h)) + h + struct.pack(">H", port) + b"\x01"
        writer.write(_varint(len(hs)) + hs + b"\x01\x00")
        await writer.drain()
        await _read_varint(reader, timeout)
        await _read_varint(reader, timeout)                    # packet id
        size = await _read_varint(reader, timeout)
        data = _json.loads((await asyncio.wait_for(reader.readexactly(size), timeout)).decode("utf-8", "replace"))
    except Exception:
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
    desc = data.get("description", "")

    def flat(d):
        if isinstance(d, str):
            return d
        if isinstance(d, list):
            return "".join(flat(x) for x in d)
        if isinstance(d, dict):
            return flat(d.get("text", "")) + "".join(flat(x) for x in d.get("extra", []))
        return ""
    players = data.get("players") or {}
    return {"version": mc_clean((data.get("version") or {}).get("name", "")),
            "online": int(players.get("online") or 0), "max": int(players.get("max") or 0),
            "sample": [p.get("name", "") for p in players.get("sample") or [] if MC_NAME_RE.match(p.get("name", ""))],
            "motd": mc_clean(flat(desc)).strip(), "ms": int((time.monotonic() - start) * 1000)}


class McStats:
    """Per-player stats from the Minecraft log, kept in minecraft-stats.json."""

    def __init__(self):
        self.path = os.path.join(APP_DIR, "minecraft-stats.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = _json.load(f)
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("players", {})
        self.sessions = {}           # name (lower) -> join time
        self.dirty = False

    def p(self, name):
        key = name.lower()
        p = self.data["players"].setdefault(key, {"name": name, "first": time.time()})
        p["name"] = name
        return p

    def join(self, name, at=None):
        p = self.p(name)
        p["joins"] = p.get("joins", 0) + 1
        p["last"] = time.time()
        self.sessions.setdefault(name.lower(), at or time.time())
        self.dirty = True

    def leave(self, name):
        start = self.sessions.pop(name.lower(), None)
        p = self.p(name)
        p["last"] = time.time()
        if start:
            spent = max(0, time.time() - start)
            p["time"] = p.get("time", 0) + spent
            p["longest"] = max(p.get("longest", 0), spent)
        self.dirty = True

    def leave_all(self):
        for key in list(self.sessions):
            self.leave(self.data["players"].get(key, {}).get("name", key))

    def online_seen(self, names):
        """Players the server lists as online: start sessions for ones we missed (e.g. after a bot restart)."""
        now = {n.lower(): n for n in names}
        for key, n in now.items():
            if key not in self.sessions:
                self.sessions[key] = time.time()
                self.p(n)["last"] = time.time()
                self.dirty = True
        for key in list(self.sessions):
            if key not in now:
                self.leave(self.data["players"].get(key, {}).get("name", key))

    def event(self, kind, name, other=None):
        p = self.p(name)
        p["last"] = time.time()
        if kind == "death":
            p["deaths"] = p.get("deaths", 0) + 1
            if other:
                kb = p.setdefault("killed_by", {})
                kb[other] = kb.get(other, 0) + 1
        elif kind == "adv":
            p["adv"] = p.get("adv", 0) + 1
        elif kind == "chat":
            p["chats"] = p.get("chats", 0) + 1
        self.dirty = True

    def played(self, p):
        start = self.sessions.get(p["name"].lower())
        return p.get("time", 0) + (time.time() - start if start else 0)

    def top(self, key, n=10):
        ps = self.everyone()
        return [p for p in sorted(ps, key=lambda p: -(p.get(key) or 0)) if p.get(key)][:n]

    # ---- everything known about a player: the game's own statistics (`mcctl players`) + what the bot saw itself
    def set_world(self, rows):
        old = self.data.get("world", {})
        for r in rows:             # the server forgets names after a while; the bot doesn't
            r["name"] = r.get("name") or old.get(r["uuid"], {}).get("name", "")
        self.data["world"] = {r["uuid"]: r for r in rows if r["name"]}
        self.dirty = True

    def everyone(self):
        """[player], each: name, seen, last, time, deaths, adv, chats, joins, longest, first, and with the game's
        statistics (world=True) also mobs, pvp, dist, mined, diamonds, fish, ..."""
        out = {}
        for key, p in self.data["players"].items():
            q = dict(p)
            q["time"] = self.played(p)
            out[key] = q
        for w in self.data.get("world", {}).values():
            q = out.setdefault(w["name"].lower(), {"name": w["name"]})
            q["last"] = max(q.get("last", 0), w.get("saved", 0))
            q.update((k, v) for k, v in w.items() if v is not None and k != "name")
            q["world"] = True
            # the game saves its statistics every few minutes; the bot adds the time since then
            start = self.sessions.get(w["name"].lower())
            if start:
                q["time"] += max(0, time.time() - max(start, w.get("saved", 0)))
        return list(out.values())

    def save(self, force=False):
        if not (self.dirty or force):
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                _json.dump(self.data, f)
            os.replace(tmp, self.path)
            self.dirty = False
        except OSError:
            log.warning("Could not save Minecraft stats", exc_info=True)


class Minecraft:
    """Everything the bot does with the Minecraft server."""

    POLL_SECONDS = 30

    def __init__(self, bot):
        self.bot, self.cfg = bot, bot.cfg
        c = self.cfg
        self.rcon = Rcon(c.mc_host, c.mc_rcon_port, c.mc_rcon_password)
        self.state = "unknown"        # unknown | offline | starting | ready | stopping | crashed
        self.state_since = time.time()
        self.service = {}             # last `mcctl status`
        self.ping = None              # last server list ping
        self.version = ""
        self.online = []              # names
        self.max_players = 0
        self.ready_at = None
        self.console_lines = collections.deque(maxlen=3000)
        self.dropped = 0
        self.chat_events = collections.deque(maxlen=300)
        self.notes = collections.deque(maxlen=30)
        self.stats = McStats()
        self.props, self._props_at = {}, 0.0
        self.backups, self._backups_at = [], 0.0
        self.busy = ""                # "backup" / "restore" / "update" while one runs
        self.played_since_backup = False
        self.log_ok = None            # is the live log connected
        self.ssh_error = ""
        self._warned_start = False
        self._last_backup_error = ""
        self._lines_at = 0.0
        self._ping_fails = 0
        self._restarts = None
        self._world_at = 0.0
        self.old_tool = False         # the server's mcctl is from before `players` and `fetch`

    # ---- ssh to the Minecraft server (only `mcctl` commands are allowed there)
    def ssh_args(self, *args):
        c = self.cfg
        return ["ssh", "-i", c.mc_ssh_key, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "UserKnownHostsFile=%s" % os.path.join(APP_DIR, "minecraft_known_hosts"),
                "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=30", "-o", "LogLevel=ERROR",
                c.mc_ssh] + [str(a) for a in args]

    def switched_off(self):
        """Its container is off (Proxmox says so)."""
        return self.bot.power is not None and self.bot.power.is_off("mc")

    async def wake(self):
        """Make sure its container is on and answers. -> error text or None"""
        power = self.bot.power
        if power is None or not power.can("mc") or await power.refresh("mc") != "stopped":
            return None
        err = await power.switch_on("mc")
        if err:
            return err
        for _ in range(30):
            if (await self.ssh("status", timeout=15))[0] == 0:
                return None
            await asyncio.sleep(3)
        return "The container is on, but doesn't answer yet (%s)." % (self.ssh_error or "no answer")

    async def ssh(self, *args, timeout=60):
        """-> (exit code, output). -1 = couldn't run / timed out."""
        if self.switched_off():
            self.ssh_error = "its container is switched off"
            return -1, "The Minecraft container is switched off. Start it with `/%s server start`." % self.cfg.mc_command
        try:
            rc, lines = await stream_process(self.ssh_args(*args), timeout=timeout, keep=400)
        except (OSError, FileNotFoundError) as ex:
            self.ssh_error = "ssh can't run: %s" % ex
            return -1, self.ssh_error
        text = "\n".join(lines)
        if rc == 255:
            self.ssh_error = text.strip().splitlines()[-1] if text.strip() else "SSH connection failed"
        else:
            self.ssh_error = ""
        return rc, text

    @staticmethod
    def kv(text):
        out = {}
        for line in text.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    # ---- lifecycle
    def start(self, loop):
        for coro in (self.log_loop(), self.poll_loop(), self.flusher(), self.info_loop(), self.backup_loop()):
            loop.create_task(coro)

    def note(self, title, text=None, color=BLURPLE, chat=False, footer=None):
        e = embed(title, text, color, footer=footer)
        self.notes.append(e)
        if chat:
            self.chat_events.append(("event", "**%s**%s" % (title, (" · " + text.split("\n")[0]) if text else "")))

    def set_state(self, new, why=""):
        old = self.state
        if new == old:
            return
        self.state, self.state_since = new, time.time()
        log.info("Minecraft server: %s -> %s %s", old, new, why)
        addr = self.join_address()
        if new == "starting" and old != "unknown":
            self._warned_start = False
            self.note("\U0001F7E1 Minecraft server is starting…", None, YELLOW)
        elif new == "ready":
            self.ready_at = self.ready_at or time.time()
            if old != "unknown":
                self.note("\U0001F7E2 Minecraft server is ready", "Players can join%s." % (
                    " at `%s`" % addr if addr else ""), GREEN, chat=True)
        elif new == "stopping":
            self.note("\U0001F7E0 Minecraft server is stopping…", None, ORANGE)
        elif new == "offline":
            self.ready_at = None
            self.stats.leave_all()
            self.online = []
            if old not in ("unknown", "stopping", "offline"):
                self.note("\U0001F534 Minecraft server stopped", "Start it with `/%s server start`." % self.cfg.mc_command,
                          RED, chat=True)
            elif old == "stopping":
                self.note("⚫ Minecraft server is offline", None, SLATE, chat=True)
        elif new == "crashed":
            self.ready_at = None
            self.stats.leave_all()
            self.online = []
            self.note("\U0001F4A5 Minecraft server crashed", "Systemd restarts it by itself. If it keeps crashing, "
                      "run `/%s diagnose`." % self.cfg.mc_command, RED, chat=True)
        asyncio.get_running_loop().create_task(self.bot._safe_presence())

    def join_address(self):
        a = self.cfg.mc_address
        if not a:
            return ""
        port = self.props.get("server-port", "25565")
        return a if port in ("", "25565") or ":" in a else "%s:%s" % (a, port)

    # ---- live log
    async def log_loop(self):
        await self.bot.wait_until_ready()
        delay = 5
        while not self.bot.is_closed():
            started = time.monotonic()
            if self.switched_off():
                self.log_ok, delay = False, 5
                await asyncio.sleep(5)
                continue
            try:
                proc = await asyncio.create_subprocess_exec(
                    *self.ssh_args("log", "0"), stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            except OSError as ex:
                self.ssh_error = "ssh can't run: %s" % ex
                await asyncio.sleep(60)
                continue
            self.log_ok = True
            try:
                while True:
                    raw = await proc.stdout.readline()
                    if not raw:
                        break
                    line = ANSI_RE.sub("", raw.decode("utf-8", "replace")).rstrip("\r\n")
                    if line:
                        try:
                            self.on_line(line)
                        except Exception:
                            log.exception("Minecraft log line failed: %r", line)
                err = (await proc.stderr.read()).decode("utf-8", "replace").strip()
                await proc.wait()
            finally:
                if proc.returncode is None:
                    proc.kill()
            self.log_ok = False
            if err:
                self.ssh_error = err.splitlines()[-1]
            if time.monotonic() - started > 120:
                delay = 5
            else:
                delay = min(delay * 2, 120)
            log.info("Minecraft log connection closed (%s); again in %ds", self.ssh_error or "no error", delay)
            await asyncio.sleep(delay)

    def on_line(self, line):
        self._lines_at = time.time()
        if len(self.console_lines) == self.console_lines.maxlen:
            self.dropped += 1
        self.console_lines.append(line)
        m = MC_LOG_RE.match(line)
        if not m:
            return
        clock, level1, thread, level2, msg = m.groups()
        level = (level2 or level1 or "INFO").upper()
        if thread and not thread.startswith("Server thread") and not thread.startswith("Async Chat"):
            if not MC_CHAT_RE.match(msg):
                return
        if level != "INFO":
            return
        if MC_STARTING_RE.match(msg):
            self.version = MC_STARTING_RE.match(msg).group(1)
            self.set_state("starting", "log")
            return
        if MC_DONE_RE.match(msg):
            self.ready_at = time.time()
            self.set_state("ready", "log")
            return
        if MC_STOPPING_RE.match(msg):
            self.set_state("stopping", "log")
            return
        cm = MC_CHAT_RE.match(msg)
        if cm:
            name, text = cm.group(1), cm.group(2)
            if name.startswith("[") or name == "Server":
                return
            self.stats.event("chat", name)
            self.chat_events.append(("chat", "**%s**: %s" % (esc(name), esc(text))))
            return
        jm = MC_JOIN_RE.match(msg)
        if jm:
            name, what = jm.groups()
            if what == "joined":
                if name not in self.online:
                    self.online.append(name)
                self.stats.join(name)
                self.played_since_backup = True
                self.chat_events.append(("join", "\U0001F7E2 **%s** joined the game" % esc(name)))
            else:
                if name in self.online:
                    self.online.remove(name)
                self.stats.leave(name)
                self.chat_events.append(("leave", "\U0001F534 **%s** left the game" % esc(name)))
            return
        am = MC_ADV_RE.match(msg)
        if am:
            name, what, adv = am.groups()
            self.stats.event("adv", name)
            icon = "\U0001F3C6" if what != "made the advancement" else "⭐"
            self.chat_events.append(("event", "%s **%s** %s **[%s]**" % (icon, esc(name), "has " + what, esc(adv))))
            return
        first = msg.split(" ", 1)[0]
        if first in self.online and not any(w in msg for w in MC_NOT_DEATH) and any(w in msg for w in MC_DEATH_WORDS):
            km = re.search(r" by (?:\[|)?([\w ]{2,32}?)(?:\]| using | with |$)", msg)
            self.stats.event("death", first, km.group(1).strip() if km else None)
            self.chat_events.append(("death", "\U0001F480 " + esc(msg)))

    # ---- polling: service state, players, properties
    async def poll_loop(self):
        await self.bot.wait_until_ready()
        n = 0
        while not self.bot.is_closed():
            try:
                await self.poll(full=(n % 2 == 0))
            except Exception:
                log.warning("Minecraft poll failed", exc_info=True)
            n += 1
            if self.stats.dirty and n % 2 == 0:
                self.stats.save()
            await asyncio.sleep(self.POLL_SECONDS)

    async def poll(self, full=True):
        if self.switched_off():
            self.service, self.ping = {}, None
            self.set_state("offline", "container is off")
            return
        if full or not self.service:
            rc, out = await self.ssh("status", timeout=25)
            self.service = self.kv(out) if rc == 0 else {}
            if time.time() - self._props_at > 600:
                await self.load_props()
            if time.time() - self._world_at > 300:
                await self.load_world_stats()
        self.ping = await mc_ping(self.cfg.mc_host, self.mc_port())
        players = None
        if self.ping:
            try:
                answer = await self.rcon.command("list", timeout=5)
                m = MC_LIST_RE.search(answer)
                if m:
                    players = [n.strip() for n in m.group(3).split(",") if MC_NAME_RE.match(n.strip())]
                    self.max_players = int(m.group(2))
            except (ConnectionError, PermissionError, asyncio.TimeoutError):
                pass
            if players is None and self.ping["online"] == len(self.ping["sample"]):
                players = list(self.ping["sample"])
            self.max_players = self.ping["max"] or self.max_players
            if self.ping["version"] and not self.version:
                self.version = self.ping["version"]
        if players is not None:
            self.online = players
            self.stats.online_seen(players)
            if players:
                self.played_since_backup = True
        svc = self.service.get("state", "")
        restarts = self.service.get("restarts")
        if restarts and restarts.isdigit():
            if self._restarts is not None and int(restarts) > self._restarts:
                self.set_state("crashed", "systemd restarted it")
            self._restarts = int(restarts)
        since = time.time() - self.state_since
        self._ping_fails = 0 if self.ping else self._ping_fails + 1
        if self.ping:
            if self.state == "stopping" and since < 180:
                pass                      # still answering while it shuts down
            elif self.state in ("starting", "crashed") and self.log_ok and since < 900:
                pass                      # the log says when it's really ready ("Done (…)!")
            else:
                self.set_state("ready", "ping")
        elif svc == "failed":
            self.set_state("crashed", "service")
        elif svc in ("inactive", "deactivating"):
            if not (svc == "deactivating" and self.state == "stopping"):
                self.set_state("offline", "service")
        elif svc in ("active", "activating", "reloading"):
            if self.state in ("offline", "crashed", "unknown") or (self.state == "ready" and self._ping_fails >= 3):
                self.set_state("starting", "service")
            warn = self.cfg.mc_startup_warn_minutes
            if self.state == "starting" and warn and since > warn * 60 and not self._warned_start:
                self._warned_start = True
                self.note("\U0001F534 Minecraft server is taking long to start",
                          "Still not ready after %d minutes. Check the console channel, or run `/%s diagnose`." % (
                              warn, self.cfg.mc_command), RED)
        elif not self.service and self._ping_fails >= 3 and self.state != "unknown":
            self.set_state("unknown", "unreachable")

    def mc_port(self):
        try:
            return int(self.props.get("server-port") or self.cfg.mc_port)
        except ValueError:
            return self.cfg.mc_port

    async def load_props(self):
        rc, out = await self.ssh("properties", timeout=20)
        if rc == 0:
            self.props = self.kv(out)
            self._props_at = time.time()
        return self.props

    async def load_world_stats(self):
        """The game's own statistics of every player."""
        self._world_at = time.time()
        rc, out = await self.ssh("players", timeout=60)
        if rc != 0:
            self.old_tool = "not allowed" in out
            return
        self.old_tool = False
        rows = []
        for line in out.splitlines():
            try:
                r = _json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("uuid"):
                rows.append(r)
        self.stats.set_world(rows)

    async def load_backups(self, max_age=30):
        if time.time() - self._backups_at < max_age:
            return self.backups
        rc, out = await self.ssh("backups", timeout=30)
        if rc != 0:
            return self.backups
        items = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[1].isdigit():
                items.append({"name": parts[0], "size": int(parts[1]), "time": float(parts[2] or 0),
                              "kept": len(parts) > 3 and parts[3].strip() == "1"})
        self.backups, self._backups_at = sorted(items, key=lambda b: -b["time"]), time.time()
        return self.backups

    async def command(self, cmd, timeout=10):
        return await self.rcon.command(cmd.lstrip("/"), timeout=timeout)

    def reachable(self):
        return self.state == "ready"

    # ---- posting to Discord
    def channels(self, attr, name):
        return self.bot.channels(attr, name)

    async def flusher(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            for part in (self.flush_console, self.flush_chat):
                try:
                    await part()
                except Exception:
                    log.exception("Failed to post Minecraft messages to Discord")
            await asyncio.sleep(1.5)

    @staticmethod
    def pretty(line, colors=True):
        m = MC_LOG_RE.match(line)
        if not m:
            return "  " + console_safe(line), 0
        clock, level1, thread, level2, msg = m.groups()
        level = (level2 or level1 or "INFO").upper()
        sev = 2 if level in ("ERROR", "FATAL", "SEVERE") else 1 if level in ("WARN", "WARNING") else 0
        c, tag = WHITE_, None
        if MC_CHAT_RE.match(msg):
            tag, c = "chat", GREEN_
        elif MC_JOIN_RE.match(msg) or MC_ADV_RE.match(msg) or MC_DONE_RE.match(msg):
            tag, c = "game", CYAN_
        elif "issued server command" in msg or msg.startswith("[Rcon]") or "Rcon" in (thread or ""):
            tag, c = "cmd", PINK_
        msg = console_safe(msg)
        if sev == 2:
            c = RED_
        elif sev == 1:
            c = YELLOW_
        label = tag or {"WARNING": "WARN", "SEVERE": "ERR", "ERROR": "ERR"}.get(level, level)
        if not colors:
            return "%s %-4s %s" % (clock, label, msg), sev
        lvl = RED_ if sev == 2 else YELLOW_ if sev == 1 else BLUE_
        return "%s %s %s" % (ansi(GRAY_, clock), ansi(lvl, "%-4s" % label[:4]),
                             ansi(c, msg) if c != WHITE_ else msg), sev

    async def flush_console(self):
        embeds = []
        while self.notes:
            embeds.append(self.notes.popleft())
        if self.console_lines:
            raw = list(self.console_lines)
            self.console_lines.clear()
            chunks, cur, size, sev = [], [], 0, 0
            for text, s in (self.pretty(l, self.cfg.console_colors) for l in raw):
                if cur and size + len(text) + 1 > EMBED_TEXT_LIMIT - 20:
                    chunks.append(("\n".join(cur), sev))
                    cur, size, sev = [], 0, 0
                cur.append(text)
                size += len(text) + 1
                sev = max(sev, s)
            if cur:
                chunks.append(("\n".join(cur), sev))
            skipped = sum(c.count("\n") + 1 for c, _ in chunks[:-3]) + self.dropped
            chunks, self.dropped = chunks[-3:], 0
            if skipped:
                embeds.append(embed(None, "*… %d console lines skipped (too much output)*" % skipped, YELLOW))
            lang = "ansi" if self.cfg.console_colors else ""
            for text, s in chunks:
                embeds.append(discord.Embed(description="```%s\n%s\n```" % (lang, text),
                                            color=RED if s == 2 else ORANGE if s == 1 else DARK))
        if not embeds:
            return
        for ch in self.channels("mc_console_channel", "Minecraft console"):
            try:
                await send_embeds(ch, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the Minecraft console channel %s", ch.id, exc_info=True)

    async def flush_chat(self):
        if not self.chat_events:
            return
        events = list(self.chat_events)
        self.chat_events.clear()
        chats = self.channels("mc_chat_channel", "Minecraft chat")
        if not chats:
            return
        embeds, kind, lines = [], None, []
        for k, text in events[-60:]:
            if lines and (k != kind or sum(len(l) + 1 for l in lines) + len(text) > EMBED_TEXT_LIMIT):
                embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
                lines = []
            kind = k
            lines.append(text)
        if lines:
            embeds.append(discord.Embed(description="\n".join(lines), color=CHAT_KINDS[kind][1]))
        for ch in chats:
            try:
                await send_embeds(ch, embeds)
            except discord.HTTPException:
                log.warning("Could not post to the Minecraft chat channel %s", ch.id, exc_info=True)

    # ---- Discord -> game
    async def handle_console_input(self, message):
        if not self.bot.is_admin(message.author):
            await message.add_reaction("⛔")
            return
        commands = [l.strip().lstrip("/") for l in message.content.splitlines() if l.strip()]
        out = []
        try:
            for cmd in commands[:10]:
                log.info("Minecraft console command from %s: %s", message.author, cmd)
                answer = await self.command(cmd)
                if answer.strip():
                    out.append("> %s\n%s" % (cmd, answer.strip()))
            await message.add_reaction("✅")
        except PermissionError:
            await message.reply(embed=err_embed("The RCON password was rejected: check `MC_RCON_PASSWORD`.", "RCON"))
            return
        except (ConnectionError, OSError, asyncio.TimeoutError):
            await message.add_reaction("❌")
            await message.reply(embed=err_embed("The Minecraft server console is not reachable right now.",
                                                "Server offline"))
            return
        if out:
            await message.reply(embed=embed(None, None, DARK, output="\n".join(out).splitlines()[-60:]))

    async def handle_chat_input(self, message):
        text = " ".join(message.clean_content.split())
        if message.attachments:
            text = (text + " (attachment)").strip()
        if not text:
            return
        if not self.reachable():
            await message.add_reaction("❌")
            return
        if not self.bot.chat_allowed(message.author.id):
            try:
                await message.add_reaction("\u23F3")
            except discord.HTTPException:
                pass
            return
        name = " ".join(message.author.display_name.split())[:32] or "someone"
        raw = ["", {"text": "[Discord] ", "color": self.cfg.mc_chat_color},
               {"text": name, "color": "white"}, {"text": ": " + mc_clean(text)[:300], "color": "gray"}]
        try:
            await self.command("tellraw @a " + _json.dumps(raw, ensure_ascii=False))
        except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
            await message.add_reaction("❌")

    # ---- info display
    async def info_loop(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(25)
        while not self.bot.is_closed():
            try:
                await self.refresh_info()
            except Exception:
                log.warning("Minecraft info display update failed", exc_info=True)
            await asyncio.sleep(60)

    def build_info_embed(self):
        p = self.props
        label, colour = MC_STATE_LOOK.get(self.state, MC_STATE_LOOK["unknown"])
        motd = (self.ping or {}).get("motd") or mc_clean(p.get("motd", ""))
        e = discord.Embed(title="⛏ " + (self.cfg.mc_name or "Minecraft server"), description=esc(motd)[:500] or None,
                          color=colour)
        e.add_field(name="Status", value=label)
        addr = self.join_address()
        e.add_field(name="\U0001F310 Address", value="`%s`" % addr if addr else "*not set*")
        e.add_field(name="\U0001F3F7 Version", value=esc(self.version or (self.ping or {}).get("version") or "?") +
                    " · Java Edition")
        names = self.online
        e.add_field(name="\U0001F465 Players", value="%d / %s%s" % (
            len(names), self.max_players or p.get("max-players", "?"),
            ("\n" + esc(", ".join(names))[:300]) if names else ""))
        mode = p.get("gamemode")
        diff = p.get("difficulty")
        if mode or diff:
            e.add_field(name="\U0001F3AE Game", value=" · ".join(x.capitalize() for x in (mode, diff) if x))
        if p.get("white-list") or p.get("enforce-whitelist"):
            on = p.get("white-list", "false") == "true"
            e.add_field(name="\U0001F4CB Whitelist", value="on: ask an admin to add you" if on else "off: anyone can join")
        if self.state == "ready" and self.ready_at:
            e.add_field(name="⏱ Up for", value=ago(time.time() - self.ready_at))
        if self.backups:
            e.add_field(name="\U0001F4BE Last backup", value="%s ago" % ago(time.time() - self.backups[0]["time"]))
        ps = [x for x in self.stats.everyone() if x.get("world")]
        if ps:
            e.add_field(name="\U0001F30D This world so far", inline=False, value=(
                "\U0001F465 **%d** players · ⏱ **%s** played · ⛏ **%s** blocks mined\n"
                "⚔ **%s** mobs killed · \U0001F480 **%s** deaths · \U0001F48E **%s** diamond ore") % (
                (len(ps), ago(sum(x["time"] for x in ps))) + tuple(
                    format(sum(x.get(k, 0) for x in ps), ",") for k in ("mined", "mobs", "deaths", "diamonds"))))
        top = self.stats.top("time", 3)
        if top:
            medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
            e.add_field(name="\U0001F3C6 Most time played", inline=False, value="\n".join(
                "%s **%s** · %s" % (medals[i], esc(t["name"]), ago(t["time"])) for i, t in enumerate(top)))
        e.set_footer(text="Updates every minute · /%s status · bot v%s" % (self.cfg.mc_command, BOT_VERSION))
        e.timestamp = discord.utils.utcnow()
        return e

    async def refresh_info(self):
        e = None
        for st in self.bot.all_settings():
            if not st.mc_info_channel:
                continue
            ch = self.bot.get_channel(st.mc_info_channel)
            if ch is None:
                continue
            if e is None:
                await self.load_backups(max_age=600)
                e = self.build_info_embed()
            try:
                if st.mc_info_message:
                    try:
                        await ch.get_partial_message(st.mc_info_message).edit(embed=e)
                        continue
                    except discord.NotFound:
                        pass
                msg = await ch.send(embed=e)
                st.mc_info_message = msg.id
                st.save("MC_INFO_MESSAGE_ID", msg.id)
            except discord.HTTPException:
                log.warning("Could not update the Minecraft info display", exc_info=True)

    # ---- backups
    async def backup_loop(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(120)
        while not self.bot.is_closed():
            hours = self.cfg.mc_backup_hours
            if hours > 0:
                try:
                    await self.maybe_backup(hours)
                except Exception:
                    log.warning("Automatic Minecraft backup failed", exc_info=True)
            await asyncio.sleep(600)

    async def maybe_backup(self, hours):
        if self.switched_off():
            return
        items = await self.load_backups(max_age=0)
        if self.ssh_error and not items:
            return
        last = items[0]["time"] if items else 0
        if time.time() - last < hours * 3600 or self.busy:
            return
        if items and self.cfg.mc_backup_only_when_played and not self.played_since_backup:
            return
        ok, text = await self.run_backup("auto", "automatic backup")
        if not ok and text != self._last_backup_error:
            self._last_backup_error = text
            self.note("⛔ Minecraft backup failed", "```\n%s\n```" % text[-800:], RED)

    async def run_backup(self, tag="", by_text=""):
        """-> (ok, text)"""
        if self.busy:
            return False, "Busy: a %s is running." % self.busy
        self.busy = "backup"
        try:
            rc, out = await self.ssh("backup", tag or "manual", timeout=3600)
        finally:
            self.busy = ""
        if rc != 0:
            return False, out.strip() or self.ssh_error or "exit %s" % rc
        self.played_since_backup = bool(self.online)
        info = self.kv(out)
        await self.load_backups(max_age=0)
        name, size = info.get("name", "?"), int(info.get("size", "0") or 0)
        asyncio.get_running_loop().create_task(self.publish_backup(name, size, by_text))
        return True, "`%s` · %s" % (name, human_size(size))

    async def backup_parts(self, name, size, part):
        """Yield (index, bytes): the backup file, straight from the Minecraft server."""
        proc = await asyncio.create_subprocess_exec(
            *self.ssh_args("fetch", name), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            i = 0
            while size > 0:
                try:
                    data = await asyncio.wait_for(proc.stdout.readexactly(min(part, size)), 300)
                except asyncio.IncompleteReadError:
                    raise RuntimeError("the backup file ended early")
                size -= len(data)
                i += 1
                yield i, data
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()

    async def publish_backup(self, name, size, by_text=""):
        """Report a backup in the backup channels, with the file itself when it fits."""
        c = self.cfg
        for ch in self.channels("mc_backup_channel", "Minecraft backups"):
            limit = getattr(getattr(ch, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024
            part = max(limit - 512 * 1024, 1024 * 1024)
            parts = -(-size // part)
            upload = bool(size) and c.backup_upload and not self.old_tool and parts <= c.backup_upload_max_parts
            text = "`%s`\nSize **%s** · %d backup(s) kept on the server" % (name, human_size(size), len(self.backups))
            if upload and parts > 1:
                text += "\n\U0001F4E6 Uploaded in %d parts. To use it: download all parts and join them (`cat %s.part* > %s`)." % (
                    parts, name, name)
            elif c.backup_upload and not self.old_tool and not upload:
                text += ("\n\U0001F4E6 Too big to upload here (%d files of %s; the limit is %d). It's kept on the server."
                         % (parts, human_size(part), c.backup_upload_max_parts))
            try:
                await ch.send(embed=embed("\U0001F4BE Minecraft world backup", text, GREEN, footer=by_text or None))
                if upload:
                    async for i, data in self.backup_parts(name, size, part):
                        await ch.send(file=discord.File(io.BytesIO(data), filename=name if parts == 1 else
                                                        "%s.part%d" % (name, i)))
            except (discord.HTTPException, OSError, RuntimeError, asyncio.TimeoutError) as ex:
                log.warning("Minecraft backup upload failed: %s", ex)
                try:
                    await ch.send(embed=err_embed("Uploading the backup failed (%s). It's still kept on the server." % (
                        ex or "too slow"), "Upload failed"))
                except discord.HTTPException:
                    pass

    # ---- diagnose
    async def diagnose(self, question=""):
        rc, out = await self.ssh("diag", timeout=60)
        lines = ["Bot's view:",
                 "  state=%s since %s ago" % (self.state, ago(time.time() - self.state_since)),
                 "  ping=%s" % ("ok, %d ms, %s" % (self.ping["ms"], self.ping["version"]) if self.ping else "no answer"),
                 "  rcon=%s" % ("ok" if self.rcon.connected else (self.rcon.last_error or "not connected")),
                 "  live log=%s" % ("connected" if self.log_ok else "not connected"),
                 "  ssh=%s" % (self.ssh_error or "ok"), ""]
        report = "\n".join(lines) + ("Server report (mcctl diag):\n" + out if rc == 0 else
                                     "Couldn't get the server report over SSH (exit %s): %s" % (rc, out[-500:]))
        report = redact(report, (self.cfg.mc_rcon_password,))
        if not self.cfg.anthropic_key:
            return embed("\U0001FA7A Minecraft server check", "Add `ANTHROPIC_API_KEY` to the settings to also get "
                         "Claude's explanation.", BLURPLE, output=report.splitlines()[-30:])
        title, text = await ask_claude(self.cfg, report, question, system=MC_DIAGNOSE_SYSTEM)
        return embed(title, text[:EMBED_TEXT_LIMIT], TEAL,
                     footer="Claude can make mistakes · sent without IPs or passwords")

    # ---- status line facts
    def status_facts(self):
        out = []
        if self.state == "ready":
            if self.online:
                out.append("⛏ %d playing Minecraft right now" % len(self.online))
            addr = self.join_address()
            if addr:
                out.append("⛏ Minecraft: %s" % addr)
        def number(v):
            return format(int(v), ",")
        for key, least, text, show in (
                ("time", 3600, "⛏ Most Minecraft time: %s (%s)", ago),
                ("mobs", 50, "⚔ Top monster hunter: %s (%s mobs)", number),
                ("mined", 500, "⛏ Hardest worker: %s (%s blocks mined)", number),
                ("diamonds", 5, "\U0001F48E Most diamond ore: %s (%s)", number),
                ("dist", 10000, "\U0001F9ED Greatest explorer: %s (%s)", lambda v: "%.0f km" % (v / 1000)),
                ("deaths", 5, "\U0001F480 Most Minecraft deaths: %s (%s)", number),
                ("fish", 10, "\U0001F3A3 Best fisher: %s (%s fish)", number)):
            top = self.stats.top(key, 1)
            if top and top[0][key] >= least:
                out.append(text % (top[0]["name"], show(top[0][key])))
        total = sum(p.get("mined", 0) for p in self.stats.everyone())
        if total >= 10000:
            out.append("⛏ %s blocks mined in Minecraft so far" % number(total))
        return out


# --------------------------------------------------------------------------- /mc commands


def register_mc(bot, k):
    if bot.mc is None:
        return None
    mc, M = bot.mc, bot.cfg.mc_command
    require, require_admin, by, set_channel, missing_perms = k.require, k.require_admin, k.by, k.set_channel, k.missing_perms
    group = app_commands.Group(name=M, description="Manage the Minecraft server")
    setup = app_commands.Group(name="setup", description="Minecraft channels", parent=group)
    backup = app_commands.Group(name="backup", description="Minecraft world backups", parent=group)
    world = app_commands.Group(name="world", description="Minecraft world settings", parent=group)
    whitelist = app_commands.Group(name="whitelist", description="Who may join the Minecraft server", parent=group)
    bot.tree.add_command(group)

    async def need_server(inter):
        if mc.reachable():
            return True
        why = {"starting": "still starting: try again in a minute", "stopping": "stopping",
               "crashed": "restarting after a crash", "offline": "offline"}.get(
            mc.state, "not reachable from the bot (%s)" % (mc.rcon.last_error or mc.ssh_error or "no answer"))
        await inter.followup.send(embed=err_embed(
            "The Minecraft server is %s.\nStart it with `/%s server start`, or check `/%s diagnose`." % (why, M, M),
            "Server not ready"))
        return False

    async def run(inter, cmd, title, ok_title=None):
        """Run an RCON command for a slash command (response already deferred) and show the answer."""
        if not await need_server(inter):
            return None
        try:
            answer = await mc.command(cmd)
        except PermissionError:
            await inter.followup.send(embed=err_embed("The RCON password was rejected: check `MC_RCON_PASSWORD`.", "RCON"))
            return None
        except (ConnectionError, OSError, asyncio.TimeoutError):
            await inter.followup.send(embed=err_embed("The Minecraft console didn't answer.", "No answer"))
            return None
        if ok_title and MC_FAILED_RE.search(answer):
            await inter.followup.send(embed=err_embed("Minecraft says: %s" % esc(answer.strip())[:1500], "That didn't work"))
        elif ok_title:
            await inter.followup.send(embed=ok_embed(ok_title, esc(answer.strip())[:1500] or None, footer=by(inter)))
        else:
            await inter.followup.send(embed=embed(title, None, DARK, output=answer.strip().splitlines()[-60:] or
                                                  ["(no output)"], footer=by(inter)))
        return answer

    async def online_autocomplete(inter, current):
        cur = current.lower()
        return [app_commands.Choice(name=n, value=n) for n in mc.online if cur in n.lower()][:25]

    async def known_autocomplete(inter, current):
        cur = current.lower()
        names = [n for n in mc.online if cur in n.lower()]
        names += [p["name"] for p in sorted(mc.stats.everyone(), key=lambda p: -p.get("last", 0)) if cur in p["name"].lower() and p["name"] not in names]
        return [app_commands.Choice(name=n, value=n) for n in names[:25]]

    async def banned_autocomplete(inter, current):
        try:
            answer = await asyncio.wait_for(mc.command("banlist players"), 2.5)
        except Exception:
            return []
        names = re.findall(r"(\w{2,16}) was banned by", answer)
        return [app_commands.Choice(name=n, value=n) for n in names if current.lower() in n.lower()][:25]

    def bad_name(name):
        return not MC_NAME_RE.match(name or "")

    async def name_error(inter, name):
        await inter.followup.send(embed=err_embed("`%s` isn't a Minecraft player name (3-16 letters, digits or _)." %
                                                  esc(name[:40])))

    # ---------------- info
    @group.command(name="status", description="Is the Minecraft server up, version and players online")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def status(inter: discord.Interaction):
        await inter.response.defer()
        if not mc.ping:
            mc.ping = await mc_ping(bot.cfg.mc_host, mc.mc_port())
        label, colour = MC_STATE_LOOK.get(mc.state, MC_STATE_LOOK["unknown"])
        e = discord.Embed(title="⛏ " + (bot.cfg.mc_name or "Minecraft server"), color=colour)
        e.add_field(name="Status", value=label)
        if mc.ping:
            e.add_field(name="Version", value=esc(mc.version or mc.ping["version"]))
            e.add_field(name="Ping", value="%d ms" % mc.ping["ms"])
        if mc.state == "ready" and mc.ready_at:
            e.add_field(name="Up for", value=ago(time.time() - mc.ready_at))
        e.add_field(name="Players (%d/%s)" % (len(mc.online), mc.max_players or "?"), inline=False,
                    value=esc(", ".join(mc.online))[:1000] or "nobody online")
        addr = mc.join_address()
        if addr:
            e.set_footer(text="Join: %s" % addr)
        await inter.followup.send(embed=e)

    @group.command(name="players", description="Who is on the Minecraft server")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def players(inter: discord.Interaction):
        body = "\n".join("• " + esc(n) for n in mc.online) or "Nobody is online right now."
        await inter.response.send_message(embed=info_embed("\U0001F465 %d player(s) on Minecraft" % len(mc.online), body))

    @group.command(name="info", description="How to join the Minecraft server, and its stats (only you see it)")
    @app_commands.checks.cooldown(1, 10, key=lambda i: i.user.id)
    async def info(inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        await mc.load_backups(max_age=300)
        await inter.followup.send(embed=mc.build_info_embed(), ephemeral=True)

    def nice(ident):
        """deepslate_diamond_ore -> Deepslate diamond ore"""
        return esc(str(ident).replace("_", " ").capitalize())

    def number(v):
        return format(int(v or 0), ",")

    def km(v):
        return "%.1f km" % (v / 1000) if v >= 1000 else "%d m" % v

    def kd(p):
        return p.get("mobs", 0) / max(p.get("deaths", 0), 1)

    TOP = {   # key: (label, emoji, value of a player, shown as)
        "time": ("Time played", "⏱", lambda p: p.get("time", 0), ago),
        "mobs": ("Mobs killed", "⚔", lambda p: p.get("mobs", 0), number),
        "deaths": ("Deaths", "\U0001F480", lambda p: p.get("deaths", 0), number),
        "kd": ("Mobs per death", "⚖", kd, lambda v: "%.1f" % v),
        "mined": ("Blocks mined", "⛏", lambda p: p.get("mined", 0), number),
        "diamonds": ("Diamond ore mined", "\U0001F48E", lambda p: p.get("diamonds", 0), number),
        "dist": ("Distance travelled", "\U0001F9ED", lambda p: p.get("dist", 0), km),
        "adv": ("Advancements", "⭐", lambda p: p.get("adv", 0), number),
        "pvp": ("Player kills", "\U0001F5E1", lambda p: p.get("pvp", 0), number),
        "fish": ("Fish caught", "\U0001F3A3", lambda p: p.get("fish", 0), number),
        "chats": ("Chat messages", "\U0001F4AC", lambda p: p.get("chats", 0), number),
        "joins": ("Sessions", "\U0001F6AA", lambda p: p.get("joins", 0), number),
    }
    MEDALS = ["\U0001F947", "\U0001F948", "\U0001F949"]
    TITLES = [(100, "\U0001F451 Legend of the world"), (50, "\U0001F9D9 Master builder"), (20, "⚔ Seasoned adventurer"),
              (5, "\U0001FA93 Settler"), (1, "\U0001F331 Explorer"), (0, "\U0001F423 New spawn")]

    def badges(p):
        h, out = p.get("time", 0) / 3600, []
        for key, steps in (
                ("mobs", ((1000, "⚔ 1,000 mobs"), (100, "\U0001F5E1 100 mobs"))),
                ("mined", ((50000, "⛏ Human quarry (50,000 blocks)"), (5000, "⛏ Miner (5,000 blocks)"))),
                ("diamonds", ((100, "\U0001F48E Diamond hoarder (100 ore)"), (1, "\U0001F48E Found diamonds"))),
                ("debris", ((1, "\U0001F525 Found ancient debris"),)),
                ("dist", ((100000, "\U0001F9ED 100 km travelled"), (42195, "\U0001F3C5 Ran a marathon (42 km)"))),
                ("fish", ((50, "\U0001F3A3 Fisher (50 fish)"),)),
                ("trades", ((50, "\U0001F4B0 Trader (50 trades)"),)),
                ("bred", ((50, "\U0001F404 Farmer (50 animals bred)"),)),
                ("enchants", ((10, "✨ Enchanter"),)),
                ("adv", ((50, "\U0001F3C6 50 advancements"),)),
                ("chats", ((500, "\U0001F4AC Chatterbox"),)),
                ("deaths", ((50, "⚰ Professional corpse (50 deaths)"),)),
                ("longest", ((6 * 3600, "\U0001FAAB No sleep (6h session)"),))):
            text = next((t for need, t in steps if p.get(key, 0) >= need), None)
            if text:
                out.append(text)
        if h >= 5 and not p.get("deaths"):
            out.append("\U0001F6E1 Never died")
        if h >= 100:
            out.append("⌛ 100 hours in")
        elif h >= 24:
            out.append("⌛ A full day of play")
        return out

    def fun_facts(p):
        h, out = p.get("time", 0) / 3600, []
        if p.get("top_mined"):
            out.append("Favourite block to mine: **%s** (%s)." % (nice(p["top_mined"][0]), number(p["top_mined"][1])))
        if p.get("top_killed"):
            out.append("Favourite target: **%s** (%s killed)." % (nice(p["top_killed"][0]), number(p["top_killed"][1])))
        if p.get("way"):
            out.append("Mostly gets around by: **%s** (%s)." % (nice(p["way"][0]), km(p["way"][1] / 100)))
        if p.get("deaths") and h >= 1:
            out.append("Dies about every **%s**. Stay safe out there." % ago(p["time"] / p["deaths"]))
        if p.get("mined", 0) >= 1000:
            out.append("Has mined **%s chests** full of blocks." % number(max(1, p["mined"] // 1728)))
        if p.get("jumps", 0) >= 1000:
            out.append("Has jumped **%s** times." % number(p["jumps"]))
        if p.get("fall", 0) >= 100:
            out.append("Has fallen **%s** in total." % km(p["fall"]))
        if p.get("slept"):
            out.append("Has slept in a bed **%s** time%s." % (number(p["slept"]), "" if p["slept"] == 1 else "s"))
        if p.get("damage", 0) >= 100:
            out.append("Has dealt **%s hearts** of damage." % number(p["damage"]))
        return out

    @group.command(name="stats", description="A player's Minecraft stats: time, mobs, deaths, blocks mined, diamonds and more")
    @app_commands.describe(player="Player name (empty = you, if your Discord name matches)")
    @app_commands.autocomplete(player=known_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def stats(inter: discord.Interaction, player: Optional[str] = None):
        ps = mc.stats.everyone()
        if not ps:
            await inter.response.send_message(embed=info_embed("\U0001F4CA No stats yet",
                                                               "Check back after someone has played."), ephemeral=True)
            return
        names = [player] if player else [inter.user.display_name, getattr(inter.user, "global_name", ""), inter.user.name]
        names = [n.strip().lower() for n in names if n and n.strip()]
        p = next((x for n in names for x in ps if x["name"].lower() == n), None)
        if p is None and player:
            hits = [x for x in ps if names and names[0] in x["name"].lower()]
            p = hits[0] if len(hits) == 1 else None
        if p is None:
            recent = ", ".join("`%s`" % x["name"] for x in sorted(ps, key=lambda x: -x.get("last", 0))[:8])
            await inter.response.send_message(embed=err_embed((
                "I don't know a Minecraft player called **%s**." % esc(player[:40]) if player else
                "Type a player name: `/%s stats player:` (names are suggested while you type)." % M) +
                "\nRecent players: %s" % recent, "Who?"), ephemeral=True)
            return

        def rank(key):
            value = TOP[key][2]
            return "#%d of %d" % (1 + sum(1 for x in ps if value(x) > value(p)), len(ps))
        online = p["name"] in mc.online
        title = next(t for need, t in TITLES if p.get("time", 0) / 3600 >= need)
        e = discord.Embed(title="\U0001F4CA %s" % esc(p["name"]), color=GREEN if online else BLURPLE,
                          description="**%s**\n%s" % (title, "\U0001F7E2 Online now" if online else
                                                      "Last seen %s ago" % ago(time.time() - p.get("last", time.time()))))
        e.add_field(name="⏱ Time played", value="**%s**\n%s" % (ago(p.get("time", 0)), rank("time")))
        if p.get("world"):
            e.add_field(name="⚔ Mobs killed", value="**%s**\n%s" % (number(p["mobs"]), rank("mobs")))
        e.add_field(name="\U0001F480 Deaths", value="**%s**%s" % (number(p.get("deaths")), (
            "\n%.1f mobs per death" % kd(p)) if p.get("world") else ""))
        if p.get("world"):
            e.add_field(name="⛏ Blocks mined", value="**%s**\n%s" % (number(p["mined"]), rank("mined")))
            e.add_field(name="\U0001F48E Diamond ore", value="**%s**%s" % (number(p["diamonds"]), (
                "\n%s ancient debris" % number(p["debris"])) if p.get("debris") else ""))
            e.add_field(name="\U0001F9ED Travelled", value="**%s**\n%s" % (km(p["dist"]), rank("dist")))
        e.add_field(name="⭐ Advancements", value="**%s**" % number(p.get("adv")))
        if p.get("pvp"):
            e.add_field(name="\U0001F5E1 Player kills", value="**%s**" % number(p["pvp"]))
        if p.get("joins"):
            e.add_field(name="\U0001F6AA Sessions", value="**%s**%s" % (number(p["joins"]), (
                "\nlongest %s" % ago(p["longest"])) if p.get("longest") else ""))
        if p.get("chats"):
            e.add_field(name="\U0001F4AC Chat", value="**%s** messages" % number(p["chats"]))
        life = [text % number(p[k]) for k, text in (("fish", "\U0001F3A3 %s fish"), ("bred", "\U0001F404 %s animals bred"),
                                                    ("trades", "\U0001F4B0 %s trades"), ("enchants", "✨ %s enchantments"))
                if p.get(k)]
        if life:
            e.add_field(name="\U0001F33E Life", value=" · ".join(life), inline=False)
        foe = p.get("top_killer") or max((p.get("killed_by") or {}).items(), key=lambda kv: kv[1], default=None)
        if foe:
            e.add_field(name="\U0001F608 Nemesis", value="**%s** (%s×)" % (nice(foe[0]), number(foe[1])), inline=False)
        b = badges(p)
        if b:
            e.add_field(name="\U0001F3C5 Badges", value="\n".join(b)[:1024], inline=False)
        facts = fun_facts(p)
        if facts:
            e.add_field(name="\U0001F3B2 Fun fact", value=random.choice(facts), inline=False)
        e.set_footer(text="From the game itself, updated every few minutes · /%s top for leaderboards" % M if p.get("world") else
                     "Counting since the bot joined · /%s top for leaderboards" % M)
        e.set_thumbnail(url="https://mc-heads.net/avatar/%s/64" % p["name"])
        await inter.response.send_message(embed=e)

    @group.command(name="top", description="Minecraft leaderboards: time played, mobs, blocks mined, diamonds and more")
    @app_commands.describe(what="What to rank by (default: time played)")
    @app_commands.choices(what=[app_commands.Choice(name=v[0], value=k) for k, v in TOP.items()])
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def top(inter: discord.Interaction, what: Optional[app_commands.Choice[str]] = None):
        label, icon, value, show = TOP[what.value if what else "time"]
        ps = mc.stats.everyone()
        rows = sorted((p for p in ps if value(p)), key=value, reverse=True)[:10]
        lines = ["%s **%s** · %s%s" % (MEDALS[i] if i < 3 else "`%2d.`" % (i + 1), esc(p["name"]), show(value(p)),
                                      " \U0001F7E2" if p["name"] in mc.online else "") for i, p in enumerate(rows)]
        e = info_embed("%s Minecraft · %s" % (icon, label), "\n".join(lines) or "Nobody on this list yet.")
        e.set_footer(text="%d players · /%s stats <player> for details" % (len(ps), M))
        await inter.response.send_message(embed=e)

    # ---------------- control
    @group.command(name="server", description="Start, stop or restart the Minecraft server (admin)")
    @app_commands.choices(action=[app_commands.Choice(name=n, value=n) for n in ("start", "stop", "restart")] + (
        [app_commands.Choice(name="off: stop it and switch its whole container off", value="off")]
        if bot.power is not None and bot.power.can("mc") else []))
    @app_commands.describe(delay="Seconds of warning for the players before stop/restart (default 10)")
    async def server(inter: discord.Interaction, action: app_commands.Choice[str], delay: Optional[int] = 10):
        if not await require_admin(inter):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        act = action.value
        await inter.response.defer()
        delay = max(0, min(delay or 0, 300))
        if mc.switched_off():
            if act in ("stop", "off"):
                await inter.followup.send(embed=embed("\U0001F4A4 Already off", "Start it with `/%s server start`." % mc.cfg.mc_command, SLATE))
                return
            act = "start"
            note = await inter.followup.send(embed=embed("\U0001F50C Switching the container on…",
                                                         "This takes about a minute.", YELLOW, footer=by(inter)), wait=True)
            err = await mc.wake()
            if err:
                await note.edit(embed=err_embed(err, "Couldn't switch it on"))
                return
            await note.edit(embed=ok_embed("Container is on", None, footer=by(inter)))
        off = act == "off"
        act = "stop" if off else act
        if act != "start" and mc.reachable() and mc.online and delay:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server %s in %d seconds" % (
                    "restarting" if act == "restart" else "stopping", delay), "color": "red", "bold": True}))
            except Exception:
                pass
            await asyncio.sleep(delay)
        rc, out = await mc.ssh(act, timeout=240)
        if rc == 0 and off:
            msg = await inter.followup.send(embed=embed("\U0001F50C Switching the container off…", "The world was saved.",
                                                        YELLOW, footer=by(inter)), wait=True)
            err = await bot.power.switch_off("mc")
            await mc.poll()
            await msg.edit(embed=err_embed(err, "Couldn't switch it off") if err else embed(
                "\U0001F4A4 Minecraft is switched off", "The container's memory is free again.\n"
                "Play again with `/%s server start`." % mc.cfg.mc_command, GREEN, footer=by(inter)))
            return
        if rc == 0:
            await inter.followup.send(embed=ok_embed("Minecraft server: %s" % act, {
                "start": "Starting. I'll say here and in the console channel when players can join.",
                "stop": "The world was saved and the server stopped.",
                "restart": "Restarting. I'll say when players can join."}[act], footer=by(inter)))
            mc.service = {}
            if act == "restart" or (act == "start" and not mc.reachable()):
                mc.set_state("starting", "command")
        else:
            await inter.followup.send(embed=err_embed("`%s` failed:\n```\n%s\n```" % (
                act, (out or mc.ssh_error or "no output")[-1200:]), "Couldn't %s it" % act))

    @group.command(name="cmd", description="Run a Minecraft console command and see the answer (admin)")
    @app_commands.describe(command="e.g. list, time set day, give Steve diamond 5")
    async def cmd(inter: discord.Interaction, command: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        log.info("Minecraft command from %s: %s", inter.user, command)
        await run(inter, command, "⛏ /%s" % command.lstrip("/")[:200])

    @group.command(name="announce", description="Show a big message to everyone in Minecraft (admin)")
    async def announce(inter: discord.Interaction, message: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        text = mc_clean(" ".join(message.split()))[:200]
        if not await need_server(inter):
            return
        try:
            await mc.command("title @a times 10 80 20")
            await mc.command("title @a subtitle " + _json.dumps({"text": text, "color": "yellow"}))
            await mc.command("title @a title " + _json.dumps({"text": "Announcement", "color": "gold", "bold": True}))
            await mc.command("tellraw @a " + _json.dumps([{"text": "[Announcement] ", "color": "gold"},
                                                           {"text": text, "color": "yellow"}]))
        except Exception:
            await inter.followup.send(embed=err_embed("The Minecraft console didn't answer.", "No answer"))
            return
        await inter.followup.send(embed=ok_embed("Announced", esc(text), footer=by(inter)))

    @group.command(name="kick", description="Kick a player from Minecraft (admin)")
    @app_commands.autocomplete(player=online_autocomplete)
    async def kick(inter: discord.Interaction, player: str, reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "kick %s %s" % (player, mc_clean(reason or "Kicked by an admin")[:200]), "", "Kicked " + player)

    @group.command(name="ban", description="Ban a player from Minecraft (admin)")
    @app_commands.autocomplete(player=known_autocomplete)
    async def ban(inter: discord.Interaction, player: str, reason: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "ban %s %s" % (player, mc_clean(reason or "Banned by an admin")[:200]), "", "Banned " + player)

    @group.command(name="unban", description="Unban a Minecraft player (admin)")
    @app_commands.autocomplete(player=banned_autocomplete)
    async def unban(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "pardon %s" % player, "", "Unbanned " + player)

    @whitelist.command(name="add", description="Let a player join while the whitelist is on (admin)")
    async def wl_add(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "whitelist add %s" % player, "", "Whitelist")

    @whitelist.command(name="remove", description="Take a player off the whitelist (admin)")
    @app_commands.autocomplete(player=known_autocomplete)
    async def wl_remove(inter: discord.Interaction, player: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "whitelist remove %s" % player, "", "Whitelist")

    @whitelist.command(name="list", description="Who is on the whitelist (admin)")
    async def wl_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer(ephemeral=True)
        await run(inter, "whitelist list", "\U0001F4CB Whitelist")

    @whitelist.command(name="on", description="Only whitelisted players may join (admin)")
    async def wl_on(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if await run(inter, "whitelist on", "", "Whitelist on") is not None:
            mc._props_at = 0

    @whitelist.command(name="off", description="Anyone may join (admin)")
    async def wl_off(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        if await run(inter, "whitelist off", "", "Whitelist off") is not None:
            mc._props_at = 0

    @group.command(name="op", description="Make a player a Minecraft operator, or take it away (server owner)")
    @app_commands.autocomplete(player=known_autocomplete)
    @app_commands.describe(remove="True = take operator away (deop)")
    async def op(inter: discord.Interaction, player: str, remove: bool = False):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        await inter.response.defer()
        if bad_name(player):
            return await name_error(inter, player)
        await run(inter, "%s %s" % ("deop" if remove else "op", player), "", "Operator")

    # ---------------- world settings (no cheats here on purpose: no give, tp, gamemode, time, ...)
    RULES = {   # name since 1.21.11: (what it does, name before that)
        "pvp": ("Players can hurt each other", "pvp"),
        "players_sleeping_percentage": ("Percentage that must sleep to skip the night", "playersSleepingPercentage"),
        "show_death_messages": ("Deaths are shown in chat", "showDeathMessages"),
    }

    async def admin_run(inter, names, cmd, ok_title):
        """The start every command below shares: rights, names, then run it."""
        if not await require_admin(inter):
            return
        await inter.response.defer()
        for n in names:
            if bad_name(n):
                return await name_error(inter, n)
        await run(inter, cmd, "", ok_title)

    @world.command(name="difficulty", description="Peaceful, easy, normal or hard (admin)")
    @app_commands.choices(to=[app_commands.Choice(name=n, value=n) for n in ("peaceful", "easy", "normal", "hard")])
    async def difficulty(inter: discord.Interaction, to: app_commands.Choice[str]):
        await admin_run(inter, [], "difficulty %s" % to.value, "Difficulty: %s" % to.value)
        mc._props_at = 0

    @world.command(name="rule", description="See or change a game rule, like how many players must sleep (admin)")
    @app_commands.describe(value="true, false or a number (empty = show what it is now)")
    @app_commands.choices(rule=[app_commands.Choice(name="%s: %s" % (k, v[0]), value=k) for k, v in RULES.items()])
    async def rule(inter: discord.Interaction, rule: app_commands.Choice[str], value: Optional[str] = None):
        value = (value or "").strip().lower()
        value = {"on": "true", "yes": "true", "off": "false", "no": "false"}.get(value, value)
        if value and not re.match(r"^(true|false|\d{1,5})$", value):
            await inter.response.send_message(embed=err_embed("Use `true`, `false` or a number."), ephemeral=True)
            return
        if not await require_admin(inter):
            return
        await inter.response.defer()
        name = rule.value
        if mc.reachable():
            try:            # older versions have other names for the rules
                if MC_FAILED_RE.search(await mc.command("gamerule %s" % name)):
                    name = RULES[name][1]
            except (ConnectionError, PermissionError, OSError, asyncio.TimeoutError):
                pass        # run() says what's wrong
        await run(inter, ("gamerule %s %s" % (name, value)).strip(), "", RULES[rule.value][0])

    @world.command(name="save", description="Save the world to disk right now (admin)")
    async def world_save(inter: discord.Interaction):
        await admin_run(inter, [], "save-all", "World saved")

    @group.command(name="update", description="Update Minecraft to the newest version (admin)")
    async def update(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        await inter.response.defer()
        msg = await inter.followup.send(embed=embed("⬇ Updating Minecraft…", "Backing up the world, then downloading "
                                                    "the newest version. This takes a few minutes.", ORANGE,
                                                    footer=by(inter)), wait=True)
        if mc.online:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server updating: back in a few minutes",
                                                              "color": "red", "bold": True}))
            except Exception:
                pass
        mc.busy = "update"
        try:
            rc, out = await mc.ssh("update", timeout=1800)
        finally:
            mc.busy = ""
        info_kv = mc.kv(out)
        mc._props_at = mc._backups_at = 0
        if rc == 0:
            text = ("Now on **%s**." % esc(info_kv["version"])) if info_kv.get("version") else "Done."
            if info_kv.get("changed") == "no":
                text = "Already the newest version (%s)." % esc(info_kv.get("version", "?"))
            await msg.edit(embed=ok_embed("Minecraft updated", text, footer=by(inter)))
        else:
            await msg.edit(embed=embed("⛔ Update failed", None, RED, output=out.splitlines()[-25:], footer=by(inter)))

    @group.command(name="diagnose", description="Check the Minecraft server; with Claude, explains what's wrong (admin)")
    @app_commands.checks.cooldown(1, 60, key=lambda i: i.guild_id)
    async def diagnose(inter: discord.Interaction, question: Optional[str] = None):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        await inter.followup.send(embed=await mc.diagnose(question or ""))

    # ---------------- backups
    async def backup_autocomplete(inter, current):
        items = await mc.load_backups(max_age=60)
        cur = current.lower()
        return [app_commands.Choice(name=("%s%s · %s · %s ago" % ("\U0001F4CC " if b["kept"] else "", b["name"],
                                                                 human_size(b["size"]), ago(time.time() - b["time"])))[:100],
                                    value=b["name"]) for b in items if cur in b["name"].lower()][:25]

    @backup.command(name="now", description="Make a Minecraft world backup now (admin)")
    async def backup_now(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        ok, text = await mc.run_backup("manual", by(inter))
        await inter.followup.send(embed=ok_embed("Backup made", text) if ok else err_embed(text, "Backup failed"))

    @backup.command(name="list", description="The Minecraft world backups (admin)")
    async def backup_list(inter: discord.Interaction):
        if not await require_admin(inter):
            return
        await inter.response.defer(ephemeral=True)
        items = await mc.load_backups(max_age=0)
        if not items:
            await inter.followup.send(embed=info_embed("\U0001F4BE Minecraft backups", "No backups yet%s." % (
                " (SSH: %s)" % mc.ssh_error if mc.ssh_error else "")), ephemeral=True)
            return
        lines = ["%s`%s` · %s · %s ago" % ("\U0001F4CC " if b["kept"] else "", b["name"], human_size(b["size"]),
                                           ago(time.time() - b["time"])) for b in items[:30]]
        await inter.followup.send(embed=info_embed("\U0001F4BE Minecraft backups (%d)" % len(items), "\n".join(lines),
                                                   footer="\U0001F4CC = kept forever · every %gh" % bot.cfg.mc_backup_hours),
                                  ephemeral=True)

    @backup.command(name="keep", description="Keep a known-good Minecraft backup forever (admin)")
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_keep(inter: discord.Interaction, backup: str):
        if not await require_admin(inter):
            return
        await inter.response.defer()
        rc, out = await mc.ssh("keep", backup, timeout=30)
        mc._backups_at = 0
        await inter.followup.send(embed=ok_embed("Kept forever", "`%s`" % esc(backup)) if rc == 0 else
                                  err_embed(out[-500:] or "No such backup.", "Couldn't keep it"))

    @backup.command(name="restore", description="Put a Minecraft world backup back: everything since then is lost (owner)")
    @app_commands.autocomplete(backup=backup_autocomplete)
    async def backup_restore(inter: discord.Interaction, backup: str):
        if not await require(inter, bot.is_owner, "to be the server owner"):
            return
        if mc.busy:
            await inter.response.send_message(embed=err_embed("Wait: a %s is running." % mc.busy), ephemeral=True)
            return
        await inter.response.defer()
        items = await mc.load_backups(max_age=0)
        if not any(b["name"] == backup for b in items):
            await inter.followup.send(embed=err_embed("No backup called `%s`. Pick one from the list." % esc(backup)))
            return
        msg = await inter.followup.send(embed=embed("\U0001F4E6 Restoring the Minecraft world…", (
            "Stopping the server, making a safety backup of the world as it is now, then putting `%s` back." % backup),
            ORANGE, footer=by(inter)), wait=True)
        if mc.online:
            try:
                await mc.command('tellraw @a ' + _json.dumps({"text": "Server restoring a backup: stopping in 10 seconds",
                                                              "color": "red", "bold": True}))
            except Exception:
                pass
            await asyncio.sleep(10)
        mc.busy = "restore"
        try:
            rc, out = await mc.ssh("restore", backup, timeout=3600)
        finally:
            mc.busy = ""
        mc._backups_at = 0
        if rc == 0:
            safety = mc.kv(out).get("safety", "")
            await msg.edit(embed=ok_embed("World restored", "`%s` is back. The server is starting; I'll say when "
                                          "players can join.%s" % (backup, "\nThe world as it was is kept as `%s`." %
                                                                   safety if safety else ""), footer=by(inter)))
            mc.set_state("starting", "restore")
        else:
            await msg.edit(embed=embed("⛔ Restore failed", None, RED, output=out.splitlines()[-25:], footer=by(inter)))

    # ---------------- setup
    @setup.command(name="console", description="Channel for the live Minecraft console (leave empty = off)")
    async def setup_console(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "MC_CONSOLE_CHANNEL_ID", "mc_console_channel", channel, "Minecraft console")

    @setup.command(name="chat", description="Channel for Minecraft chat, joins, deaths (leave empty = off)")
    async def setup_chat(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if await require(inter, bot.is_setup_admin, "Administrator permission"):
            await set_channel(inter, "MC_CHAT_CHANNEL_ID", "mc_chat_channel", channel, "Minecraft chat")

    @setup.command(name="backups", description="Channel where Minecraft backups are posted (empty = off)")
    async def setup_backups(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        here = bot.gs(inter.guild)
        here.mc_backup_channel = channel.id if channel else 0
        here.save("MC_BACKUP_CHANNEL_ID", channel.id if channel else "")
        if channel:
            await inter.response.send_message(embed=ok_embed("Minecraft backup channel set", (
                "Backups are posted in %s (every %gh, when someone played), with the file when it fits. "
                "They are always kept on the Minecraft server too.%s") % (
                channel.mention, bot.cfg.mc_backup_hours, missing_perms(channel))))
        else:
            await inter.response.send_message(embed=ok_embed("Minecraft backup channel turned off"))

    @setup.command(name="info", description="A live Minecraft info display in a channel (empty = off)")
    @app_commands.describe(channel="Channel for the display (one message that updates every minute)",
                           address="The address players connect to, e.g. mc.example.com",
                           name="Name shown on the display")
    async def setup_info(inter: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                         address: Optional[str] = None, name: Optional[str] = None):
        if not await require(inter, bot.is_setup_admin, "Administrator permission"):
            return
        c, here = bot.cfg, bot.gs(inter.guild)
        if (address is not None or name is not None) and not bot.is_home_admin(inter.user):
            address = name = None
        if address is not None:
            c.mc_address = address.strip()
            c.save("MC_ADDRESS", c.mc_address)
        if name is not None:
            c.mc_name = name.strip()[:100]
            c.save("MC_NAME", c.mc_name)
        if channel is None:
            if address is None and name is None:
                here.mc_info_channel = here.mc_info_message = 0
                here.save("MC_INFO_CHANNEL_ID", "")
                here.save("MC_INFO_MESSAGE_ID", "")
                await inter.response.send_message(embed=ok_embed("Minecraft info display turned off"))
            else:
                await inter.response.send_message(embed=ok_embed("Saved", "Address: `%s`" % (c.mc_address or "not set")))
            return
        here.mc_info_channel, here.mc_info_message = channel.id, 0
        here.save("MC_INFO_CHANNEL_ID", channel.id)
        here.save("MC_INFO_MESSAGE_ID", "")
        await inter.response.send_message(embed=ok_embed("Minecraft info display set", (
            "The display appears in %s within a minute and updates every minute.%s%s") % (
            channel.mention, "" if c.mc_address else "\nTip: add `address:` so players know where to join.",
            missing_perms(channel))))
        await mc.refresh_info()

    return group
# --------------------------------------------------------------------------- shell command: 7dtd repair | scan | backup | diagnose

CLI_HELP = """Usage: 7dtd <command>

  repair     fix a server that's stuck while starting (damaged world files)
             add --yes to skip the question, --reset-ok to also reset areas without a good backup
  scan       only check the world files, change nothing
  backup     make a world backup now
  backups    list the world backups
  restore    put a backup back:  7dtd restore <backup name|newest>  (only the damaged map parts)
             add --whole-world to put the whole world back, --reset-ok, --yes
  link       (in the bot's own container) check the connection to the game's container and to Proxmox
  diagnose   check the server; with ANTHROPIC_API_KEY set, Claude explains what's wrong
"""


def cli_print(title, text=""):
    plain = re.sub(r"\*\*|`|\*", "", text)
    print("\n== %s ==\n%s" % (re.sub(r"[^\x20-\x7e]", "", title).strip(), plain))


async def cli_watch(cfg):
    """A StartupWatch that has read the current game log."""
    watch, gamelog = StartupWatch(), GameLog(cfg)

    async def pump():
        lines, replay = gamelog.read_new()
        for line in lines:
            watch.feed(line, live=not replay)
    await pump()
    if not game_process_running():
        watch.state = "offline"
    return watch, pump


async def cli_link(cfg):
    """Can the bot, from its own container, reach the game's container, the console and Proxmox?"""
    global GAME
    if not cfg.game_host:
        print("The game runs on this machine, so there is no link to check.")
        return 0
    GAME = RemoteGame(cfg)
    task = asyncio.get_running_loop().create_task(GAME.run())
    ok = await GAME.wait_ready(25)
    if not ok:
        print("GAME     not reachable: %s" % (GAME.error or "no answer"))
    else:
        running = GAME.running
        print("GAME     linked (helper v%s), server %s, %d world backup(s), world: %s" % (
            GAME.version, "running" if running else "not running", len(list_backups(cfg)), find_save_dir(cfg) or "not found"))
        if running:
            up = asyncio.Event()

            async def state(connected, reason):
                if connected:
                    up.set()
            t = TelnetClient("127.0.0.1", cfg.game_tunnel_port, cfg.telnet_password, lambda line: None, state)
            t.tunnel = True
            t2 = asyncio.get_running_loop().create_task(t.run())
            try:
                await asyncio.wait_for(up.wait(), 15)
                print("CONSOLE  connected")
            except asyncio.TimeoutError:
                print("CONSOLE  no answer (normal while the game is still loading)")
            t2.cancel()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    power = Power.make(cfg)
    if power is None:
        print("PROXMOX  not set up: the bot can't switch containers on or off")
    else:
        for which, i in power.ids.items():
            state = await power.refresh(which)
            print("PROXMOX  container %d: %s" % (i, state or "can't read it (%s)" % power.error))
    return 0 if ok else 1


async def cli_main(cfg, cmd, flags):
    N = cfg.command_name
    if cmd == "link":
        return await cli_link(cfg)
    if cfg.game_host and cmd not in ("help", "--help", "-h"):
        print("The game runs in another container%s. Run this there, or use /%s in Discord." % (
            " (%d)" % cfg.game_ct if cfg.game_ct else "", N))
        return 1
    if cmd == "scan":
        watch, _ = await cli_watch(cfg)
        save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
        if not save:
            print("Couldn't find the world's save folder (set SAVE_DIR= in %s)." % cfg.path)
            return 1
        damaged, leftovers = scan_save(save, watch.region_errors)
        print("World:  %s\nServer: %s" % (save, watch.state))
        if not damaged and not leftovers:
            print("All region files look healthy.")
            return 0
        plan = restore_plan(cfg, list(damaged), save)
        for n, why in damaged.items():
            print("  DAMAGED  %-20s %-28s %s" % (n, why, "good copy in " + plan[n]["name"] if plan[n] else "no good backup"))
        for n in leftovers:
            print("  LEFTOVER %s" % n)
        print("\nFix it with:  7dtd repair")
        return 2
    if cmd == "backup":
        save = find_save_dir(cfg)
        if not save:
            print("Couldn't find the world's save folder (set SAVE_DIR= in %s)." % cfg.path)
            return 1
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running.")
            return 1
        try:
            if game_process_running():
                await telnet_oneshot(cfg, ["saveworld"])
            b = await make_backup(cfg, save)
        finally:
            lock.release()
        print("Backup made: %s (%s)" % (b["path"], human_size(b["size"])))
        return 0
    if cmd == "backups":
        items = list_backups(cfg)
        if not items:
            print("No backups yet (folder: %s). Make one with: 7dtd backup" % backup_folder(cfg))
        for b in items:
            print("  %-45s %s" % (b["name"], re.sub(r"[^\x20-\x7e]", "", backup_label(b).replace("\U0001F4CC", "[kept]")).strip()))
        return 0
    if cmd == "restore":
        names = [a for a in flags if not a.startswith("--")]
        items = list_backups(cfg)
        whole = "--whole-world" in flags
        if not names:
            print("Which backup? Pick one from: 7dtd backups   (or use: 7dtd restore newest)")
            return 1
        if names[0] == "newest":
            b = next((x for x in items if not x["damaged"]), None)
        else:
            b = next((x for x in items if names[0] in (x["name"], x["name"][:-7], x["name"][6:21])), None)
        if not b:
            print("No such backup. See: 7dtd backups")
            return 1
        if whole and b["damaged"]:
            print("That backup has damaged files (%s); pick a clean one for the whole world." % ", ".join(b["damaged"]))
            return 1
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running (maybe from Discord).")
            return 1
        try:
            watch, pump = await cli_watch(cfg)
            if "--yes" not in flags and sys.stdin.isatty():
                print("Backup: %s\nI'll stop the game server, make a safety backup and put back %s." % (
                    b["name"], "the WHOLE world" if whole else "the damaged map parts"))
                if input("Continue? [Y/n] ").strip().lower() not in ("", "y", "yes"):
                    return 1

            async def progress(text):
                print("  " + re.sub(r"[^\x20-\x7e]", "", text).strip())
            rep = await restore_world(cfg, GameControl(cfg), watch, pump, progress, b,
                                      only_damaged=not whole, allow_reset="--reset-ok" in flags)
        finally:
            lock.release()
        title, text, _ = restore_summary(rep, N)
        cli_print(title, text.replace("`what: whole world`", "--whole-world").replace("`allow_reset:True`", "--reset-ok"))
        return 0 if rep.get("result") in ("ready", "clean", "not_started", "timeout") else 1
    if cmd == "diagnose":
        watch, _ = await cli_watch(cfg)
        report = diagnosis_report(cfg, watch, None)
        print(report)
        if cfg.anthropic_key:
            print("\nAsking Claude…")
            title, text = await ask_claude(cfg, report, " ".join(a for a in flags if not a.startswith("--")))
            cli_print(title, text)
        else:
            print("\n(Add ANTHROPIC_API_KEY to %s to also get Claude's explanation.)" % cfg.path)
        return 0
    if cmd == "repair":
        lock = RepairLock()
        if not lock.acquire():
            print("A repair, restore or backup is already running (maybe from Discord).")
            return 1
        try:
            watch, pump = await cli_watch(cfg)
            allow_reset = "--reset-ok" in flags
            print("Server: %s" % watch.state)

            async def progress(text):
                print("  " + re.sub(r"[^\x20-\x7e]", "", text).strip())
            if "--yes" not in flags and sys.stdin.isatty():
                save = find_save_dir(cfg, watch.region_errors[0] if watch.region_errors else None)
                damaged, _ = scan_save(save, watch.region_errors) if save else ({}, [])
                if damaged:
                    print("Damaged world files: %s" % ", ".join(damaged))
                    print("I'll stop the game server, make a safety backup, fix these files and start it again.")
                    if input("Continue? [Y/n] ").strip().lower() not in ("", "y", "yes"):
                        return 1
            rep = await repair_world(cfg, GameControl(cfg), watch, pump, progress, allow_reset=allow_reset)
        finally:
            lock.release()
        title, text, _ = repair_summary(rep, N)
        text = text.replace("/%s repair allow_reset:True" % N, "7dtd repair --reset-ok")
        cli_print(title, text)
        return 0 if rep.get("result") in ("ready", "clean", "fixed_offline", "not_started") else 1
    print(CLI_HELP)
    return 0 if cmd in ("help", "--help", "-h") else 1


# --------------------------------------------------------------------------- main


async def amain(cfg):
    global GAME
    if cfg.game_host:
        GAME = RemoteGame(cfg)
    bot = Bridge(cfg)
    async with bot:
        await bot.start(cfg.token)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("discord").setLevel(logging.WARNING)
    args = sys.argv[1:]
    cli = None
    agent = bool(args) and args[0] == "--agent"
    if agent:
        args = args[1:]
    if args and args[0] == "--cli":
        cli = args[1] if len(args) > 1 else "help"
        args = args[2:]
    flags = [a for a in args if a.startswith("--") or not a.endswith(".env")]
    paths = [a for a in args if a.endswith(".env")]
    path = paths[0] if paths else os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.env")
    cfg = Config(path)
    if agent:
        logging.getLogger().setLevel(logging.ERROR)
        raise SystemExit(asyncio.run(Agent(cfg).run()))
    if cli:
        logging.getLogger().setLevel(logging.WARNING)
        raise SystemExit(asyncio.run(cli_main(cfg, cli, flags)))
    if not cfg.token:
        raise SystemExit("DISCORD_TOKEN is not set in %s" % path)
    try:
        asyncio.run(amain(cfg))
    except discord.LoginFailure:
        raise SystemExit("Discord rejected the bot token. Check DISCORD_TOKEN in %s" % path)
    except discord.PrivilegedIntentsRequired:
        raise SystemExit(
            "Enable 'MESSAGE CONTENT INTENT' for your bot: Discord Developer Portal -> your app -> Bot -> "
            "Privileged Gateway Intents."
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
__7DTD_BOT_PY__

if [[ $MODE == game-side ]]; then install_game_side; exit 0; fi

if [[ $KEEP_CONFIG == 0 ]]; then
  umask_old=$(umask); umask 077
  cat >"$APP_DIR/config.env" <<EOF
# 7 Days to Die <-> Discord bridge settings. Edit, then: sudo systemctl restart ${APP_NAME}
# Values are taken literally (no quotes needed).
DISCORD_TOKEN=${DISCORD_TOKEN}
CONSOLE_CHANNEL_ID=${CONSOLE_CHANNEL_ID}
CHAT_CHANNEL_ID=${CHAT_CHANNEL_ID}
ADMIN_ROLE_ID=${ADMIN_ROLE_ID}
# Private channel with a shell on this machine (set it with /bot shell); extra allowed user IDs
SHELL_CHANNEL_ID=
SHELL_USER_IDS=

TELNET_HOST=${TELNET_HOST}
TELNET_PORT=${TELNET_PORT}
TELNET_PASSWORD=${TELNET_PASSWORD}

START_CMD=${START_CMD}
STOP_CMD=${STOP_CMD}
RESTART_CMD=${RESTART_CMD}

# Regex of console lines NOT to post in Discord (default hides the periodic FPS/memory stats line)
CONSOLE_EXCLUDE=INF Time: [0-9.]+m FPS:
# How Discord messages appear in game ({name}, {message}; [RRGGBB]..[-] = colour)
CHAT_FORMAT=[5865F2][Discord][-] {name}: {message}
# Also relay party/friends chat (true/false)
RELAY_ALL_CHAT=false
# true = this token is also used by another bot program (don't change the bot's status text)
SHARED_BOT=${SHARED_BOT:-false}
# Name of the game command group: /7dtd status, /7dtd players, ... (also BOT_COMMAND=bot, HELP_COMMAND=help)
COMMAND_NAME=7dtd
RUN_USER=root

# The bot updates itself from here (/bot update). AUTO_UPDATE_BOT=false = only announce new versions
UPDATE_URL=${DEFAULT_UPDATE_URL}
AUTO_UPDATE_BOT=true
BOT_UPDATE_CHECK_HOURS=6
EOF
  umask "$umask_old"
else
  BOT_ID=""; SHARED_BOT=$(sed -n 's/^SHARED_BOT=//p' "$APP_DIR/config.env" | head -n1)
  # older versions ran the bot as the game's user; it now runs as root (server start + shell channel)
  GAME_USER=$(sed -n 's/^RUN_USER=//p' "$APP_DIR/config.env" | head -n1)
  [[ -n $GAME_USER ]] && id "$GAME_USER" >/dev/null 2>&1 || GAME_USER=root
  set_conf RUN_USER root
  rm -f "$SUDOERS_FILE"
  START_CMD=$(sed -n 's/^START_CMD=//p' "$APP_DIR/config.env" | head -n1)
  if [[ -z $START_CMD && $UPDATE_ONLY == 0 ]]; then
    SERVER_CONFIG=${SERVER_CONFIG:-}
    [[ -z $SERVER_CONFIG ]] && pick_server_config
    [[ -n $SERVER_CONFIG ]] && GAME_USER=$(stat -c %U "$SERVER_CONFIG")
    configure_start_stop
    set_conf START_CMD "$START_CMD"; set_conf STOP_CMD "$STOP_CMD"; set_conf RESTART_CMD "$RESTART_CMD"
  fi
  if [[ $UPDATE_ONLY == 0 ]] && ! grep -qE '^(STEAMCMD|UPDATE_CMD)=.+' "$APP_DIR/config.env"; then
    configure_updates
  fi
fi
apply_update_conf
if [[ $DEFAULT_UPDATE_URL == http* ]] && ! grep -q '^UPDATE_URL=' "$APP_DIR/config.env"; then
  printf '\n# The bot updates itself from here (/bot update). AUTO_UPDATE_BOT=false = only announce new versions\n' >>"$APP_DIR/config.env"
  set_conf UPDATE_URL "$DEFAULT_UPDATE_URL"
  set_conf AUTO_UPDATE_BOT true
  set_conf BOT_UPDATE_CHECK_HOURS 6
fi
write_self_update_helper
write_game_stop_helper
harden_game_service
if ! grep -q '^BACKUP_HOURS=' "$APP_DIR/config.env"; then
  cat >>"$APP_DIR/config.env" <<'EOF'

# World backups: every N hours, how many to keep, upload to the backups channel
BACKUP_HOURS=6
BACKUP_KEEP=8
BACKUP_UPLOAD=true
# Fix a server that's stuck on damaged world files by itself (only from backups; never resets map areas)
AUTO_REPAIR=true
# Claude explains problems (/7dtd diagnose). Paste an API key from console.anthropic.com, then restart the bot
ANTHROPIC_API_KEY=
EOF
fi
if ! grep -q '^ALLOWED_GUILD_IDS=' "$APP_DIR/config.env"; then
  cat >>"$APP_DIR/config.env" <<'EOF'

# The only Discord servers the bot works in (server IDs, comma separated). Each gets ALL commands,
# with its own channels and admin role. Empty = the server with the bot's channels.
ALLOWED_GUILD_IDS=
# Discord user IDs that always have owner rights (comma separated)
OWNER_IDS=
EOF
fi
if ! grep -q '^RIOT_API_KEY=' "$APP_DIR/config.env"; then
  cat >>"$APP_DIR/config.env" <<'EOF'

# League of Legends (/lol). Champion, item, teams and patch commands work without a key.
# For /lol profile, live, rotation and leaderboard: a key from developer.riotgames.com, then restart the bot
RIOT_API_KEY=
# Your server: euw1, eun1, na1, kr, br1, la1, la2, oc1, tr1, ru, jp1, ph2, sg2, th2, tw2, vn2, me1
LOL_REGION=euw1
LOL_ENABLED=true
EOF
fi
RUN_USER=root

info "Installing discord.py (Python virtual environment)"
[[ -x "$APP_DIR/venv/bin/python" ]] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --disable-pip-version-check --upgrade "discord.py>=2.3,<3"
"$APP_DIR/venv/bin/pip" install -q --disable-pip-version-check --upgrade "anthropic>=2.19" \
  || warn "Couldn't install the Claude package: /7dtd diagnose will work without Claude's explanation."
write_cli "$APP_DIR/config.env"
"$APP_DIR/venv/bin/python" -m py_compile "$APP_DIR/bot.py"
chown -R "$RUN_USER": "$APP_DIR"
chmod 600 "$APP_DIR/config.env"
ok "Bot installed"

# ----------------------------------------------------------------- service
if [[ $HAS_SYSTEMD == 1 ]]; then
  cat >"$UNIT_FILE" <<EOF
[Unit]
Description=7 Days to Die <-> Discord bridge
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/venv/bin/python -u ${APP_DIR}/bot.py ${APP_DIR}/config.env
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  if [[ $NO_START == 1 ]]; then ok "Bot is ready to start"; exit 0; fi
  systemctl enable "$SERVICE" >/dev/null 2>&1
  systemctl restart "$SERVICE"
  sleep 6
  if systemctl is-active --quiet "$SERVICE"; then
    ok "Service '${APP_NAME}' is running and starts automatically on boot"
  else
    warn "The service did not stay up. Last log lines:"
    journalctl -u "$SERVICE" -n 15 --no-pager || true
  fi
else
  warn "systemd not found: start the bot yourself (e.g. in screen/tmux):"
  echo "     sudo -u $RUN_USER $APP_DIR/venv/bin/python $APP_DIR/bot.py $APP_DIR/config.env"
fi

echo
echo "${G}${B}Done!${N}"
if [[ -n ${BOT_ID:-} && ${SHARED_BOT:-false} != true ]]; then
  echo "  Invite the bot to your Discord server (if you haven't already):"
  echo "  ${C}https://discord.com/oauth2/authorize?client_id=${BOT_ID}&scope=bot+applications.commands&permissions=84032${N}"
fi
cat <<EOF
  • Pick/change channels in Discord:  /7dtd setup console | chat   and   /bot shell | admin-role
  • Console channel: live server log; admins can type any console command there.
  • Chat channel:    talk to players in game, and see joins/leaves/deaths.
  • Shell channel:   a shell on this machine, for the Discord server owner only.
  • All commands:    /help
  • Game server:     /7dtd status | players | server | update | kick | ban | unban | announce
                     /7dtd slap | spawn | horde | airdrop | time | cmd | repair | diagnose | backup | info
  • The bot itself:  /bot settings | update | status-line | admin-role | shell | shell-user
  • Minecraft:       /mc … once a Minecraft server is connected (see SETUP-GUIDE.md, Part M)
  • The bot keeps itself up to date (AUTO_UPDATE_BOT in config.env).
  • In this container's shell:  7dtd repair | scan | backup | diagnose

  Logs:        journalctl -u ${APP_NAME} -f
  Settings:    ${APP_DIR}/config.env   (then: systemctl restart ${APP_NAME})
  Update:      re-run the installer      Uninstall: sudo bash ${APP_DIR}/install.sh --uninstall
EOF
