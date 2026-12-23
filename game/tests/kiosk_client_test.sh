#!/bin/sh
# Tests for kiosk-client.sh's Exit handling, with stand-ins for godot,
# dbus-send, sleep and wlr-randr: only the Exit button's status (10) with
# EXIT_ACTION=poweroff may ask logind to power off.
#
#   sh game/tests/kiosk_client_test.sh [path to kiosk-client.sh]
set -u
client=${1:-$(dirname "$0")/../kiosk-client.sh}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
log=$tmp/calls
fake() { printf '#!/bin/sh\n%s\n' "$2" > "$tmp/bin/$1"; chmod +x "$tmp/bin/$1"; }
fake godot 'exit "$FAKE_GODOT"'
fake dbus-send "echo \"dbus-send \$*\" >> $log; exit \"\$FAKE_DBUS\""
fake sleep "echo \"sleep \$*\" >> $log"
fake wlr-randr 'exit 0'

failed=0
# run <godot status> <EXIT_ACTION> <dbus-send status> <want status> <want calls> <what>
run() {
    : > "$log"
    PATH="$tmp/bin:$PATH" FAKE_GODOT=$1 EXIT_ACTION=$2 FAKE_DBUS=$3 \
        sh "$client" --path /game > /dev/null 2>&1
    got=$?
    calls=$(tr '\n' ';' < "$log")
    if [ "$got" = "$4" ] && [ "$calls" = "$5" ]; then
        echo "ok    $6"
    else
        echo "FAIL  $6: status $got (want $4), calls '$calls' (want '$5')"
        failed=1
    fi
}

off="dbus-send --system --print-reply --reply-timeout=15000 --dest=org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager.PowerOff boolean:false;sleep infinity;"
run 10 poweroff 0 0 "$off" "Exit powers off, then holds the screen"
run 10 quit 0 10 "" "Exit without poweroff just ends the game"
run 10 "" 0 10 "" "EXIT_ACTION unset: no poweroff"
run 0 poweroff 0 0 "" "Ctrl+Q (status 0) never powers off"
run 143 poweroff 0 143 "" "Docker stopping the game never powers off"
run 1 poweroff 0 1 "" "a crash never powers off"
run 10 poweroff 1 10 "dbus-send --system --print-reply --reply-timeout=15000 --dest=org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager.PowerOff boolean:false;" \
    "poweroff refused: the game ends, so Docker brings it back"

# GAME_MODE: wlr-randr only takes a refresh rate exactly as the screen lists
# it, so "120" has to find the 119.982 Hz one.
fake wlr-randr "if [ \$# -gt 0 ]; then echo \"wlr-randr \$*\" >> $log; exit 0; fi
cat <<'LIST'
DP-3 \"A monitor\"
  Modes:
    1920x1080 px, 60.000000 Hz (preferred, current)
    1920x1080 px, 143.981003 Hz
    1920x1080 px, 119.982002 Hz
    1280x720 px, 120.000000 Hz
LIST"
# mode <GAME_MODE> <the mode wlr-randr should be asked for> <what>
mode() {
    want="wlr-randr --output DP-3 --mode $2;"
    GAME_MODE=$1 run 0 quit 0 0 "$want" "$3"
}
mode 1920x1080@120 1920x1080@119.982002Hz "GAME_MODE finds the nearest refresh rate"
mode 1920x1080@144Hz 1920x1080@143.981003Hz "GAME_MODE with Hz on the end"
mode 1280x720 1280x720 "GAME_MODE without a refresh rate"
mode 1920x1080@75 1920x1080@75 "GAME_MODE the screen doesn't have is passed on as it is"
mode "" 1920x1080@143.981003Hz "no GAME_MODE: the fastest at the preferred resolution"
exit "$failed"
