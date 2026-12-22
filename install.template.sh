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
DEFAULT_UPDATE_URL="__UPDATE_URL__"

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
__BOT_PY__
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
