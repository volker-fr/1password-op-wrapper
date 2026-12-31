#!/usr/bin/env bash
# Install the drop-in op for the current user: ./install.sh [folder, default ~/bin]
# It checks the requirements first and changes nothing if one is missing.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BIN=${1:-$HOME/bin}
TARGET=$BIN/op

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

[[ $(uname) == Linux ]] || fail "only Linux is supported"
[[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 is missing"
/usr/bin/python3 -I -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null ||
    fail "the GTK 3 Python bindings are missing. Ubuntu/Debian: sudo apt install python3-gi gir1.2-gtk-3.0. Fedora: sudo dnf install python3-gobject gtk3"
command -v jq >/dev/null || fail "jq is missing (used for the Claude session title). Install the jq package"
/usr/bin/python3 -I - "$HERE" <<'EOF' || fail "the 1Password CLI (op) is not on PATH. Install it first: https://developer.1password.com/docs/cli/get-started/"
import os, sys
sys.path.insert(0, sys.argv[1])
sys.dont_write_bytecode = True
from lib.dropin import find_real_op
sys.exit(find_real_op(os.environ) is None)
EOF

mkdir -p "$BIN" "$HOME/.config/op-wrapper" "$HOME/.local/state"
if [[ $(readlink -f "$TARGET") == "$HERE/drop-in/op" ]]; then
    echo "Already installed: $TARGET"
else
    if [[ -e $TARGET || -L $TARGET ]]; then
        backup=$TARGET.bak-$(date +%Y%m%d-%H%M%S)
        mv "$TARGET" "$backup"
        echo "Kept your previous $TARGET as $backup"
    fi
    ln -s "$HERE/drop-in/op" "$TARGET"
    echo "Installed: $TARGET -> $HERE/drop-in/op"
fi

found=$(command -v op || true)
if [[ $(readlink -f "$found") != "$HERE/drop-in/op" ]]; then
    echo
    echo "One step left: 'op' still runs $found. Add this line at the end of ~/.bashrc or ~/.zshrc, then open a new terminal:"
    echo "  export PATH=\"$BIN:\$PATH\""
fi
echo
echo "Showing a sample card for 8 seconds..."
/usr/bin/python3 -I "$HERE/lib/overlay.py" --preview
