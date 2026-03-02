#!/usr/bin/env python3
"""
Desktopper GUI - Native GTK3 desktop file generator.

A native Linux application for creating .desktop files.
"""

import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, Pango

from desktopper import (
    delete_desktop_file,
    extract_appimage_icon,
    find_icon,
    generate_desktop_content,
    get_output_path,
    is_appimage,
    is_executable,
    list_desktop_files,
    parse_desktop_file,
    update_desktop_database,
)

CATEGORIES = [
    "Other", "Game", "Utility", "Development", "Graphics",
    "AudioVideo", "Network", "Office", "Education", "Science", "System"
]


class ManageDialog(Gtk.Dialog):
    """Dialog for managing existing desktop files."""

    def __init__(self, parent):
        super().__init__(
            title="Manage Desktop Files",
            parent=parent,
            flags=0,
        )
        self.parent_window = parent
        self.set_default_size(500, 400)
        self.add_button(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)

        content = self.get_content_area()
        content.set_spacing(10)
        content.set_margin_start(10)
        content.set_margin_end(10)
        content.set_margin_top(10)
        content.set_margin_bottom(10)

        # List store: name, exec, filename, path
        self.store = Gtk.ListStore(str, str, str, str)
        self.refresh_list()

        # Tree view
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        content.pack_start(scrolled, True, True, 0)

        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_headers_visible(True)

        # Columns
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("Name", renderer, text=0)
        column.set_expand(True)
        self.tree.append_column(column)

        renderer = Gtk.CellRendererText()
        renderer.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
        column = Gtk.TreeViewColumn("Executable", renderer, text=1)
        column.set_expand(True)
        self.tree.append_column(column)

        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("File", renderer, text=2)
        self.tree.append_column(column)

        scrolled.add(self.tree)

        # Buttons
        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        button_box.set_halign(Gtk.Align.CENTER)
        content.pack_start(button_box, False, False, 0)

        edit_btn = Gtk.Button(label="Edit")
        edit_btn.connect("clicked", self.on_edit)
        button_box.pack_start(edit_btn, False, False, 0)

        delete_btn = Gtk.Button(label="Delete")
        delete_btn.get_style_context().add_class("destructive-action")
        delete_btn.connect("clicked", self.on_delete)
        button_box.pack_start(delete_btn, False, False, 0)

        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda b: self.refresh_list())
        button_box.pack_start(refresh_btn, False, False, 0)

        self.show_all()

    def refresh_list(self):
        """Refresh the list of desktop files."""
        self.store.clear()
        for info in list_desktop_files():
            self.store.append([
                info["name"],
                info["exec"],
                info["filename"],
                str(info["path"]),
            ])

    def get_selected(self) -> dict | None:
        """Get the selected desktop file info."""
        selection = self.tree.get_selection()
        model, tree_iter = selection.get_selected()
        if tree_iter is None:
            return None
        return {
            "name": model[tree_iter][0],
            "exec": model[tree_iter][1],
            "filename": model[tree_iter][2],
            "path": Path(model[tree_iter][3]),
        }

    def on_edit(self, button):
        """Load selected desktop file into the main form."""
        selected = self.get_selected()
        if not selected:
            self.show_message("Please select a desktop file to edit.", Gtk.MessageType.WARNING)
            return

        # Parse the full desktop file
        info = parse_desktop_file(selected["path"])
        if not info:
            self.show_message("Could not parse desktop file.", Gtk.MessageType.ERROR)
            return

        # Load into parent window
        self.parent_window.load_desktop_file(info)
        self.response(Gtk.ResponseType.CLOSE)

    def on_delete(self, button):
        """Delete the selected desktop file."""
        selected = self.get_selected()
        if not selected:
            self.show_message("Please select a desktop file to delete.", Gtk.MessageType.WARNING)
            return

        # Confirm deletion
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Delete '{selected['name']}'?",
        )
        dialog.format_secondary_text(f"This will delete:\n{selected['path']}")
        response = dialog.run()
        dialog.destroy()

        if response == Gtk.ResponseType.YES:
            if delete_desktop_file(str(selected["path"]), quiet=True):
                self.refresh_list()
                self.show_message(f"Deleted: {selected['filename']}", Gtk.MessageType.INFO)
            else:
                self.show_message("Failed to delete file.", Gtk.MessageType.ERROR)

    def show_message(self, message: str, msg_type: Gtk.MessageType):
        """Show a message dialog."""
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=msg_type,
            buttons=Gtk.ButtonsType.OK,
            text=message,
        )
        dialog.run()
        dialog.destroy()


class DesktopperWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Desktopper")
        self.set_default_size(600, 500)
        self.set_border_width(10)

        # Main vertical box
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(main_box)

        # Form grid
        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(8)
        main_box.pack_start(grid, False, False, 0)

        row = 0

        # Executable
        label = Gtk.Label(label="Executable:", xalign=0)
        grid.attach(label, 0, row, 1, 1)

        exec_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self.exec_entry = Gtk.Entry()
        self.exec_entry.set_hexpand(True)
        self.exec_entry.set_placeholder_text("Path to executable or AppImage")
        self.exec_entry.connect("changed", self.on_exec_changed)
        exec_box.pack_start(self.exec_entry, True, True, 0)

        browse_exec_btn = Gtk.Button(label="Browse")
        browse_exec_btn.connect("clicked", self.on_browse_exec)
        exec_box.pack_start(browse_exec_btn, False, False, 0)

        grid.attach(exec_box, 1, row, 1, 1)
        row += 1

        # Name
        label = Gtk.Label(label="Name:", xalign=0)
        grid.attach(label, 0, row, 1, 1)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_hexpand(True)
        self.name_entry.set_placeholder_text("Application name")
        self.name_entry.connect("changed", self.on_field_changed)
        grid.attach(self.name_entry, 1, row, 1, 1)
        row += 1

        # Icon
        label = Gtk.Label(label="Icon:", xalign=0)
        grid.attach(label, 0, row, 1, 1)

        icon_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self.icon_entry = Gtk.Entry()
        self.icon_entry.set_hexpand(True)
        self.icon_entry.set_placeholder_text("Path to icon (optional)")
        self.icon_entry.connect("changed", self.on_field_changed)
        icon_box.pack_start(self.icon_entry, True, True, 0)

        browse_icon_btn = Gtk.Button(label="Browse")
        browse_icon_btn.connect("clicked", self.on_browse_icon)
        icon_box.pack_start(browse_icon_btn, False, False, 0)

        self.extract_btn = Gtk.Button(label="Extract")
        self.extract_btn.connect("clicked", self.on_extract_icon)
        self.extract_btn.set_sensitive(False)
        icon_box.pack_start(self.extract_btn, False, False, 0)

        grid.attach(icon_box, 1, row, 1, 1)
        row += 1

        # Description
        label = Gtk.Label(label="Description:", xalign=0)
        grid.attach(label, 0, row, 1, 1)

        self.comment_entry = Gtk.Entry()
        self.comment_entry.set_hexpand(True)
        self.comment_entry.set_placeholder_text("Application description (optional)")
        self.comment_entry.connect("changed", self.on_field_changed)
        grid.attach(self.comment_entry, 1, row, 1, 1)
        row += 1

        # Category
        label = Gtk.Label(label="Category:", xalign=0)
        grid.attach(label, 0, row, 1, 1)

        self.category_combo = Gtk.ComboBoxText()
        for cat in CATEGORIES:
            self.category_combo.append_text(cat)
        self.category_combo.set_active(0)
        self.category_combo.connect("changed", self.on_field_changed)
        grid.attach(self.category_combo, 1, row, 1, 1)
        row += 1

        # Terminal checkbox
        self.terminal_check = Gtk.CheckButton(label="Run in terminal")
        self.terminal_check.connect("toggled", self.on_field_changed)
        grid.attach(self.terminal_check, 1, row, 1, 1)
        row += 1

        # Preview
        preview_frame = Gtk.Frame(label="Preview")
        preview_frame.set_margin_top(10)
        main_box.pack_start(preview_frame, True, True, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        preview_frame.add(scrolled)

        self.preview_text = Gtk.TextView()
        self.preview_text.set_editable(False)
        self.preview_text.set_monospace(True)
        self.preview_text.set_left_margin(5)
        self.preview_text.set_right_margin(5)
        self.preview_text.set_top_margin(5)
        self.preview_text.set_bottom_margin(5)
        scrolled.add(self.preview_text)

        # Buttons
        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        button_box.set_halign(Gtk.Align.CENTER)
        button_box.set_margin_top(10)
        main_box.pack_start(button_box, False, False, 0)

        create_btn = Gtk.Button(label="Create Desktop Entry")
        create_btn.get_style_context().add_class("suggested-action")
        create_btn.connect("clicked", self.on_create)
        button_box.pack_start(create_btn, False, False, 0)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.connect("clicked", self.on_clear)
        button_box.pack_start(clear_btn, False, False, 0)

        manage_btn = Gtk.Button(label="Manage...")
        manage_btn.connect("clicked", self.on_manage)
        button_box.pack_start(manage_btn, False, False, 0)

        # Status bar
        self.status_label = Gtk.Label(label="Ready", xalign=0)
        self.status_label.set_margin_top(10)
        main_box.pack_start(self.status_label, False, False, 0)

    def set_status(self, message: str, is_error: bool = False, is_success: bool = False):
        """Update the status label."""
        self.status_label.set_text(message)

        # Remove previous style classes
        ctx = self.status_label.get_style_context()
        ctx.remove_class("error")
        ctx.remove_class("success")

        if is_error:
            ctx.add_class("error")
        elif is_success:
            ctx.add_class("success")

    def on_browse_exec(self, button):
        """Open file chooser for executable."""
        dialog = Gtk.FileChooserDialog(
            title="Select Executable",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )

        # Add filter for AppImages
        filter_appimage = Gtk.FileFilter()
        filter_appimage.set_name("AppImages")
        filter_appimage.add_pattern("*.AppImage")
        filter_appimage.add_pattern("*.appimage")
        dialog.add_filter(filter_appimage)

        filter_all = Gtk.FileFilter()
        filter_all.set_name("All files")
        filter_all.add_pattern("*")
        dialog.add_filter(filter_all)

        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            self.exec_entry.set_text(dialog.get_filename())
        dialog.destroy()

    def on_browse_icon(self, button):
        """Open file chooser for icon."""
        dialog = Gtk.FileChooserDialog(
            title="Select Icon",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN, Gtk.ResponseType.OK
        )

        filter_images = Gtk.FileFilter()
        filter_images.set_name("Images")
        filter_images.add_pattern("*.png")
        filter_images.add_pattern("*.svg")
        filter_images.add_pattern("*.ico")
        filter_images.add_pattern("*.xpm")
        dialog.add_filter(filter_images)

        filter_all = Gtk.FileFilter()
        filter_all.set_name("All files")
        filter_all.add_pattern("*")
        dialog.add_filter(filter_all)

        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            self.icon_entry.set_text(dialog.get_filename())
        dialog.destroy()

    def on_exec_changed(self, entry):
        """Handle executable path changes."""
        value = entry.get_text().strip()

        if not value:
            self.set_status("Ready")
            self.extract_btn.set_sensitive(False)
            self.update_preview()
            return

        exec_path = Path(value).expanduser()

        if not exec_path.exists():
            self.set_status("File not found")
            self.extract_btn.set_sensitive(False)
            self.update_preview()
            return

        messages = []

        # Check if executable
        if not is_executable(exec_path):
            messages.append("Warning: may not be executable")

        # Detect AppImage
        if is_appimage(exec_path):
            messages.append("AppImage detected")
            self.extract_btn.set_sensitive(True)
        else:
            self.extract_btn.set_sensitive(False)

        # Auto-fill name if empty
        if not self.name_entry.get_text().strip():
            name = exec_path.stem
            for suffix in [".appimage", "-appimage", "_appimage", "-x86_64", "-linux"]:
                if name.lower().endswith(suffix):
                    name = name[:-len(suffix)]
            self.name_entry.set_text(name)

        # Try to find existing icon
        if not self.icon_entry.get_text().strip():
            found_icon = find_icon(exec_path, self.name_entry.get_text())
            if found_icon:
                self.icon_entry.set_text(found_icon)
                messages.append("Icon found")

        status_text = " | ".join(messages) if messages else "Ready"
        is_success = "AppImage" in status_text or "Icon found" in status_text
        self.set_status(status_text, is_success=is_success)

        self.update_preview()

    def on_field_changed(self, widget):
        """Handle any field change."""
        self.update_preview()

    def on_extract_icon(self, button):
        """Extract icon from AppImage."""
        exec_value = self.exec_entry.get_text().strip()
        if not exec_value:
            self.show_error("No executable specified")
            return

        exec_path = Path(exec_value).expanduser().resolve()

        if not is_appimage(exec_path):
            self.show_error("Not an AppImage")
            return

        name = self.name_entry.get_text().strip() or exec_path.stem

        self.set_status("Extracting icon...")

        # Force UI update
        while Gtk.events_pending():
            Gtk.main_iteration()

        extracted = extract_appimage_icon(exec_path, name)

        if extracted:
            self.icon_entry.set_text(extracted)
            self.set_status(f"Icon extracted: {Path(extracted).name}", is_success=True)
        else:
            self.set_status("Could not extract icon from AppImage", is_error=True)

        self.update_preview()

    def update_preview(self):
        """Update the preview text."""
        exec_value = self.exec_entry.get_text().strip()
        name_value = self.name_entry.get_text().strip()

        buffer = self.preview_text.get_buffer()

        if not exec_value:
            buffer.set_text("")
            return

        exec_path = Path(exec_value).expanduser()

        if not exec_path.exists():
            buffer.set_text("# Executable not found")
            return

        name = name_value or exec_path.stem
        icon = self.icon_entry.get_text().strip() or None
        comment = self.comment_entry.get_text().strip() or None
        category = self.category_combo.get_active_text()
        terminal = self.terminal_check.get_active()

        # Resolve icon path
        if icon:
            icon_path = Path(icon).expanduser()
            icon = str(icon_path.resolve()) if icon_path.exists() else None

        content = generate_desktop_content(
            exec_path=exec_path.resolve(),
            name=name,
            icon=icon,
            comment=comment,
            categories=category,
            terminal=terminal,
        )

        buffer.set_text(content)

    def on_create(self, button):
        """Create the .desktop file."""
        exec_value = self.exec_entry.get_text().strip()
        name_value = self.name_entry.get_text().strip()

        if not exec_value:
            self.show_error("Executable path is required")
            return

        exec_path = Path(exec_value).expanduser().resolve()

        if not exec_path.exists():
            self.show_error(f"Executable not found: {exec_path}")
            return

        if not name_value:
            self.show_error("Application name is required")
            return

        icon = self.icon_entry.get_text().strip() or None
        comment = self.comment_entry.get_text().strip() or None
        category = self.category_combo.get_active_text()
        terminal = self.terminal_check.get_active()

        # Resolve icon path
        if icon:
            icon_path = Path(icon).expanduser().resolve()
            icon = str(icon_path) if icon_path.exists() else None

        content = generate_desktop_content(
            exec_path=exec_path,
            name=name_value,
            icon=icon,
            comment=comment,
            categories=category,
            terminal=terminal,
        )

        output_path = get_output_path(name_value)

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(content)
            output_path.chmod(output_path.stat().st_mode | 0o100)
        except OSError as e:
            self.show_error(f"Failed to write file: {e}")
            return

        update_desktop_database(quiet=True)

        self.set_status(f"Created: {output_path}", is_success=True)
        self.show_info(f"Desktop file created!\n\n{output_path}")

    def on_clear(self, button):
        """Clear all fields."""
        self.exec_entry.set_text("")
        self.name_entry.set_text("")
        self.icon_entry.set_text("")
        self.comment_entry.set_text("")
        self.category_combo.set_active(0)
        self.terminal_check.set_active(False)
        self.preview_text.get_buffer().set_text("")
        self.extract_btn.set_sensitive(False)
        self.set_status("Cleared")

    def on_manage(self, button):
        """Open the manage dialog."""
        dialog = ManageDialog(self)
        dialog.run()
        dialog.destroy()

    def load_desktop_file(self, info: dict):
        """Load a desktop file's info into the form for editing."""
        self.exec_entry.set_text(info.get("exec", ""))
        self.name_entry.set_text(info.get("name", ""))
        self.icon_entry.set_text(info.get("icon", ""))
        self.comment_entry.set_text(info.get("comment", ""))

        # Set category
        category = info.get("categories", "Other").split(";")[0]
        if category in CATEGORIES:
            self.category_combo.set_active(CATEGORIES.index(category))
        else:
            self.category_combo.set_active(0)

        self.terminal_check.set_active(info.get("terminal", False))
        self.set_status(f"Loaded: {info.get('name', 'Unknown')}", is_success=True)

    def show_error(self, message: str):
        """Show error dialog."""
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=message,
        )
        dialog.run()
        dialog.destroy()

    def show_info(self, message: str):
        """Show info dialog."""
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=message,
        )
        dialog.run()
        dialog.destroy()


def main() -> int:
    # Add custom CSS for status colors
    css_provider = Gtk.CssProvider()
    css_provider.load_from_data(b"""
        .error { color: #cc0000; }
        .success { color: #4e9a06; }
    """)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        css_provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    win = DesktopperWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
