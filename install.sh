#!/bin/sh
# Install MIROS on macOS or Linux. Paste this line into a terminal:
#
#   curl -LsSf https://raw.githubusercontent.com/BryannGan/MIROS/main/install.sh | sh
#
# Nothing needs to be on the machine first and nothing needs administrator rights. It
# installs uv (which brings its own Python), then MIROS with the window and segmentation
# in an environment of its own, then the 1D solver and the SeqSeg weights. About 3 GB.
# Run the same line again to update.
set -eu

# MIROS_SOURCE is for testing a branch or commit; users never set it
SOURCE="${MIROS_SOURCE:-https://github.com/BryannGan/MIROS/archive/refs/heads/main.zip}"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$1"; }

if ! command -v uv >/dev/null 2>&1; then
    say "Installing uv, which installs MIROS and its Python"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"
fi

say "Installing MIROS (a few minutes the first time: torch alone is large)"
uv tool install --python 3.12 --with pip --reinstall-package miros "miros[all] @ $SOURCE"
uv tool update-shell >/dev/null 2>&1 || true      # so a new terminal finds `miros`
MIROS="$(uv tool dir --bin)/miros"

say "Fetching the 1D solver and the segmentation weights"
if ! "$MIROS" install all; then
    say "MIROS is installed, but the pieces marked FAILED above are not. Run this installer again;"
    echo "    if it fails the same way, see https://github.com/BryannGan/MIROS/blob/main/docs/troubleshooting.md"
    exit 1
fi

# the window's Qt needs one system library that desktop Linux does not always have
if [ "$(uname -s)" = Linux ] && command -v ldconfig >/dev/null 2>&1 && ! ldconfig -p | grep -q libxcb-cursor.so.0; then
    say "One more step for the window on Linux:  sudo apt install libxcb-cursor0   (Fedora: sudo dnf install xcb-util-cursor)"
fi

say "Done. Open a new terminal and start MIROS with:  miros gui"
