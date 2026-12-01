"""Unified package and application source adapters for Fedora Linux."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


PROTECTED_DNF_PREFIXES = (
    "kernel",
    "systemd",
    "glibc",
    "bash",
    "sudo",
    "dnf",
    "rpm",
    "python3",
    "gnome-shell",
    "gdm",
    "mutter",
    "NetworkManager",
    "grub2",
    "dracut",
    "selinux",
)


@dataclass
class AppEntry:
    """Represents an installed or installable application/package."""

    id: str
    name: str
    version: str
    source: str
    description: str = ""
    requires_sudo: bool = False

    def is_protected(self) -> bool:
        """Return True if removing this package could break core OS functionality."""
        if self.source != "dnf":
            return False
        return any(self.id.startswith(prefix) for prefix in PROTECTED_DNF_PREFIXES)


def _run_capture(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode, res.stdout, res.stderr
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


class SourceAdapter:
    """Base interface for a package or application source."""

    name: str = "unknown"
    requires_sudo: bool = False

    def is_available(self) -> bool:
        return shutil.which(self.name) is not None

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        return []

    def search(self, query: str) -> list[AppEntry]:
        return []

    def install_cmd(self, pkg_id: str) -> list[str]:
        raise NotImplementedError

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        raise NotImplementedError

    def update_cmd(self) -> Optional[list[str]]:
        return None


class DnfAdapter(SourceAdapter):
    name = "dnf"
    requires_sudo = True

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        flag = "--installed" if include_all else "--userinstalled"
        rc, out, _ = _run_capture(
            [
                "dnf",
                "repoquery",
                flag,
                "--queryformat",
                "%{name}\t%{version}-%{release}\t%{summary}\n",
            ],
            timeout=30,
        )
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        seen: set[str] = set()
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) < 2:
                continue
            pkg_name = parts[0].strip()
            if not pkg_name or pkg_name in seen:
                continue
            seen.add(pkg_name)
            entries.append(
                AppEntry(
                    id=pkg_name,
                    name=pkg_name,
                    version=parts[1].strip(),
                    source=self.name,
                    description=parts[2].strip() if len(parts) > 2 else "",
                    requires_sudo=True,
                )
            )
        return sorted(entries, key=lambda e: e.name.lower())

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["dnf", "search", "-q", query], timeout=25)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith("=") or line.startswith("Matched"):
                continue
            if ":" in line:
                left, desc = line.split(":", 1)
                pkg_name = left.strip().rsplit(".", 1)[0]
                entries.append(
                    AppEntry(
                        id=pkg_name,
                        name=pkg_name,
                        version="repo",
                        source=self.name,
                        description=desc.strip(),
                        requires_sudo=True,
                    )
                )
        return entries[:40]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "dnf", "install", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "dnf", "remove", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["sudo", "dnf", "upgrade", "--refresh"]


class FlatpakAdapter(SourceAdapter):
    name = "flatpak"
    requires_sudo = False

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        cmd = ["flatpak", "list", "--columns=application,name,version,origin"]
        if not include_all:
            cmd.insert(2, "--app")
        rc, out, _ = _run_capture(cmd)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            parts = line.split("\t")
            if not parts or not parts[0].strip():
                continue
            app_id = parts[0].strip()
            app_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else app_id
            version = parts[2].strip() if len(parts) > 2 and parts[2].strip() else "-"
            origin = parts[3].strip() if len(parts) > 3 else ""
            entries.append(
                AppEntry(
                    id=app_id,
                    name=app_name,
                    version=version,
                    source=self.name,
                    description=f"{app_id} ({origin})" if origin else app_id,
                )
            )
        return sorted(entries, key=lambda e: e.name.lower())

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(
            ["flatpak", "search", "--columns=application,name,version,description", query],
            timeout=25,
        )
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            parts = line.split("\t")
            if not parts or not parts[0].strip() or parts[0].strip() == "Application ID":
                continue
            app_id = parts[0].strip()
            app_name = parts[1].strip() if len(parts) > 1 else app_id
            version = parts[2].strip() if len(parts) > 2 else "flathub"
            desc = parts[3].strip() if len(parts) > 3 else app_id
            entries.append(
                AppEntry(
                    id=app_id,
                    name=app_name,
                    version=version or "flathub",
                    source=self.name,
                    description=desc,
                )
            )
        return entries[:40]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["flatpak", "install", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["flatpak", "uninstall", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["flatpak", "update"]


class SnapAdapter(SourceAdapter):
    name = "snap"
    requires_sudo = True

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        rc, out, _ = _run_capture(["snap", "list"])
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines()[1:]:
            cols = line.split()
            if len(cols) < 2:
                continue
            entries.append(
                AppEntry(
                    id=cols[0],
                    name=cols[0],
                    version=cols[1],
                    source=self.name,
                    description=cols[4] if len(cols) > 4 else "",
                    requires_sudo=True,
                )
            )
        return entries

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["snap", "find", query], timeout=20)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines()[1:30]:
            cols = line.split(None, 4)
            if len(cols) >= 2:
                entries.append(
                    AppEntry(
                        id=cols[0],
                        name=cols[0],
                        version=cols[1],
                        source=self.name,
                        description=cols[4] if len(cols) > 4 else "",
                        requires_sudo=True,
                    )
                )
        return entries

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "snap", "install", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "snap", "remove", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["sudo", "snap", "refresh"]


class PipAdapter(SourceAdapter):
    name = "pip"

    def _bin(self) -> str:
        return shutil.which("pip3") or shutil.which("pip") or "pip"

    def is_available(self) -> bool:
        return shutil.which("pip3") is not None or shutil.which("pip") is not None

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        cmd = [self._bin(), "list", "--format=json"]
        if not include_all:
            cmd.append("--user")
        rc, out, _ = _run_capture(cmd)
        if rc != 0:
            return []
        try:
            items = json.loads(out)
        except json.JSONDecodeError:
            return []
        return sorted(
            [
                AppEntry(
                    id=item["name"],
                    name=item["name"],
                    version=item.get("version", "-"),
                    source=self.name,
                    description="Python package",
                )
                for item in items
            ],
            key=lambda e: e.name.lower(),
        )

    def search(self, query: str) -> list[AppEntry]:
        return [
            AppEntry(
                id=query,
                name=query,
                version="PyPI",
                source=self.name,
                description=f"Install '{query}' via pip --user",
            )
        ]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return [self._bin(), "install", "--user", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return [self._bin(), "uninstall", pkg_id]


class PipxAdapter(SourceAdapter):
    name = "pipx"

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        rc, out, _ = _run_capture(["pipx", "list", "--json"])
        if rc != 0:
            return []
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return []
        venvs = data.get("venvs", {})
        return sorted(
            [
                AppEntry(
                    id=name,
                    name=name,
                    version=info.get("metadata", {})
                    .get("main_package", {})
                    .get("package_version", "-"),
                    source=self.name,
                    description="pipx CLI app",
                )
                for name, info in venvs.items()
            ],
            key=lambda e: e.name.lower(),
        )

    def search(self, query: str) -> list[AppEntry]:
        return [
            AppEntry(
                id=query,
                name=query,
                version="PyPI",
                source=self.name,
                description=f"Install isolated Python CLI '{query}' via pipx",
            )
        ]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["pipx", "install", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["pipx", "uninstall", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["pipx", "upgrade-all"]


class NpmAdapter(SourceAdapter):
    name = "npm"

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        rc, out, _ = _run_capture(["npm", "list", "-g", "--depth=0", "--json"])
        if rc != 0 and not out.strip():
            return []
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return []
        deps = data.get("dependencies", {})
        return sorted(
            [
                AppEntry(
                    id=pkg,
                    name=pkg,
                    version=info.get("version", "-"),
                    source=self.name,
                    description="Global npm package",
                )
                for pkg, info in deps.items()
            ],
            key=lambda e: e.name.lower(),
        )

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["npm", "search", "--json", query], timeout=20)
        if rc != 0:
            return []
        try:
            items = json.loads(out)
        except json.JSONDecodeError:
            return []
        return [
            AppEntry(
                id=item["name"],
                name=item["name"],
                version=item.get("version", "npm"),
                source=self.name,
                description=item.get("description", ""),
            )
            for item in items[:20]
        ]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["npm", "install", "-g", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["npm", "uninstall", "-g", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["npm", "update", "-g"]


class PnpmAdapter(SourceAdapter):
    name = "pnpm"

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        rc, out, _ = _run_capture(["pnpm", "list", "-g", "--depth=0", "--json"])
        if rc != 0 and not out.strip():
            return []
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return []
        entries: list[AppEntry] = []
        blocks = data if isinstance(data, list) else [data]
        for block in blocks:
            for pkg, info in block.get("dependencies", {}).items():
                entries.append(
                    AppEntry(
                        id=pkg,
                        name=pkg,
                        version=info.get("version", "-"),
                        source=self.name,
                        description="Global pnpm package",
                    )
                )
        return sorted(entries, key=lambda e: e.name.lower())

    def search(self, query: str) -> list[AppEntry]:
        return [
            AppEntry(
                id=query,
                name=query,
                version="npm",
                source=self.name,
                description=f"Install '{query}' globally via pnpm",
            )
        ]

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["pnpm", "add", "-g", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["pnpm", "remove", "-g", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["pnpm", "update", "-g"]


class CargoAdapter(SourceAdapter):
    name = "cargo"

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        rc, out, _ = _run_capture(["cargo", "install", "--list"])
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            if not line.startswith(" ") and ":" in line:
                name_ver = line.split(":", 1)[0].strip()
                parts = name_ver.split()
                if len(parts) >= 2:
                    entries.append(
                        AppEntry(
                            id=parts[0],
                            name=parts[0],
                            version=parts[1].lstrip("v"),
                            source=self.name,
                            description="Rust cargo binary",
                        )
                    )
        return entries

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["cargo", "search", "--limit", "15", query], timeout=20)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            if "=" in line:
                left, desc = line.split("#", 1) if "#" in line else (line, "")
                pkg_id = left.split("=", 1)[0].strip()
                ver = left.split("=", 1)[1].strip().strip('"')
                entries.append(
                    AppEntry(
                        id=pkg_id,
                        name=pkg_id,
                        version=ver,
                        source=self.name,
                        description=desc.strip(),
                    )
                )
        return entries

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["cargo", "install", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["cargo", "uninstall", pkg_id]


class LocalAppsAdapter(SourceAdapter):
    """Manages portable apps in ~/Apps, ~/Applications, and AppImages."""

    name = "local"

    def is_available(self) -> bool:
        return True

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        entries: list[AppEntry] = []
        home = Path.home()

        for folder in (home / "Apps", home / "Applications"):
            if not folder.is_dir():
                continue
            for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                if item.name.startswith("."):
                    continue
                if item.is_dir() or item.name.lower().endswith(".appimage"):
                    entries.append(
                        AppEntry(
                            id=str(item),
                            name=item.name,
                            version="portable",
                            source=self.name,
                            description=str(item),
                        )
                    )

        local_bin = home / ".local" / "bin"
        if local_bin.is_dir():
            for item in sorted(local_bin.iterdir(), key=lambda p: p.name.lower()):
                if item.name.lower().endswith(".appimage"):
                    entries.append(
                        AppEntry(
                            id=str(item),
                            name=item.name,
                            version="AppImage",
                            source=self.name,
                            description=str(item),
                        )
                    )

        return entries

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        if shutil.which("gio"):
            return ["gio", "trash", pkg_id]
        return ["rm", "-rf", pkg_id]


class AptAdapter(SourceAdapter):
    """Debian / Ubuntu APT adapter."""

    name = "apt"
    requires_sudo = True

    def is_available(self) -> bool:
        return shutil.which("apt-get") is not None and shutil.which("dpkg-query") is not None

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        if include_all:
            rc, out, _ = _run_capture(
                ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${binary:Summary}\n"]
            )
            if rc != 0:
                return []
            entries: list[AppEntry] = []
            for line in out.splitlines():
                parts = line.split("\t", 2)
                if len(parts) >= 2 and parts[0].strip():
                    entries.append(
                        AppEntry(
                            id=parts[0].strip(),
                            name=parts[0].strip(),
                            version=parts[1].strip(),
                            source=self.name,
                            description=parts[2].strip() if len(parts) > 2 else "",
                            requires_sudo=True,
                        )
                    )
            return sorted(entries, key=lambda e: e.name.lower())

        rc, out, _ = _run_capture(["apt-mark", "showmanual"])
        if rc != 0:
            return []
        manual = [pkg.strip() for pkg in out.splitlines() if pkg.strip()]
        if not manual:
            return []
        rc2, out2, _ = _run_capture(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${binary:Summary}\n", *manual]
        )
        if rc2 != 0:
            return [
                AppEntry(id=p, name=p, version="-", source=self.name, requires_sudo=True)
                for p in sorted(manual, key=str.lower)
            ]
        entries = []
        for line in out2.splitlines():
            parts = line.split("\t", 2)
            if len(parts) >= 2 and parts[0].strip():
                entries.append(
                    AppEntry(
                        id=parts[0].strip(),
                        name=parts[0].strip(),
                        version=parts[1].strip(),
                        source=self.name,
                        description=parts[2].strip() if len(parts) > 2 else "",
                        requires_sudo=True,
                    )
                )
        return sorted(entries, key=lambda e: e.name.lower())

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["apt-cache", "search", query], timeout=20)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines()[:40]:
            if " - " in line:
                pkg, desc = line.split(" - ", 1)
                entries.append(
                    AppEntry(
                        id=pkg.strip(),
                        name=pkg.strip(),
                        version="apt",
                        source=self.name,
                        description=desc.strip(),
                        requires_sudo=True,
                    )
                )
        return entries

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "apt-get", "install", "-y", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "apt-get", "remove", "-y", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["sudo", "sh", "-c", "apt-get update && apt-get upgrade -y"]


class PacmanAdapter(SourceAdapter):
    """Arch Linux / Manjaro / EndeavourOS pacman adapter."""

    name = "pacman"
    requires_sudo = True

    def list_installed(self, include_all: bool = False) -> list[AppEntry]:
        cmd = ["pacman", "-Q"] if include_all else ["pacman", "-Qe"]
        rc, out, _ = _run_capture(cmd)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                entries.append(
                    AppEntry(
                        id=parts[0],
                        name=parts[0],
                        version=parts[1],
                        source=self.name,
                        description="Arch package",
                        requires_sudo=True,
                    )
                )
        return sorted(entries, key=lambda e: e.name.lower())

    def search(self, query: str) -> list[AppEntry]:
        rc, out, _ = _run_capture(["pacman", "-Ss", query], timeout=20)
        if rc != 0:
            return []
        entries: list[AppEntry] = []
        lines = out.splitlines()
        i = 0
        while i < len(lines) and len(entries) < 40:
            header = lines[i].strip()
            desc = lines[i + 1].strip() if i + 1 < len(lines) and lines[i + 1].startswith(" ") else ""
            if "/" in header:
                repo_pkg = header.split()[0]
                pkg_id = repo_pkg.split("/", 1)[1]
                ver = header.split()[1] if len(header.split()) > 1 else "repo"
                entries.append(
                    AppEntry(
                        id=pkg_id,
                        name=pkg_id,
                        version=ver,
                        source=self.name,
                        description=desc,
                        requires_sudo=True,
                    )
                )
            i += 2 if desc else 1
        return entries

    def install_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "pacman", "-S", "--noconfirm", pkg_id]

    def uninstall_cmd(self, pkg_id: str) -> list[str]:
        return ["sudo", "pacman", "-Rns", "--noconfirm", pkg_id]

    def update_cmd(self) -> Optional[list[str]]:
        return ["sudo", "pacman", "-Syu", "--noconfirm"]


ALL_ADAPTERS: list[SourceAdapter] = [
    FlatpakAdapter(),
    DnfAdapter(),
    AptAdapter(),
    PacmanAdapter(),
    SnapAdapter(),
    LocalAppsAdapter(),
    PipxAdapter(),
    PipAdapter(),
    PnpmAdapter(),
    NpmAdapter(),
    CargoAdapter(),
]


def to_gui_cmd(cmd: list[str]) -> list[str]:
    """Convert a CLI command for non-interactive GUI execution using pkexec."""
    gui_cmd = list(cmd)
    if gui_cmd and gui_cmd[0] == "sudo":
        if shutil.which("pkexec"):
            gui_cmd[0] = "pkexec"
    if len(gui_cmd) >= 3 and "dnf" in gui_cmd and "-y" not in gui_cmd:
        gui_cmd.append("-y")
    if len(gui_cmd) >= 3 and "flatpak" in gui_cmd and "-y" not in gui_cmd:
        gui_cmd.append("-y")
    if len(gui_cmd) >= 3 and ("pip" in gui_cmd[0] or "pip3" in gui_cmd[0]) and "uninstall" in gui_cmd and "-y" not in gui_cmd:
        gui_cmd.append("-y")
    return gui_cmd


def get_active_adapters() -> list[SourceAdapter]:
    """Return all adapters whose underlying tool/source is present on this system."""
    return [adapter for adapter in ALL_ADAPTERS if adapter.is_available()]


def cleanup_desktop_entries(removed_entry: Optional[AppEntry] = None) -> list[str]:
    """Remove orphaned .desktop files (or those matching removed_entry) and refresh caches."""
    removed_files: list[str] = []
    apps_dir = Path.home() / ".local" / "share" / "applications"
    local_bin = Path.home() / ".local" / "bin"

    if apps_dir.is_dir():
        for desktop_file in sorted(apps_dir.glob("*.desktop")):
            should_remove = False
            try:
                content = desktop_file.read_text(errors="replace")
            except OSError:
                continue

            exec_val = ""
            path_val = ""
            for line in content.splitlines():
                if line.startswith("Exec=") and not exec_val:
                    exec_val = line[5:].strip()
                elif line.startswith("Path=") and not path_val:
                    path_val = line[5:].strip()

            if removed_entry is not None:
                target_id = removed_entry.id
                if removed_entry.source == "local":
                    # Match if Exec= or Path= points inside the removed portable app folder/file
                    if target_id in exec_val or target_id in path_val:
                        should_remove = True
                    # Also check if a symlink or wrapper script in ~/.local/bin points into target_id
                    for part in exec_val.split():
                        p = Path(os.path.expanduser(part))
                        if p.is_symlink():
                            try:
                                if target_id in str(p.resolve()):
                                    should_remove = True
                            except OSError:
                                should_remove = True
                        elif p.is_file() and str(p).startswith(str(local_bin)):
                            try:
                                if p.stat().st_size < 16384:
                                    script_txt = p.read_text(errors="replace")
                                    target_name = Path(target_id).name
                                    if target_id in script_txt or target_name in script_txt:
                                        should_remove = True
                                        try:
                                            p.unlink()
                                            removed_files.append(str(p))
                                        except OSError:
                                            pass
                            except OSError:
                                pass
                elif removed_entry.id.lower() in desktop_file.stem.lower():
                    should_remove = True

            # Orphan check: Exec= or Path= points to an explicit path that no longer exists
            if not should_remove and path_val and not Path(os.path.expanduser(path_val)).exists():
                should_remove = True
            if not should_remove and exec_val:
                first_tok = exec_val.split()[0].strip('"').strip("'")
                if first_tok.startswith(("/", "~")):
                    expanded = Path(os.path.expanduser(first_tok))
                    if not expanded.exists():
                        should_remove = True

            if should_remove:
                try:
                    desktop_file.unlink()
                    removed_files.append(str(desktop_file))
                except OSError:
                    pass

    # Remove dangling symlinks in ~/.local/bin pointing into removed_entry.id
    if removed_entry is not None and removed_entry.source == "local" and local_bin.is_dir():
        for item in local_bin.iterdir():
            if item.is_symlink() and not item.exists():
                try:
                    item.unlink()
                    removed_files.append(str(item))
                except OSError:
                    pass

    # Refresh desktop database so GNOME / Albert update immediately
    if shutil.which("update-desktop-database") and apps_dir.is_dir():
        _run_capture(["update-desktop-database", str(apps_dir)])

    return removed_files
