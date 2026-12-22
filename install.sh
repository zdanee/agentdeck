#!/usr/bin/env bash
# Agent Deck installer - Debian/Ubuntu/Pop!_OS/Mint, Fedora/RHEL/Rocky/Alma, Arch/Manjaro/CachyOS,
# openSUSE. Run as your normal user (it asks for sudo only to install missing packages):
#
#   curl -fsSL https://raw.githubusercontent.com/zdanee/agentdeck/main/install.sh | bash
#
# or from a checkout: ./install.sh   (then that checkout is what gets installed)
#
#   DECK_DIR=...        where to put the code (default ~/.local/share/agentdeck)
#   DECK_REPO=...       git url to clone (default the GitHub repo)
#   DECK_NO_SETUP=1     skip the setup wizard at the end (run `deck setup` later)
set -euo pipefail

# all of it in a function: with curl | bash the script comes on stdin, and nothing below may read
# the rest of it away (apt and its package scripts do) before bash has parsed it all
main() {

REPO=${DECK_REPO:-https://github.com/zdanee/agentdeck.git}
DIR=${DECK_DIR:-$HOME/.local/share/agentdeck}
BIN=$HOME/.local/bin

b=$(tput bold 2>/dev/null || true); n=$(tput sgr0 2>/dev/null || true)
say() { printf '%s==>%s %s\n' "$b" "$n" "$*"; }
warn() { printf '%s!!%s %s\n' "$b" "$n" "$*" >&2; }
die() { warn "$*"; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run this as your normal user, not root (the deck runs in your user session)"
[ "$(uname -s)" = Linux ] || die "Linux only for now"

# ---------------------------------------------------------------- packages
need=() ; opt=()
have() { command -v "$1" >/dev/null 2>&1; }
. /etc/os-release 2>/dev/null || true
family=""
case " ${ID:-} ${ID_LIKE:-} " in
    *" debian "*|*" ubuntu "*) family=apt ;;
    *" fedora "*|*" rhel "*|*" centos "*) family=dnf ;;
    *" arch "*) family=pacman ;;
    *" suse "*|*" opensuse "*) family=zypper ;;
esac
[ -n "$family" ] || { have apt-get && family=apt; } || { have dnf && family=dnf; } || { have pacman && family=pacman; } || { have zypper && family=zypper; } || true

have tmux || need+=(tmux)
have git || need+=(git)
have curl || need+=(curl)
have python3 || need+=("$([ "$family" = pacman ] && echo python || echo python3)")
if [ "$family" = apt ] && ! python3 -c 'import ensurepip, venv' 2>/dev/null; then need+=(python3-venv); fi
have chafa || opt+=(chafa)          # pictures as text in the context pane
have ttyd || opt+=(ttyd)            # terminals in the web page

SUDO=""; [ "$(id -u)" -eq 0 ] || SUDO=sudo
pkg_install() {     # pkg_install required|optional PKG...
    local kind=$1; shift
    [ $# -gt 0 ] || return 0
    if [ -n "$SUDO" ] && ! have sudo; then
        [ "$kind" = required ] && die "missing: $* - install them (no sudo here), then run this again"
        return 0
    fi
    case $family in
        apt) $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y "$@" </dev/null ;;
        dnf) $SUDO dnf install -y "$@" </dev/null ;;
        pacman) $SUDO pacman -S --needed --noconfirm "$@" </dev/null ;;
        zypper) $SUDO zypper --non-interactive install "$@" </dev/null ;;
        *) [ "$kind" = required ] && die "unknown distribution: install $* yourself, then run this again"; return 0 ;;
    esac
}
if [ ${#need[@]} -gt 0 ] || [ ${#opt[@]} -gt 0 ]; then
    say "installing packages: ${need[*]:-} ${opt[*]:+(optional: ${opt[*]})}"
    [ "$family" = apt ] && $SUDO apt-get update -qq </dev/null || true
    pkg_install required "${need[@]}" || die "could not install: ${need[*]}"
    for p in "${opt[@]}"; do pkg_install optional "$p" >/dev/null 2>&1 || warn "optional package $p not available (fine)"; done
fi

if ! have ttyd; then        # not packaged everywhere (e.g. Debian 13): the upstream static build
    arch=$(uname -m)
    case $arch in x86_64|aarch64|armhf|i686) ;; arm*) arch=arm ;; *) arch="" ;; esac
    if [ -n "$arch" ] && mkdir -p "$BIN" && curl -fsSL -o "$BIN/ttyd.new" \
            "https://github.com/tsl0922/ttyd/releases/latest/download/ttyd.$arch"; then
        chmod +x "$BIN/ttyd.new" && mv "$BIN/ttyd.new" "$BIN/ttyd" && say "ttyd (static build) in $BIN"
    else
        rm -f "$BIN/ttyd.new"; warn "no ttyd: the web page will have no terminals (the terminal deck is fine)"
    fi
fi

tv=$(tmux -V | grep -oE '[0-9]+\.[0-9]+' | head -1)
if [ "$(printf '%s\n3.2\n' "$tv" | sort -V | head -1)" != 3.2 ]; then
    warn "tmux $tv is old: the deck needs tmux 3.2 or newer (the bar and the mouse will misbehave)"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 or newer needed ($(python3 -V))"

# ---------------------------------------------------------------- the code
here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
if [ -n "$here" ] && [ -x "$here/bin/deck" ] && [ -f "$here/deck/core.py" ]; then
    DIR=$here
    say "installing this checkout: $DIR"
elif [ -d "$DIR/.git" ]; then
    say "updating $DIR"
    git -C "$DIR" pull --ff-only -q || warn "could not update (local changes?) - keeping what is there"
else
    say "downloading Agent Deck to $DIR"
    mkdir -p "$(dirname "$DIR")"
    git clone -q --depth 1 "$REPO" "$DIR"
fi

say "Python packages (in $DIR/.venv)"
[ -x "$DIR/.venv/bin/python3" ] || python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/python3" -m pip install -q --upgrade pip >/dev/null 2>&1 || true
"$DIR/.venv/bin/python3" -m pip install -q -r "$DIR/requirements.txt"

# ---------------------------------------------------------------- hook it up
mkdir -p "$BIN" "$HOME/.claude/skills" "$HOME/.local/share/applications"
ln -sfn "$DIR/bin/deck" "$BIN/deck"
ln -sfn "$DIR/skill/deck" "$HOME/.claude/skills/deck"      # agents learn `deck show` etc.
cat > "$HOME/.local/share/applications/agentdeck.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Agent Deck
Comment=Many Claude Code / OpenCode agents in one place
Exec=$BIN/deck open
Icon=utilities-terminal
Terminal=false
Categories=Development;
EOF
if have systemctl && systemctl --user show-environment >/dev/null 2>&1; then
    "$DIR/bin/deck" install-units >/dev/null && say "systemd user units installed (the deck starts with your login)"
else
    warn "no systemd user session: the deck starts its tmux server itself when you run deck"
fi

case ":$PATH:" in *":$BIN:"*) ;; *)
    warn "$BIN is not in your PATH - add it (e.g. to ~/.bashrc):  export PATH=\"\$HOME/.local/bin:\$PATH\""
    export PATH="$BIN:$PATH" ;;
esac

say "installed: $(git -C "$DIR" log -1 --format='%h %cs' 2>/dev/null || echo "$DIR")"

# ---------------------------------------------------------------- the wizard
if [ "${DECK_NO_SETUP:-}" != 1 ] && [ -r /dev/tty ] && [ -w /dev/tty ] && { exec 3</dev/tty; } 2>/dev/null; then
    exec 3<&-
    say "starting the setup wizard (Claude login, import, agents, settings)"
    sleep 1
    "$BIN/deck" setup </dev/tty >/dev/tty 2>&1 || warn "setup ended early - run: deck setup"
else
    say "next: deck setup   (Claude login, import, agents, settings), then: deck"
fi
}

main "$@"
