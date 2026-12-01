#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="${HOME}/.local/share/appmgr"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing appmgr..."
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$APP_DIR"

cp "$SCRIPT_DIR/appmgr.py" "$INSTALL_DIR/appmgr.py"
cp "$SCRIPT_DIR/sources.py" "$INSTALL_DIR/sources.py"
cp "$SCRIPT_DIR/gui.py" "$INSTALL_DIR/gui.py"
chmod +x "$INSTALL_DIR/appmgr.py"

ln -sf "$INSTALL_DIR/appmgr.py" "$BIN_DIR/appmgr"

cat > "$APP_DIR/appmgr.desktop" << EOF
[Desktop Entry]
Type=Application
Name=App Manager (appmgr)
Comment=Install and uninstall apps across dnf, apt, pacman, flatpak, snap, pip, npm, pnpm, and local apps
Exec=${BIN_DIR}/appmgr --gui
Icon=system-software-install
Terminal=false
Categories=System;PackageManager;Utility;
Keywords=install;uninstall;dnf;apt;pacman;flatpak;snap;appimage;packages;apps;
EOF

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" || true

echo "Installed!"
echo "  - GUI: Launch 'App Manager (appmgr)' from your app grid or run: appmgr --gui"
echo "  - TUI: Run 'appmgr' in your terminal"
echo "  - CLI: Run 'appmgr --help'"
