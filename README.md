# appmgr

A unified package and application manager for Linux. View, search, install, update, and uninstall software across system packages, Flatpak, Snap, portable AppImages, and language package managers from one interface.

Available as a native GTK4 / Libadwaita desktop app (`appmgr --gui`), an interactive terminal UI (`appmgr`), and a scriptable CLI.

## Screenshots

| Installed Apps | Install New Packages |
| :---: | :---: |
| ![appmgr installed apps view across flatpak and dnf](1.png) | ![appmgr install search view](2.png) |

## Supported Sources

`appmgr` automatically detects which package managers are present on your machine:

* **System packages:** `dnf` (Fedora/RHEL), `apt` (Ubuntu/Debian), `pacman` (Arch/Manjaro)
* **Universal packages:** `flatpak`, `snap`
* **Portable apps:** Directories in `~/Apps`, `~/Applications`, and `.AppImage` files in `~/.local/bin`
* **Language / CLI tools:** `pip`, `pipx`, `npm`, `pnpm`, `cargo`

## Why Use It

On Linux, applications are often split across multiple package managers. Standard desktop software centers only manage system repositories and Flatpaks, leaving out AppImages, portable app folders, `pip` tools, and global `npm`/`pnpm` packages. Removing portable apps manually can also leave broken `.desktop` icons in the application menu.

`appmgr` indexes all of these sources in one place and cleans up orphaned `.desktop` launchers and dangling symlinks when apps are removed.

## Installation

### Requirements
* Python 3.10+ (uses the standard library `curses` module for the terminal UI)
* For the desktop GUI (`--gui`): `python3-gobject`, GTK4, and Libadwaita (pre-installed on Fedora Workstation and GNOME-based Ubuntu)

### Install
```bash
git clone https://github.com/aswinkj2006/appmgr.git
cd appmgr
chmod +x install.sh
./install.sh
```

This installs `appmgr` to `~/.local/bin/appmgr` and adds a desktop launcher (`App Manager (appmgr)`).

## Usage

### Desktop GUI
Launch **App Manager (appmgr)** from your application menu, or run:
```bash
appmgr --gui
```

* Filter by source from the left sidebar (`All Sources`, `flatpak`, `dnf`, `apt`, `pacman`, `local`, `pip`, `npm`, `pnpm`, etc.).
* Switch between **Installed** and **Install New** in the top bar.
* Use **All Pkgs** to include low-level system libraries and Flatpak runtimes (hidden by default for safety).
* Use **Update All Sources** or **Clean Orphaned Icons** from the sidebar.
* Privileged system actions (`dnf`, `apt`, `pacman`, `snap`) prompt via `pkexec`.

### Terminal UI (TUI)
Run `appmgr` with no arguments:
```bash
appmgr
```

Keybindings:
* `Up` / `Down` or `j` / `k`: Move selection
* `Tab` / `Shift+Tab`: Switch source tab
* `/`: Live filter installed apps
* `i`: Search repositories and install a package
* `Enter` or `d`: Uninstall selected item (with confirmation)
* `u`: Update all active sources
* `c`: Clean orphaned `.desktop` launchers and refresh desktop database
* `a`: Toggle user-installed apps vs all packages/runtimes
* `q`: Quit

### Command Line (CLI)
```bash
appmgr list                      # List user-installed apps across all sources
appmgr list -s flatpak           # List only Flatpak apps
appmgr list -a                   # Include all system packages and runtimes
appmgr search vlc                # Search repositories for 'vlc'
appmgr install vlc               # Search and install 'vlc'
appmgr uninstall vlc             # Uninstall 'vlc' and clean leftover launchers
appmgr update                    # Update all active package sources
appmgr cleanup                   # Remove broken .desktop files and refresh app grid
```

## Safety

* By default, system package managers only show user-installed packages (`dnf repoquery --userinstalled`, `apt-mark showmanual`, `pacman -Qe`) to reduce clutter.
* Core system packages (`kernel`, `systemd`, `gnome-shell`, `gdm`, `dnf`, `glibc`, `sudo`, etc.) trigger an explicit warning before uninstalling.

## FAQ

**How do I list every app installed on Linux across Flatpak, DNF/APT, and AppImages?**
Run `appmgr list` or open `appmgr --gui`. It queries each detected package manager and local app directory and displays them in one list.

**How do I remove leftover icons after deleting an AppImage or portable app?**
Run `appmgr cleanup` (or click **Clean Orphaned Icons** in the GUI). It scans `~/.local/share/applications/` for `.desktop` entries pointing to missing binaries or directories, removes them, and runs `update-desktop-database`.

## License

MIT License. See [LICENSE](LICENSE).
