"""Native GTK4 / Libadwaita GUI for appmgr."""

from __future__ import annotations

import shlex
import subprocess
import threading
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from sources import (  # noqa: E402
    AppEntry,
    SourceAdapter,
    cleanup_desktop_entries,
    get_active_adapters,
    to_gui_cmd,
)

SOURCE_CSS = """
.source-pill {
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 11px;
  font-weight: 700;
}
.src-flatpak { background: alpha(@accent_bg_color, 0.22); color: @accent_color; }
.src-dnf, .src-apt, .src-pacman { background: alpha(#2ec27e, 0.22); color: #2ec27e; }
.src-local, .src-snap { background: alpha(#e5a50a, 0.22); color: #e5a50a; }
.src-pip, .src-pipx { background: alpha(#c061cb, 0.22); color: #c061cb; }
.src-npm, .src-pnpm, .src-cargo { background: alpha(#e01b24, 0.20); color: #f66151; }
"""


class AppMgrWindow(Adw.ApplicationWindow):
    """Main GTK4/Libadwaita window for browsing, installing, and uninstalling apps."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="App Manager")
        self.set_default_size(980, 660)

        self.adapters: list[SourceAdapter] = get_active_adapters()
        self.adapter_map = {a.name: a for a in self.adapters}

        self.mode = "installed"  # "installed" | "install"
        self.active_source: Optional[str] = None
        self.include_all = False
        self.installed_cache: list[AppEntry] = []
        self.search_results: list[AppEntry] = []
        self.busy = False

        self._apply_css()
        self._build_ui()
        self._load_installed_async()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_string(SOURCE_CSS)
        display = self.get_display()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_ui(self) -> None:
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        self.split_view = Adw.NavigationSplitView()
        self.toast_overlay.set_child(self.split_view)

        # --- Sidebar ---
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        sidebar_hdr = Adw.HeaderBar()
        sidebar_hdr.set_show_end_title_buttons(False)
        sidebar_hdr.set_title_widget(Adw.WindowTitle(title="Sources", subtitle="appmgr"))
        sidebar_box.append(sidebar_hdr)

        self.source_list = Gtk.ListBox()
        self.source_list.add_css_class("navigation-sidebar")
        self.source_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.source_list.connect("row-selected", self._on_source_selected)

        all_row = self._make_sidebar_row("All Sources", None, "view-grid-symbolic")
        self.source_list.append(all_row)
        for adapter in self.adapters:
            icon = "package-x-generic-symbolic"
            if adapter.name == "flatpak":
                icon = "application-x-executable-symbolic"
            elif adapter.name == "local":
                icon = "folder-symbolic"
            self.source_list.append(self._make_sidebar_row(adapter.name, adapter.name, icon))

        sidebar_scroll = Gtk.ScrolledWindow(vexpand=True)
        sidebar_scroll.set_child(self.source_list)
        sidebar_box.append(sidebar_scroll)

        # Sidebar bottom utility buttons
        util_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        util_box.set_margin_start(12)
        util_box.set_margin_end(12)
        util_box.set_margin_top(8)
        util_box.set_margin_bottom(12)

        update_btn = Gtk.Button(label="Update All Sources")
        update_btn.add_css_class("suggested-action")
        update_btn.connect("clicked", lambda *_: self._run_update_all())
        util_box.append(update_btn)

        clean_btn = Gtk.Button(label="Clean Orphaned Icons")
        clean_btn.connect("clicked", lambda *_: self._run_cleanup())
        util_box.append(clean_btn)

        sidebar_box.append(util_box)
        self.split_view.set_sidebar(Adw.NavigationPage(title="Sources", child=sidebar_box))

        # --- Content Area ---
        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header = Adw.HeaderBar()

        # Mode toggle (Installed vs Install New)
        mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_box.add_css_class("linked")
        self.btn_installed = Gtk.ToggleButton(label="Installed", active=True)
        self.btn_install = Gtk.ToggleButton(label="Install New", group=self.btn_installed)
        self.btn_installed.connect("toggled", self._on_mode_toggled)
        mode_box.append(self.btn_installed)
        mode_box.append(self.btn_install)
        header.set_title_widget(mode_box)

        # Header right controls
        self.btn_all = Gtk.ToggleButton(label="All Pkgs")
        self.btn_all.set_tooltip_text("Include all system RPMs and Flatpak runtimes")
        self.btn_all.connect("toggled", self._on_all_toggled)
        header.pack_end(self.btn_all)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        refresh_btn.set_tooltip_text("Refresh list")
        refresh_btn.connect("clicked", lambda *_: self._load_installed_async())
        header.pack_end(refresh_btn)

        content_box.append(header)

        # Search bar
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_box.set_margin_start(16)
        search_box.set_margin_end(16)
        search_box.set_margin_top(10)
        search_box.set_margin_bottom(8)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_hexpand(True)
        self.search_entry.set_placeholder_text("Filter installed apps...")
        self.search_entry.connect("search-changed", lambda *_: self._render_list())
        self.search_entry.connect("activate", lambda *_: self._on_search_activate())
        search_box.append(self.search_entry)

        self.search_go_btn = Gtk.Button(label="Search")
        self.search_go_btn.add_css_class("suggested-action")
        self.search_go_btn.set_visible(False)
        self.search_go_btn.connect("clicked", lambda *_: self._on_search_activate())
        search_box.append(self.search_go_btn)

        content_box.append(search_box)

        # Status / Spinner bar
        self.status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_box.set_margin_start(18)
        self.status_box.set_margin_end(18)
        self.status_box.set_margin_bottom(6)
        self.spinner = Gtk.Spinner()
        self.status_label = Gtk.Label(label="Loading...", xalign=0)
        self.status_label.add_css_class("dim-label")
        self.status_box.append(self.spinner)
        self.status_box.append(self.status_label)
        content_box.append(self.status_box)

        # Main List
        self.app_listbox = Gtk.ListBox()
        self.app_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.app_listbox.add_css_class("boxed-list")
        self.app_listbox.set_margin_start(16)
        self.app_listbox.set_margin_end(16)
        self.app_listbox.set_margin_bottom(16)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(self.app_listbox)
        content_box.append(scroll)

        self.split_view.set_content(Adw.NavigationPage(title="Apps", child=content_box))
        self.source_list.select_row(all_row)

    def _make_sidebar_row(self, title: str, source_key: Optional[str], icon_name: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row._source_key = source_key  # type: ignore[attr-defined]
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=title, xalign=0))
        row.set_child(box)
        return row

    def _set_busy(self, busy: bool, message: str) -> None:
        self.busy = busy
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.status_label.set_text(message)

    def _toast(self, text: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=text))

    def _on_source_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is not None:
            self.active_source = getattr(row, "_source_key", None)
            self._render_list()

    def _on_mode_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.mode = "installed" if btn.get_active() else "install"
        is_install = self.mode == "install"
        self.search_go_btn.set_visible(is_install)
        self.btn_all.set_visible(not is_install)
        self.search_entry.set_placeholder_text(
            "Type an app name and press Enter to search repositories..."
            if is_install
            else "Filter installed apps..."
        )
        self._render_list()

    def _on_all_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.include_all = btn.get_active()
        self._load_installed_async()

    def _load_installed_async(self) -> None:
        self._set_busy(True, "Scanning installed apps across all sources...")

        def worker() -> None:
            items: list[AppEntry] = []
            for adapter in self.adapters:
                items.extend(adapter.list_installed(include_all=self.include_all))
            GLib.idle_add(self._on_installed_loaded, items)

        threading.Thread(target=worker, daemon=True).start()

    def _on_installed_loaded(self, items: list[AppEntry]) -> None:
        self.installed_cache = items
        self._set_busy(False, f"{len(items)} installed items across {len(self.adapters)} sources")
        self._render_list()

    def _on_search_activate(self) -> None:
        if self.mode != "install":
            return
        query = self.search_entry.get_text().strip()
        if not query:
            return
        self._set_busy(True, f"Searching repositories for '{query}'...")

        def worker() -> None:
            results: list[AppEntry] = []
            for adapter in self.adapters:
                if adapter.name == "local":
                    continue
                results.extend(adapter.search(query))
            GLib.idle_add(self._on_search_loaded, query, results)

        threading.Thread(target=worker, daemon=True).start()

    def _on_search_loaded(self, query: str, results: list[AppEntry]) -> None:
        self.search_results = results
        self._set_busy(False, f"Found {len(results)} installable matches for '{query}'")
        self._render_list()

    def _render_list(self) -> None:
        while True:
            child = self.app_listbox.get_first_child()
            if child is None:
                break
            self.app_listbox.remove(child)

        items = self.search_results if self.mode == "install" else self.installed_cache
        if self.active_source:
            items = [e for e in items if e.source == self.active_source]

        q = self.search_entry.get_text().strip().lower()
        if q and self.mode == "installed":
            items = [
                e for e in items
                if q in e.name.lower() or q in e.id.lower() or q in e.description.lower()
            ]

        if not items:
            empty = Adw.ActionRow(
                title="No apps to display",
                subtitle="Try changing the source filter or searching for a package."
                if self.mode == "installed"
                else "Type an app name above and press Search.",
            )
            self.app_listbox.append(empty)
            return

        for entry in items[:250]:
            title = GLib.markup_escape_text(f"{entry.name}  ({entry.version})")
            subtitle = GLib.markup_escape_text(entry.description or entry.id)
            row = Adw.ActionRow(title=title, subtitle=subtitle)

            badge = Gtk.Label(label=entry.source)
            badge.add_css_class("source-pill")
            badge.add_css_class(f"src-{entry.source}")
            badge.set_valign(Gtk.Align.CENTER)
            row.add_suffix(badge)

            if self.mode == "install":
                btn = Gtk.Button(label="Install")
                btn.add_css_class("suggested-action")
                btn.set_valign(Gtk.Align.CENTER)
                btn.connect("clicked", lambda _b, e=entry: self._confirm_and_run(e, install=True))
            else:
                btn = Gtk.Button(label="Uninstall")
                btn.add_css_class("destructive-action")
                btn.set_valign(Gtk.Align.CENTER)
                btn.connect("clicked", lambda _b, e=entry: self._confirm_and_run(e, install=False))

            row.add_suffix(btn)
            self.app_listbox.append(row)

    def _confirm_and_run(self, entry: AppEntry, install: bool) -> None:
        adapter = self.adapter_map.get(entry.source)
        if not adapter:
            return
        raw_cmd = adapter.install_cmd(entry.id) if install else adapter.uninstall_cmd(entry.id)
        gui_cmd = to_gui_cmd(raw_cmd)

        action_word = "Install" if install else "Uninstall"
        body = f"Command: {shlex.join(gui_cmd)}"
        if not install and entry.is_protected():
            body = (
                f"WARNING: '{entry.id}' appears to be a core Fedora/GNOME system package!\n\n"
                f"{body}"
            )

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"{action_word} {entry.name}?",
            body=body,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("proceed", action_word)
        dialog.set_response_appearance(
            "proceed",
            Adw.ResponseAppearance.SUGGESTED if install else Adw.ResponseAppearance.DESTRUCTIVE,
        )
        dialog.connect("response", self._on_dialog_response, entry, gui_cmd, install)
        dialog.present()

    def _on_dialog_response(
        self,
        _dialog: Adw.MessageDialog,
        response: str,
        entry: AppEntry,
        cmd: list[str],
        install: bool,
    ) -> None:
        if response != "proceed":
            return
        verb = "Installing" if install else "Uninstalling"
        self._set_busy(True, f"{verb} {entry.name}...")

        def worker() -> None:
            res = subprocess.run(cmd, capture_output=True, text=True)
            cleaned: list[str] = []
            if res.returncode == 0 and not install:
                cleaned = cleanup_desktop_entries(entry)
            GLib.idle_add(self._on_action_finished, entry, install, res.returncode, res.stderr, cleaned)

        threading.Thread(target=worker, daemon=True).start()

    def _on_action_finished(
        self,
        entry: AppEntry,
        install: bool,
        rc: int,
        stderr: str,
        cleaned: list[str],
    ) -> None:
        if rc == 0:
            verb = "Installed" if install else "Uninstalled"
            msg = f"{verb} {entry.name}"
            if cleaned:
                msg += f" (cleaned {len(cleaned)} launcher(s))"
            self._toast(msg)
            self._load_installed_async()
        else:
            err_line = (stderr or "Action failed or was cancelled").strip().splitlines()[-1]
            self._set_busy(False, f"Error: {err_line}")
            self._toast(f"Failed: {err_line[:70]}")

    def _run_update_all(self) -> None:
        self._set_busy(True, "Updating all active sources...")

        def worker() -> None:
            failures = 0
            for adapter in self.adapters:
                cmd = adapter.update_cmd()
                if cmd:
                    res = subprocess.run(to_gui_cmd(cmd), capture_output=True, text=True)
                    if res.returncode != 0:
                        failures += 1
            GLib.idle_add(self._on_update_done, failures)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_done(self, failures: int) -> None:
        if failures == 0:
            self._toast("All sources updated!")
        else:
            self._toast(f"Updates finished with {failures} warning(s).")
        self._load_installed_async()

    def _run_cleanup(self) -> None:
        cleaned = cleanup_desktop_entries()
        if cleaned:
            self._toast(f"Removed {len(cleaned)} orphaned icon(s) & refreshed app grid.")
        else:
            self._toast("App database refreshed (no orphaned icons found).")


class AppMgrApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="io.github.appmgr",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = AppMgrWindow(self)
        win.present()


def launch_gui() -> int:
    app = AppMgrApplication()
    return app.run(None)
