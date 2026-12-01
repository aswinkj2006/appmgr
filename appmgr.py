#!/usr/bin/env python3
"""appmgr - Unified App & Package Manager across Fedora sources."""

from __future__ import annotations

import argparse
import curses
import os
import shlex
import subprocess
import sys
from typing import Optional

from sources import AppEntry, SourceAdapter, cleanup_desktop_entries, get_active_adapters


SOURCE_COLORS = {
    "flatpak": 2,   # cyan/blue
    "dnf": 3,       # green
    "local": 4,     # yellow
    "pip": 5,       # magenta
    "pipx": 5,
    "npm": 6,       # red/orange
    "pnpm": 6,
    "snap": 4,
    "cargo": 6,
}


def run_interactive_cmd(cmd: list[str], pause: bool = True) -> int:
    """Run a command with full terminal control (supports sudo/prompts)."""
    print(f"\n\033[1;36m>>> Running:\033[0m {shlex.join(cmd)}\n")
    try:
        res = subprocess.run(cmd)
        rc = res.returncode
    except KeyboardInterrupt:
        rc = 130
    if pause:
        status = "\033[1;32mDone\033[0m" if rc == 0 else f"\033[1;31mExited ({rc})\033[0m"
        print(f"\n{status}. Press Enter to continue...")
        try:
            input()
        except EOFError:
            pass
    return rc


def confirm_uninstall(entry: AppEntry, adapter: SourceAdapter) -> bool:
    """Prompt user for confirmation before uninstalling, with extra guard for protected packages."""
    cmd = adapter.uninstall_cmd(entry.id)
    print(f"\n\033[1;33mUninstall:\033[0m {entry.name} ({entry.version}) [{entry.source}]")
    print(f"\033[2mCommand:\033[0m   {shlex.join(cmd)}")
    if entry.is_protected():
        print(
            f"\n\033[1;31mWARNING:\033[0m '{entry.id}' looks like a core Fedora/GNOME system package!"
        )
        typed = input(f"Type '{entry.id}' to confirm removal (or press Enter to cancel): ").strip()
        return typed == entry.id
    ans = input("Proceed? [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def collect_installed(
    adapters: list[SourceAdapter],
    source_filter: Optional[str] = None,
    include_all: bool = False,
) -> list[AppEntry]:
    """Collect installed entries across active adapters."""
    entries: list[AppEntry] = []
    for adapter in adapters:
        if source_filter and adapter.name != source_filter:
            continue
        entries.extend(adapter.list_installed(include_all=include_all))
    return entries


def search_sources(
    adapters: list[SourceAdapter],
    query: str,
    source_filter: Optional[str] = None,
) -> list[AppEntry]:
    """Search for installable packages across searchable adapters."""
    results: list[AppEntry] = []
    for adapter in adapters:
        if source_filter and adapter.name != source_filter:
            continue
        if adapter.name == "local":
            continue
        results.extend(adapter.search(query))
    return results


# ---------------------------------------------------------------------------
# Curses TUI
# ---------------------------------------------------------------------------

class AppMgrTUI:
    """Interactive terminal UI for browsing, installing, and uninstalling apps."""

    def __init__(self, stdscr: curses.window, adapters: list[SourceAdapter]) -> None:
        self.stdscr = stdscr
        self.adapters = adapters
        self.adapter_map = {a.name: a for a in adapters}
        self.tabs = ["ALL"] + [a.name for a in adapters]
        self.tab_idx = 0
        self.include_all = False
        self.mode = "installed"  # "installed" or "install_search"
        self.search_query = ""
        self.typing_filter = False
        self.cursor = 0
        self.scroll = 0
        self.status_msg = "Loading installed apps..."
        self.installed_cache: list[AppEntry] = []
        self.install_results: list[AppEntry] = []

    def init_colors(self) -> None:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)   # selection
        curses.init_pair(2, curses.COLOR_CYAN, -1)                   # flatpak
        curses.init_pair(3, curses.COLOR_GREEN, -1)                  # dnf
        curses.init_pair(4, curses.COLOR_YELLOW, -1)                 # local / snap
        curses.init_pair(5, curses.COLOR_MAGENTA, -1)                # pip
        curses.init_pair(6, curses.COLOR_RED, -1)                    # npm / pnpm / cargo
        curses.init_pair(7, curses.COLOR_WHITE, curses.COLOR_BLUE)   # header bar
        curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_WHITE)  # active tab

    def refresh_installed(self) -> None:
        self.draw_loading("Scanning installed apps across all sources...")
        self.installed_cache = collect_installed(self.adapters, include_all=self.include_all)
        self.status_msg = f"Loaded {len(self.installed_cache)} items across {len(self.adapters)} sources."
        self.cursor = 0
        self.scroll = 0

    def draw_loading(self, msg: str) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        y = max(0, h // 2)
        x = max(0, (w - len(msg)) // 2)
        self.stdscr.addstr(y, x, msg[: w - 1], curses.A_BOLD)
        self.stdscr.refresh()

    def filtered_entries(self) -> list[AppEntry]:
        if self.mode == "install_search":
            items = self.install_results
        else:
            items = self.installed_cache

        active_tab = self.tabs[self.tab_idx]
        if active_tab != "ALL":
            items = [e for e in items if e.source == active_tab]

        q = self.search_query.strip().lower()
        if q and self.mode == "installed":
            items = [
                e for e in items
                if q in e.name.lower() or q in e.id.lower() or q in e.description.lower()
            ]
        return items

    def prompt_text(self, prompt: str) -> str:
        h, w = self.stdscr.getmaxyx()
        curses.echo()
        curses.curs_set(1)
        self.stdscr.move(h - 1, 0)
        self.stdscr.clrtoeol()
        self.stdscr.addstr(h - 1, 0, prompt[: w - 2], curses.A_BOLD)
        self.stdscr.refresh()
        try:
            raw = self.stdscr.getstr(h - 1, min(len(prompt), w - 2), 80)
            val = raw.decode("utf-8", errors="replace").strip()
        except Exception:
            val = ""
        curses.noecho()
        curses.curs_set(0)
        return val

    def draw(self, entries: list[AppEntry]) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        if h < 8 or w < 40:
            self.stdscr.addstr(0, 0, "Terminal too small")
            self.stdscr.refresh()
            return

        # Header
        mode_label = "INSTALL SEARCH" if self.mode == "install_search" else "INSTALLED APPS"
        all_flag = " [ALL PKGS]" if self.include_all else " [USER APPS]"
        header = f" appmgr — {mode_label}{all_flag if self.mode == 'installed' else ''} "
        self.stdscr.attron(curses.color_pair(7) | curses.A_BOLD)
        self.stdscr.addstr(0, 0, header.ljust(w)[: w - 1])
        self.stdscr.attroff(curses.color_pair(7) | curses.A_BOLD)

        # Tabs row
        x = 1
        for idx, tab in enumerate(self.tabs):
            label = f" {tab} "
            if x + len(label) >= w - 1:
                break
            if idx == self.tab_idx:
                self.stdscr.addstr(1, x, label, curses.color_pair(8) | curses.A_BOLD)
            else:
                self.stdscr.addstr(1, x, label)
            x += len(label) + 1

        # Filter / Search line
        filter_prefix = "Filter (/): " if not self.typing_filter else "Filter [typing]: "
        filter_str = f"{filter_prefix}{self.search_query}" if self.mode == "installed" else f"Search results for: {self.search_query}"
        self.stdscr.addstr(2, 1, filter_str[: w - 2], curses.A_DIM if not self.typing_filter else curses.A_BOLD)

        # Column header
        col_hdr = f"{'SOURCE':<9} {'NAME':<28} {'VERSION':<18} {'DESCRIPTION'}"
        self.stdscr.addstr(3, 1, col_hdr[: w - 2], curses.A_UNDERLINE | curses.A_BOLD)

        # List viewport
        list_top = 4
        list_bottom = h - 3
        view_h = max(1, list_bottom - list_top)

        if self.cursor >= len(entries):
            self.cursor = max(0, len(entries) - 1)
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        elif self.cursor >= self.scroll + view_h:
            self.scroll = self.cursor - view_h + 1

        if not entries:
            empty_msg = "No matching apps found."
            self.stdscr.addstr(list_top + 1, 2, empty_msg[: w - 3], curses.A_DIM)
        else:
            for row_i in range(view_h):
                idx = self.scroll + row_i
                if idx >= len(entries):
                    break
                entry = entries[idx]
                y = list_top + row_i
                is_sel = idx == self.cursor

                src_str = f"[{entry.source}]".ljust(9)
                name_str = entry.name[:27].ljust(28)
                ver_str = entry.version[:17].ljust(18)
                desc_max = max(0, w - 58)
                desc_str = entry.description[:desc_max]

                if is_sel:
                    line = f"{src_str} {name_str} {ver_str} {desc_str}"
                    self.stdscr.addstr(y, 1, line.ljust(w - 2)[: w - 2], curses.color_pair(1) | curses.A_BOLD)
                else:
                    c_pair = SOURCE_COLORS.get(entry.source, 0)
                    self.stdscr.addstr(y, 1, src_str, curses.color_pair(c_pair) | curses.A_BOLD)
                    self.stdscr.addstr(y, 11, f"{name_str} {ver_str} {desc_str}"[: w - 12])

        # Status & Help footer
        footer_y = h - 2
        help_bar = (
            " [↑/↓] Move  [Tab] Source  [/] Filter  [i] Install  "
            "[Enter/d] Uninstall  [u] Update  [c] Clean Icons  [a] All  [q] Quit "
        )
        if self.mode == "install_search":
            help_bar = " [↑/↓] Move  [Tab] Source  [Enter] Install Selected  [i] New Search  [Esc] Back to Installed  [q] Quit "

        self.stdscr.addstr(footer_y, 0, self.status_msg[: w - 1].ljust(w - 1), curses.A_REVERSE)
        self.stdscr.addstr(h - 1, 0, help_bar[: w - 1], curses.A_BOLD)
        self.stdscr.refresh()

    def suspend_and_run(self, fn) -> None:
        curses.def_prog_mode()
        curses.endwin()
        try:
            fn()
        finally:
            curses.reset_prog_mode()
            self.stdscr.refresh()

    def handle_action(self, entry: AppEntry) -> None:
        adapter = self.adapter_map.get(entry.source)
        if not adapter:
            return
        if self.mode == "install_search":
            def _do_install() -> None:
                cmd = adapter.install_cmd(entry.id)
                print(f"\n\033[1;36mInstall:\033[0m {entry.name} [{entry.source}]")
                ans = input(f"Run '{shlex.join(cmd)}'? [Y/n]: ").strip().lower()
                if ans in ("", "y", "yes"):
                    run_interactive_cmd(cmd, pause=True)
            self.suspend_and_run(_do_install)
            self.mode = "installed"
            self.search_query = ""
            self.refresh_installed()
        else:
            def _do_uninstall() -> None:
                if confirm_uninstall(entry, adapter):
                    cmd = adapter.uninstall_cmd(entry.id)
                    rc = run_interactive_cmd(cmd, pause=False)
                    if rc == 0:
                        cleaned = cleanup_desktop_entries(entry)
                        if cleaned:
                            print("\033[1;32mCleaned desktop entries:\033[0m")
                            for f in cleaned:
                                print(f"  - {f}")
                    print("\nPress Enter to continue...")
                    try:
                        input()
                    except EOFError:
                        pass
            self.suspend_and_run(_do_uninstall)
            self.refresh_installed()

    def handle_update_all(self) -> None:
        def _do_update() -> None:
            print("\n\033[1;36m=== Updating All Active Sources ===\033[0m")
            for adapter in self.adapters:
                cmd = adapter.update_cmd()
                if cmd:
                    run_interactive_cmd(cmd, pause=False)
            print("\n\033[1;32mAll updates finished.\033[0m Press Enter to return...")
            try:
                input()
            except EOFError:
                pass
        self.suspend_and_run(_do_update)
        self.refresh_installed()

    def run(self) -> None:
        curses.curs_set(0)
        self.init_colors()
        self.refresh_installed()

        while True:
            entries = self.filtered_entries()
            self.draw(entries)
            ch = self.stdscr.getch()

            if self.typing_filter:
                if ch in (10, 13, 27):  # Enter or Esc
                    self.typing_filter = False
                    if ch == 27:
                        self.search_query = ""
                    self.cursor = 0
                    self.scroll = 0
                elif ch in (curses.KEY_BACKSPACE, 127, 8):
                    self.search_query = self.search_query[:-1]
                    self.cursor = 0
                elif 32 <= ch <= 126:
                    self.search_query += chr(ch)
                    self.cursor = 0
                continue

            if ch in (ord("q"), ord("Q")):
                break
            elif ch == 27:  # Esc
                if self.mode == "install_search":
                    self.mode = "installed"
                    self.search_query = ""
                    self.cursor = 0
                elif self.search_query:
                    self.search_query = ""
                    self.cursor = 0
            elif ch in (curses.KEY_DOWN, ord("j")):
                if entries and self.cursor < len(entries) - 1:
                    self.cursor += 1
            elif ch in (curses.KEY_UP, ord("k")):
                if self.cursor > 0:
                    self.cursor -= 1
            elif ch == curses.KEY_NPAGE:
                self.cursor = min(max(0, len(entries) - 1), self.cursor + 15)
            elif ch == curses.KEY_PPAGE:
                self.cursor = max(0, self.cursor - 15)
            elif ch == 9:  # Tab
                self.tab_idx = (self.tab_idx + 1) % len(self.tabs)
                self.cursor = 0
                self.scroll = 0
            elif ch == curses.KEY_BTAB:
                self.tab_idx = (self.tab_idx - 1) % len(self.tabs)
                self.cursor = 0
                self.scroll = 0
            elif ch == ord("/") and self.mode == "installed":
                self.typing_filter = True
            elif ch == ord("a") and self.mode == "installed":
                self.include_all = not self.include_all
                self.refresh_installed()
            elif ch == ord("r") and self.mode == "installed":
                self.refresh_installed()
            elif ch == ord("i"):
                query = self.prompt_text("Install search (app/package name): ")
                if query:
                    self.draw_loading(f"Searching repositories for '{query}'...")
                    self.install_results = search_sources(self.adapters, query)
                    self.mode = "install_search"
                    self.search_query = query
                    self.tab_idx = 0
                    self.cursor = 0
                    self.scroll = 0
                    self.status_msg = f"Found {len(self.install_results)} installable matches for '{query}'."
            elif ch in (10, 13, ord("d"), ord("x")):
                if entries:
                    self.handle_action(entries[self.cursor])
            elif ch == ord("u"):
                self.handle_update_all()
            elif ch == ord("c"):
                cleaned = cleanup_desktop_entries()
                if cleaned:
                    self.status_msg = f"Removed {len(cleaned)} orphaned launcher(s) & refreshed app grid."
                else:
                    self.status_msg = "Refreshed desktop app database (no orphaned launchers found)."


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_list(args: argparse.Namespace, adapters: list[SourceAdapter]) -> int:
    entries = collect_installed(adapters, source_filter=args.source, include_all=args.all)
    if args.query:
        q = args.query.lower()
        entries = [e for e in entries if q in e.name.lower() or q in e.id.lower()]
    if not entries:
        print("No matching apps found.")
        return 0
    print(f"{'SOURCE':<10} {'NAME':<30} {'VERSION':<18} {'DESCRIPTION'}")
    print("-" * 90)
    for e in entries:
        print(f"{e.source:<10} {e.name[:29]:<30} {e.version[:17]:<18} {e.description[:50]}")
    print(f"\nTotal: {len(entries)} item(s)")
    return 0


def cmd_search(args: argparse.Namespace, adapters: list[SourceAdapter]) -> int:
    results = search_sources(adapters, args.query, source_filter=args.source)
    if not results:
        print(f"No matches found for '{args.query}'.")
        return 1
    print(f"{'IDX':<4} {'SOURCE':<10} {'NAME':<30} {'VERSION':<14} {'DESCRIPTION'}")
    print("-" * 92)
    for i, e in enumerate(results, 1):
        print(f"{i:<4} {e.source:<10} {e.name[:29]:<30} {e.version[:13]:<14} {e.description[:45]}")
    return 0


def _pick_entry(entries: list[AppEntry], action: str) -> Optional[AppEntry]:
    if len(entries) == 1:
        return entries[0]
    print(f"\nMultiple matches for {action}:")
    for i, e in enumerate(entries[:25], 1):
        print(f"  [{i}] [{e.source}] {e.name} ({e.version}) - {e.description[:50]}")
    raw = input("Select number (or Enter to cancel): ").strip()
    if not raw.isdigit():
        return None
    idx = int(raw) - 1
    if 0 <= idx < min(25, len(entries)):
        return entries[idx]
    return None


def cmd_install(args: argparse.Namespace, adapters: list[SourceAdapter]) -> int:
    adapter_map = {a.name: a for a in adapters}
    results = search_sources(adapters, args.query, source_filter=args.source)
    if not results:
        print(f"No installable packages found for '{args.query}'.")
        return 1
    exact = [e for e in results if e.id.lower() == args.query.lower() or e.name.lower() == args.query.lower()]
    chosen = exact[0] if len(exact) == 1 else _pick_entry(results, "install")
    if not chosen:
        return 0
    cmd = adapter_map[chosen.source].install_cmd(chosen.id)
    return run_interactive_cmd(cmd, pause=False)


def cmd_uninstall(args: argparse.Namespace, adapters: list[SourceAdapter]) -> int:
    adapter_map = {a.name: a for a in adapters}
    entries = collect_installed(adapters, source_filter=args.source, include_all=True)
    q = args.query.lower()
    matches = [e for e in entries if q == e.id.lower() or q == e.name.lower()]
    if not matches:
        matches = [e for e in entries if q in e.id.lower() or q in e.name.lower()]
    if not matches:
        print(f"No installed app matching '{args.query}'.")
        return 1
    chosen = _pick_entry(matches, "uninstall")
    if not chosen:
        return 0
    adapter = adapter_map[chosen.source]
    if confirm_uninstall(chosen, adapter):
        rc = run_interactive_cmd(adapter.uninstall_cmd(chosen.id), pause=False)
        if rc == 0:
            cleaned = cleanup_desktop_entries(chosen)
            if cleaned:
                print("\033[1;32mCleaned desktop entries:\033[0m")
                for f in cleaned:
                    print(f"  - {f}")
        return rc
    print("Cancelled.")
    return 0


def cmd_cleanup(_args: argparse.Namespace, _adapters: list[SourceAdapter]) -> int:
    cleaned = cleanup_desktop_entries()
    if cleaned:
        print("Removed orphaned desktop launchers:")
        for f in cleaned:
            print(f"  - {f}")
    else:
        print("No orphaned desktop launchers found.")
    print("Desktop application database refreshed.")
    return 0


def cmd_update(args: argparse.Namespace, adapters: list[SourceAdapter]) -> int:
    for adapter in adapters:
        if args.source and adapter.name != args.source:
            continue
        cmd = adapter.update_cmd()
        if cmd:
            run_interactive_cmd(cmd, pause=False)
    return 0


def build_parser(source_names: list[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="appmgr",
        description="Unified App & Package Manager across dnf, apt, pacman, flatpak, pip, npm, pnpm, local apps, etc.",
    )
    parser.add_argument("--gui", action="store_true", help="Launch the GTK4/Libadwaita graphical interface")
    sub = parser.add_subparsers(dest="command")

    p_list = sub.add_parser("list", help="List installed apps across sources")
    p_list.add_argument("query", nargs="?", default="", help="Optional name filter")
    p_list.add_argument("-s", "--source", choices=source_names, help="Filter by source")
    p_list.add_argument("-a", "--all", action="store_true", help="Include all RPMs and runtimes")

    p_search = sub.add_parser("search", help="Search installable apps across sources")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("-s", "--source", choices=source_names, help="Filter by source")

    p_install = sub.add_parser("install", help="Search and install an app")
    p_install.add_argument("query", help="App or package name")
    p_install.add_argument("-s", "--source", choices=source_names, help="Specific source")

    p_un = sub.add_parser("uninstall", aliases=["remove"], help="Uninstall an installed app")
    p_un.add_argument("query", help="App or package name")
    p_un.add_argument("-s", "--source", choices=source_names, help="Specific source")

    p_up = sub.add_parser("update", help="Update all active sources")
    p_up.add_argument("-s", "--source", choices=source_names, help="Specific source")

    sub.add_parser("cleanup", help="Remove orphaned .desktop launchers and refresh app grid")

    return parser


def main() -> int:
    adapters = get_active_adapters()
    source_names = [a.name for a in adapters]
    parser = build_parser(source_names)
    args = parser.parse_args()

    if args.gui:
        from gui import launch_gui
        return launch_gui()

    if not args.command:
        curses.wrapper(lambda stdscr: AppMgrTUI(stdscr, adapters).run())
        return 0
    if args.command == "list":
        return cmd_list(args, adapters)
    if args.command == "search":
        return cmd_search(args, adapters)
    if args.command == "install":
        return cmd_install(args, adapters)
    if args.command in ("uninstall", "remove"):
        return cmd_uninstall(args, adapters)
    if args.command == "update":
        return cmd_update(args, adapters)
    if args.command == "cleanup":
        return cmd_cleanup(args, adapters)
    return 0


if __name__ == "__main__":
    sys.exit(main())
