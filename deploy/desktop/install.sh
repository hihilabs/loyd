#!/usr/bin/env bash
# Puts Hi Hi in your app grid (no sudo). Then click Hi Hi to set up Loyd.
#   curl -fsSL https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/desktop/install.sh | bash
#   Runs the newest Loyd release. HIHI_BRANCH=main (or another branch) to follow a branch instead.
set -euo pipefail
BRANCH="${HIHI_BRANCH:-release}"
RAW="https://raw.githubusercontent.com/hihilabs/loyd/$([ "$BRANCH" = release ] && echo main || echo "$BRANCH")/deploy/desktop"
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"; ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN" "$APPS" "$ICONS"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
get() {   # from this checkout when run from one, else from GitHub
  if [ -n "$SRC" ] && [ -f "$SRC/$1" ]; then cp "$SRC/$1" "$2"; else curl -fsSL "$RAW/$1" -o "$2"; fi
}
get hihi "$BIN/hihi"
sed -i "s|^HIHI_BRANCH=\"\${HIHI_BRANCH:-release}\"|HIHI_BRANCH=\"\${HIHI_BRANCH:-$BRANCH}\"|" "$BIN/hihi"
chmod 755 "$BIN/hihi"
get hihi-window "$BIN/hihi-window"; chmod 755 "$BIN/hihi-window"
get hihi-app "$BIN/hihi-app"; chmod 755 "$BIN/hihi-app"
get hihi-alerts "$BIN/hihi-alerts"; chmod 755 "$BIN/hihi-alerts"
# Reminders that are already on start using the new copy.
command -v systemctl >/dev/null && systemctl --user try-restart hihi-alerts.service >/dev/null 2>&1 || true
get hihi.svg "$ICONS/hihi.svg"
get hihi-window.svg "$ICONS/hihi-window.svg"
get hihi-tidy "$BIN/hihi-tidy" && chmod 755 "$BIN/hihi-tidy"
get hihi.desktop "$APPS/hihi.desktop"
sed -i "s|^Exec=hihi$|Exec=$BIN/hihi|" "$APPS/hihi.desktop"
get hihi-window.desktop "$APPS/hihi-window.desktop"
sed -i "s|^Exec=hihi-window$|Exec=$BIN/hihi-window|" "$APPS/hihi-window.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
printf '\033[32m✓ Hi Hi is in your apps.\033[0m Open the app grid and click Hi Hi (or run: hihi).\nOnce Loyd is set up, Hi Hi Window opens your projects in a window (or run: hihi-window).\n'
