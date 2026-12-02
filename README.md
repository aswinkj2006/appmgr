<p align="center">
  <img src="assets/readme/hero.svg" alt="appmgr — Unified Linux App &amp; Package Manager" width="100%" />
</p>

<p align="center">
  <strong>Unified Linux package and application manager across system packages, Flatpak, Snap, AppImages, and language toolchains.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/GTK4-Libadwaita-4A86CF?logo=gnome&logoColor=white" alt="GTK4 / Libadwaita" />
  <img src="https://img.shields.io/github/last-commit/aswinkj2006/appmgr" alt="Last Commit" />
</p>

---

## Overview

On Linux, software is split across system repositories, Flatpak, Snap, portable AppImages, and language package managers (`pip`, `npm`, `cargo`). **appmgr** indexes all detected sources into one interface—available as a native **GTK4 / Libadwaita GUI** (`appmgr --gui`), an interactive **curses TUI** (`appmgr`), and a **scriptable CLI**—while cleaning up orphaned `.desktop` launchers and dangling symlinks on removal.

## Screenshots

| Installed Apps (`appmgr --gui`) | Install New Packages |
| :---: | :---: |
| ![appmgr installed apps view across flatpak and dnf](1.png) | ![appmgr install search view](2.png) |

## Features

- **Auto-Detected Package Sources**: Supports `dnf`, `apt`, `pacman`, `flatpak`, `snap`, portable directories (`~/Apps`, `~/Applications`, `~/.local/bin/*.AppImage`), `pip`, `pipx`, `npm`, `pnpm`, and `cargo`.
- **Three Interfaces**: Native GTK4 / Libadwaita desktop app (`--gui`), keyboard-driven `curses` TUI, and subcommand CLI (`list`, `search`, `install`, `uninstall`, `update`, `cleanup`).
- **System Package Safety**: Shows user-installed packages by default (`dnf repoquery --userinstalled`, `apt-mark showmanual`, `pacman -Qe`) and requires explicit confirmation before removing core OS packages (`kernel`, `systemd`, `gnome-shell`, `dnf`, `glibc`, `sudo`, etc.).
- **Orphaned Launcher Cleanup**: `appmgr cleanup` removes broken `.desktop` entries in `~/.local/share/applications/` and refreshes the desktop database.
- **Privilege Elevation**: Uses `pkexec` in GUI mode and interactive terminal control in TUI/CLI mode for system package operations.

## Tech Stack

| Layer | Technology |
|---|---|
| Core & CLI/TUI | Python 3.10+, `argparse`, `curses` (stdlib) |
| Desktop GUI | PyGObject (`gi`), GTK4, Libadwaita (`gui.py`) |
| Source Adapters | Modular `SourceAdapter` classes (`sources.py`) |
| Installer | Bash installer (`install.sh`) + `.desktop` entry |

## Getting Started

### Prerequisites

- Python 3.10+
- For the desktop GUI (`--gui`): `python3-gobject`, GTK4, and Libadwaita (pre-installed on Fedora Workstation and GNOME-based Ubuntu)

### Installation

```bash
git clone https://github.com/aswinkj2006/appmgr.git
cd appmgr
chmod +x install.sh
./install.sh
```

This installs `appmgr` to `~/.local/bin/appmgr` and registers the **App Manager (appmgr)** desktop launcher.

## Usage

### Desktop GUI & Terminal UI

```bash
appmgr --gui   # Launch GTK4 / Libadwaita desktop app
appmgr         # Launch interactive curses TUI
```

<details>
<summary>TUI Keybindings</summary>

| Key | Action |
|---|---|
| `Up` / `Down` or `j` / `k` | Move selection |
| `Tab` / `Shift+Tab` | Switch source tab |
| `/` | Live filter installed apps |
| `i` | Search repositories and install a package |
| `Enter` or `d` | Uninstall selected item (with confirmation) |
| `u` | Update all active sources |
| `c` | Clean orphaned `.desktop` launchers |
| `a` | Toggle user-installed vs all packages/runtimes |
| `q` | Quit |

</details>

### Command Line (CLI)

```bash
appmgr list                      # List user-installed apps across all sources
appmgr list -s flatpak           # Filter by source
appmgr list -a                   # Include system libraries and runtimes
appmgr search vlc                # Search repositories
appmgr install vlc               # Search and install
appmgr uninstall vlc             # Uninstall and clean leftover launchers
appmgr update                    # Update all active package sources
appmgr cleanup                   # Remove broken .desktop files and refresh app grid
```

## Project Structure

```text
├── assets/readme/       # README hero SVG
├── appmgr.py            # CLI & curses TUI entrypoint
├── gui.py               # GTK4 / Libadwaita desktop interface
├── sources.py           # SourceAdapter implementations & desktop cleanup
├── install.sh           # User-local installer (~/.local/bin + .desktop)
├── 1.png, 2.png         # GTK4 GUI screenshots
└── llms.txt             # Machine-readable project summary
```

## Contributing

Issues and pull requests are welcome. Please test CLI, TUI, and GUI flows before submitting changes.

## License

This project is licensed under the [MIT License](LICENSE).

## Author

**Aswin K J** — [@aswinkj2006](https://github.com/aswinkj2006)
