#!/usr/bin/env python3
# /// script
# requires-python = ">=3.8"
# ///
"""
desktopper - Generate .desktop files for Linux applications

A simple tool to create freedesktop.org compliant .desktop files
for AppImages and other executables.
"""

import argparse
import re
import stat
import subprocess
import sys
from pathlib import Path


def slugify(text: str) -> str:
    """Convert text to a valid filename slug."""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[-\s]+', '-', text)
    return text


def is_executable(path: Path) -> bool:
    """Check if a file exists and is executable."""
    if not path.exists():
        return False
    if not path.is_file():
        return False
    mode = path.stat().st_mode
    return bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))


def is_appimage(path: Path) -> bool:
    """Detect if file is likely an AppImage."""
    name_lower = path.name.lower()
    if name_lower.endswith('.appimage'):
        return True
    # Check for AppImage magic bytes (ELF + AI marker)
    try:
        with open(path, 'rb') as f:
            header = f.read(16)
            # AppImages are ELF files with specific markers
            if header[:4] == b'\x7fELF':
                # Seek to AppImage magic location
                f.seek(8)
                magic = f.read(2)
                if magic == b'AI':
                    return True
    except (IOError, OSError):
        pass
    return False


import shutil
import tempfile


def extract_appimage_icon(appimage_path: Path, target_name: str | None = None) -> str | None:
    """
    Extract icon from an AppImage file.

    Returns the path to the extracted icon, or None if extraction failed.
    The icon is saved next to the AppImage with a matching name.
    """
    if not is_appimage(appimage_path):
        return None

    appimage_path = appimage_path.resolve()
    target_dir = appimage_path.parent

    if target_name is None:
        target_name = appimage_path.stem
        # Clean up common suffixes
        for suffix in ['.appimage', '-appimage', '_appimage', '-x86_64', '-linux']:
            if target_name.lower().endswith(suffix):
                target_name = target_name[:-len(suffix)]

    # Create a temporary directory for extraction
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)

        # Extract the AppImage (only extract icon-related files for speed)
        try:
            result = subprocess.run(
                [str(appimage_path), "--appimage-extract", "*.png"],
                cwd=tmpdir,
                capture_output=True,
                timeout=30,
            )
            # Also try to extract svg icons
            subprocess.run(
                [str(appimage_path), "--appimage-extract", "*.svg"],
                cwd=tmpdir,
                capture_output=True,
                timeout=30,
            )
            # Extract .DirIcon (usually a symlink or the main icon)
            subprocess.run(
                [str(appimage_path), "--appimage-extract", ".DirIcon"],
                cwd=tmpdir,
                capture_output=True,
                timeout=30,
            )
            # Extract from usr/share/icons if present
            subprocess.run(
                [str(appimage_path), "--appimage-extract", "usr/share/icons/*"],
                cwd=tmpdir,
                capture_output=True,
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            return None

        squashfs_root = tmpdir_path / "squashfs-root"
        if not squashfs_root.exists():
            return None

        # Look for icons in order of preference
        icon_candidates: list[Path] = []

        # 1. .DirIcon (often the best choice)
        dir_icon = squashfs_root / ".DirIcon"
        if dir_icon.exists():
            # Resolve symlink if it is one
            if dir_icon.is_symlink():
                try:
                    resolved = (squashfs_root / dir_icon.readlink()).resolve()
                    if resolved.exists() and resolved.is_file():
                        icon_candidates.append(resolved)
                except (OSError, ValueError):
                    pass
            elif dir_icon.is_file():
                icon_candidates.append(dir_icon)

        # 2. PNG files in root (prefer larger ones, typically 256x256 or similar)
        icon_candidates.extend(sorted(
            squashfs_root.glob("*.png"),
            key=lambda p: p.stat().st_size,
            reverse=True
        ))

        # 3. SVG files in root
        icon_candidates.extend(squashfs_root.glob("*.svg"))

        # 4. Icons in usr/share/icons (prefer hicolor, larger sizes)
        icons_dir = squashfs_root / "usr" / "share" / "icons"
        if icons_dir.exists():
            # Look for hicolor theme first, then others
            for theme in ["hicolor", "*"]:
                for size in ["512x512", "256x256", "128x128", "scalable", "48x48"]:
                    pattern = f"{theme}/{size}/apps/*.png"
                    icon_candidates.extend(icons_dir.glob(pattern))
                    pattern = f"{theme}/{size}/apps/*.svg"
                    icon_candidates.extend(icons_dir.glob(pattern))

        # Find the first valid icon
        for candidate in icon_candidates:
            if candidate.exists() and candidate.is_file() and candidate.stat().st_size > 0:
                # Determine extension
                ext = candidate.suffix.lower()
                if ext not in [".png", ".svg"]:
                    ext = ".png"  # Default to png

                # Copy to target directory
                target_path = target_dir / f"{target_name}{ext}"

                # Don't overwrite existing icons
                if target_path.exists():
                    return str(target_path)

                try:
                    shutil.copy2(candidate, target_path)
                    return str(target_path)
                except OSError:
                    continue

    return None


def find_icon(exec_path: Path, app_name: str) -> str | None:
    """Look for common icon files near the executable."""
    directory = exec_path.parent
    base_name = exec_path.stem.lower()
    app_slug = slugify(app_name)

    # Common icon patterns to look for
    patterns = [
        f"{base_name}.png",
        f"{base_name}.svg",
        f"{base_name}.ico",
        f"{app_slug}.png",
        f"{app_slug}.svg",
        "icon.png",
        "icon.svg",
        "app.png",
        "logo.png",
    ]

    # Also check case-insensitive matches
    try:
        files_in_dir = {f.name.lower(): f.name for f in directory.iterdir() if f.is_file()}
    except OSError:
        return None

    for pattern in patterns:
        if pattern.lower() in files_in_dir:
            found = directory / files_in_dir[pattern.lower()]
            return str(found.resolve())

    return None


def prompt_input(prompt: str, default: str = "", required: bool = False) -> str:
    """Prompt user for input with optional default value."""
    if default:
        display_prompt = f"{prompt} [{default}]: "
    else:
        display_prompt = f"{prompt}: "

    while True:
        try:
            value = input(display_prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            sys.exit(1)

        if not value:
            if default:
                return default
            if required:
                print("This field is required.")
                continue
            return ""
        return value


def prompt_bool(prompt: str, default: bool = False) -> bool:
    """Prompt user for a yes/no answer."""
    default_str = "Y/n" if default else "y/N"
    while True:
        try:
            value = input(f"{prompt} [{default_str}]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            sys.exit(1)

        if not value:
            return default
        if value in ('y', 'yes'):
            return True
        if value in ('n', 'no'):
            return False
        print("Please enter 'y' or 'n'.")


def generate_desktop_content(
    exec_path: Path,
    name: str,
    icon: str | None = None,
    comment: str | None = None,
    categories: str = "Other",
    terminal: bool = False,
) -> str:
    """Generate the content of a .desktop file."""
    exec_abs = exec_path.resolve()
    work_dir = exec_abs.parent

    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={name}",
        f"Exec={exec_abs}",
        f"Path={work_dir}",
        f"Terminal={'true' if terminal else 'false'}",
        f"Categories={categories};",
    ]

    if icon:
        lines.append(f"Icon={icon}")

    if comment:
        lines.append(f"Comment={comment}")

    # Add common recommended fields
    lines.append("StartupNotify=true")

    return "\n".join(lines) + "\n"


def get_output_path(name: str, custom_output: str | None = None) -> Path:
    """Determine the output path for the .desktop file."""
    if custom_output:
        return Path(custom_output).expanduser().resolve()

    applications_dir = Path.home() / ".local" / "share" / "applications"
    applications_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{slugify(name)}.desktop"
    return applications_dir / filename


def update_desktop_database(quiet: bool = False) -> bool:
    """Run update-desktop-database if available."""
    applications_dir = Path.home() / ".local" / "share" / "applications"
    try:
        result = subprocess.run(
            ["update-desktop-database", str(applications_dir)],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            if not quiet:
                print("Desktop database updated.")
            return True
        return False
    except FileNotFoundError:
        # Command not available, silently skip
        return False


def get_applications_dir() -> Path:
    """Get the user applications directory."""
    return Path.home() / ".local" / "share" / "applications"


def list_desktop_files() -> list[dict]:
    """List all .desktop files in the user applications directory."""
    applications_dir = get_applications_dir()
    desktop_files = []

    if not applications_dir.exists():
        return desktop_files

    for desktop_file in sorted(applications_dir.glob("*.desktop")):
        info = parse_desktop_file(desktop_file)
        if info:
            desktop_files.append(info)

    return desktop_files


def parse_desktop_file(path: Path) -> dict | None:
    """Parse a .desktop file and return its key fields."""
    try:
        content = path.read_text()
    except OSError:
        return None

    info = {
        "path": path,
        "filename": path.name,
        "name": "",
        "exec": "",
        "icon": "",
        "comment": "",
        "categories": "",
        "terminal": False,
    }

    in_desktop_entry = False
    for line in content.splitlines():
        line = line.strip()

        if line == "[Desktop Entry]":
            in_desktop_entry = True
            continue
        elif line.startswith("[") and line.endswith("]"):
            in_desktop_entry = False
            continue

        if not in_desktop_entry or "=" not in line:
            continue

        key, _, value = line.partition("=")
        key = key.strip().lower()
        value = value.strip()

        if key == "name":
            info["name"] = value
        elif key == "exec":
            info["exec"] = value
        elif key == "icon":
            info["icon"] = value
        elif key == "comment":
            info["comment"] = value
        elif key == "categories":
            info["categories"] = value.rstrip(";")
        elif key == "terminal":
            info["terminal"] = value.lower() == "true"

    return info if info["name"] else None


def delete_desktop_file(name_or_path: str, quiet: bool = False) -> bool:
    """Delete a .desktop file by name or path."""
    applications_dir = get_applications_dir()

    # Check if it's a direct path
    path = Path(name_or_path).expanduser()
    if path.suffix == ".desktop" and path.exists():
        target = path
    else:
        # Try to find by name (slug)
        slug = slugify(name_or_path)
        target = applications_dir / f"{slug}.desktop"

        if not target.exists():
            # Try exact filename
            target = applications_dir / name_or_path
            if not target.suffix == ".desktop":
                target = applications_dir / f"{name_or_path}.desktop"

    if not target.exists():
        if not quiet:
            print(f"Desktop file not found: {name_or_path}", file=sys.stderr)
        return False

    try:
        target.unlink()
        if not quiet:
            print(f"Deleted: {target}")
        update_desktop_database(quiet=True)
        return True
    except OSError as e:
        if not quiet:
            print(f"Error deleting file: {e}", file=sys.stderr)
        return False


def interactive_mode(args: argparse.Namespace) -> argparse.Namespace:
    """Run interactive prompts for missing required values."""
    print("=== Desktopper - Desktop File Generator ===\n")

    # Executable path (required)
    if not args.exec:
        while True:
            exec_input = prompt_input("Path to executable", required=True)
            exec_path = Path(exec_input).expanduser().resolve()
            if not exec_path.exists():
                print(f"Error: File not found: {exec_path}")
                continue
            if not is_executable(exec_path):
                print(f"Warning: File may not be executable: {exec_path}")
                if not prompt_bool("Continue anyway?"):
                    continue
            args.exec = str(exec_path)
            break

    exec_path = Path(args.exec).expanduser().resolve()

    # Detect AppImage
    if is_appimage(exec_path):
        print(f"Detected AppImage: {exec_path.name}")

    # Application name
    default_name = exec_path.stem
    # Clean up common suffixes
    for suffix in ['.appimage', '-appimage', '_appimage', '-x86_64', '-linux']:
        if default_name.lower().endswith(suffix):
            default_name = default_name[:-len(suffix)]

    if not args.name:
        args.name = prompt_input("Application name", default=default_name)

    # Icon
    if not args.icon:
        found_icon = find_icon(exec_path, args.name)
        if found_icon:
            print(f"Found icon: {found_icon}")
            if prompt_bool("Use this icon?", default=True):
                args.icon = found_icon
            else:
                args.icon = prompt_input("Path to icon (leave empty for none)")
        else:
            args.icon = prompt_input("Path to icon (leave empty for none)")

    # Comment
    if not args.comment:
        args.comment = prompt_input("Description/comment (optional)")

    # Categories
    if not args.categories:
        print("Common categories: Game, Utility, Development, Graphics, AudioVideo, Network, Office")
        args.categories = prompt_input("Categories (comma-separated)", default="Other")

    # Terminal
    if args.terminal is None:
        args.terminal = prompt_bool("Run in terminal?", default=False)

    return args


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="desktopper",
        description="Generate .desktop files for Linux applications",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  desktopper -e ~/games/soh.appimage -n "Zelda OoT" -i ~/games/oot.png
  desktopper -e /opt/myapp/app --terminal
  desktopper  # Interactive mode
        """,
    )

    parser.add_argument(
        "-e", "--exec",
        metavar="PATH",
        help="Path to executable (required)",
    )
    parser.add_argument(
        "-n", "--name",
        metavar="NAME",
        help="Application name (default: filename without extension)",
    )
    parser.add_argument(
        "-i", "--icon",
        metavar="PATH",
        help="Path to icon file",
    )
    parser.add_argument(
        "-c", "--comment",
        metavar="TEXT",
        help="Application description",
    )
    parser.add_argument(
        "--categories",
        metavar="LIST",
        help="Comma-separated categories (default: Other)",
    )
    parser.add_argument(
        "--terminal",
        action="store_true",
        default=None,
        help="Run application in terminal",
    )
    parser.add_argument(
        "--no-terminal",
        action="store_false",
        dest="terminal",
        help="Don't run in terminal (default)",
    )
    parser.add_argument(
        "-o", "--output",
        metavar="PATH",
        help="Custom output path (default: ~/.local/share/applications/<name>.desktop)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview the .desktop file without saving",
    )
    parser.add_argument(
        "--no-update-db",
        action="store_true",
        help="Don't run update-desktop-database after creation",
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Minimal output",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="%(prog)s 1.0.0",
    )

    # Management commands
    parser.add_argument(
        "-l", "--list",
        action="store_true",
        help="List all desktop files in ~/.local/share/applications/",
    )
    parser.add_argument(
        "-d", "--delete",
        metavar="NAME",
        help="Delete a desktop file by name",
    )

    args = parser.parse_args()

    # Handle management commands first
    if args.list:
        desktop_files = list_desktop_files()
        if not desktop_files:
            print("No desktop files found in ~/.local/share/applications/")
            return 0

        print(f"Found {len(desktop_files)} desktop file(s):\n")
        for info in desktop_files:
            print(f"  {info['name']}")
            print(f"    File: {info['filename']}")
            if info['exec']:
                print(f"    Exec: {info['exec']}")
            if info['comment']:
                print(f"    Comment: {info['comment']}")
            print()
        return 0

    if args.delete:
        success = delete_desktop_file(args.delete, quiet=args.quiet)
        return 0 if success else 1

    # Determine if we need interactive mode
    is_interactive = sys.stdin.isatty() and not args.exec

    if is_interactive:
        args = interactive_mode(args)
    elif not args.exec:
        parser.error("the following argument is required: -e/--exec")

    # Resolve and validate executable path
    exec_path = Path(args.exec).expanduser().resolve()

    if not exec_path.exists():
        print(f"Error: Executable not found: {exec_path}", file=sys.stderr)
        return 1

    if not is_executable(exec_path):
        print(f"Warning: File may not be executable: {exec_path}", file=sys.stderr)

    # Set defaults
    if not args.name:
        args.name = exec_path.stem

    if not args.categories:
        args.categories = "Other"

    if args.terminal is None:
        args.terminal = False

    # Resolve icon path if provided
    icon = None
    if args.icon:
        icon_path = Path(args.icon).expanduser().resolve()
        if icon_path.exists():
            icon = str(icon_path)
        else:
            print(f"Warning: Icon not found: {icon_path}", file=sys.stderr)

    # Generate desktop file content
    content = generate_desktop_content(
        exec_path=exec_path,
        name=args.name,
        icon=icon,
        comment=args.comment,
        categories=args.categories,
        terminal=args.terminal,
    )

    # Dry run - just print and exit
    if args.dry_run:
        print("=== Preview (dry run) ===")
        print(content)
        return 0

    # Determine output path
    output_path = get_output_path(args.name, args.output)

    # Check for existing file
    if output_path.exists() and sys.stdin.isatty():
        if not args.quiet:
            print(f"File already exists: {output_path}")
        if not prompt_bool("Overwrite?", default=False):
            print("Aborted.")
            return 1

    # Write the file
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content)
        # Make it executable (some systems require this)
        output_path.chmod(output_path.stat().st_mode | stat.S_IXUSR)
    except OSError as e:
        print(f"Error writing file: {e}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"Created: {output_path}")

    # Update desktop database
    if not args.no_update_db:
        update_desktop_database(quiet=args.quiet)

    return 0


if __name__ == "__main__":
    sys.exit(main())
