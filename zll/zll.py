#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import unicodedata
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .models import DEFAULT_PORT, HostEntry, validate_host_field, validate_port
from .storage import (
    append_connection,
    create_config_file,
    get_default_config_path,
    import_from_ssh_config,
    read_connections,
    remove_connection,
    update_connection,
)

TERM_ENV_VAR = "ZLL_TERM"


def get_version() -> str:
    """Return the installed package version."""
    try:
        return version("zll")
    except PackageNotFoundError:
        return "0.3.0"


def display_width(text: str) -> int:
    """Calculate terminal display width accounting for East Asian wide characters."""
    width = 0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
    return width


def pad_display(text: str, target_width: int) -> str:
    """Right-pad text to target terminal display width."""
    padding = max(0, target_width - display_width(text))
    return f"{text}{' ' * padding}"


def format_connections_table(entries: Sequence[HostEntry]) -> str:
    """Render HostEntry records as an aligned table with 0-based row numbers."""
    show_identity = any(entry.identity_file for entry in entries)
    show_extra = any(entry.extra_args for entry in entries)

    headers = ["Number", "User", "Host", "Port", "Description"]
    if show_identity:
        headers.append("IdentityFile")
    if show_extra:
        headers.append("ExtraArgs")

    rows: list[list[str]] = []
    for idx, entry in enumerate(entries):
        row = [str(idx), entry.user, entry.host, str(entry.port), entry.description]
        if show_identity:
            row.append(entry.identity_file)
        if show_extra:
            row.append(entry.extra_args)
        rows.append(row)

    all_rows = [headers, *rows]
    col_widths = [
        max(display_width(row[col]) for row in all_rows) for col in range(len(headers))
    ]
    lines = [
        "    ".join(pad_display(cell, col_widths[col]) for col, cell in enumerate(row))
        for row in all_rows
    ]
    return "\n".join(lines)


def display_connections_table(entries: Sequence[HostEntry]) -> None:
    """Print the formatted SSH connections table."""
    if not entries:
        print("No SSH connections configured yet. Press 'a' to add one.")
        return
    print(format_connections_table(entries))


def connect_to_host(entry: HostEntry, *, term: str | None = None) -> int:
    """Connect to an SSH server using subprocess without shell interpolation."""
    cmd = entry.build_ssh_command()
    env = os.environ.copy()
    configured_term = term or os.environ.get(TERM_ENV_VAR, "").strip()
    if configured_term:
        env["TERM"] = configured_term
    elif not env.get("TERM"):
        env["TERM"] = "xterm-256color"

    print(f"SSH connecting to {entry.label()} ...")
    try:
        result = subprocess.run(cmd, env=env, check=False)
    except FileNotFoundError:
        print("Error: 'ssh' executable not found in PATH.", file=sys.stderr)
        return 127
    except KeyboardInterrupt:
        print("\nSSH session interrupted.")
        return 130

    if result.returncode != 0:
        print(f"SSH exited with code {result.returncode}", file=sys.stderr)
    return result.returncode


def _prompt_optional_port(prompt: str, default_port: int) -> int:
    raw = input(prompt).strip()
    if not raw:
        return default_port
    try:
        return validate_port(raw)
    except ValueError:
        print(f"Invalid port number, using {default_port}")
        return default_port


def add_connection(config_path: Path | None = None) -> bool:
    """Interactively prompt for and append a new SSH connection."""
    path = config_path or get_default_config_path()
    try:
        username = validate_host_field(input("Input username: "), "Username")
        hostname = validate_host_field(input("Input IP or hostname: "), "Hostname")
        port = _prompt_optional_port(
            f"Input port (default {DEFAULT_PORT}): ", DEFAULT_PORT
        )
        description = input("Input description (optional): ").strip()
        identity_file = input("Input identity file path (optional): ").strip()
        extra_args = input("Input extra ssh args, e.g. -J bastion (optional): ").strip()

        entry = HostEntry(
            user=username,
            host=hostname,
            port=port,
            description=description,
            identity_file=identity_file,
            extra_args=extra_args,
        )
        append_connection(entry, path)
        print(f"Added: {entry.label()}")
        return True
    except (KeyboardInterrupt, EOFError):
        print("\nOperation cancelled.")
        return False
    except ValueError as exc:
        print(f"Error adding new host: {exc}")
        return False


def _prompt_edit_field(label: str, current: str, *, clearable: bool = False) -> str:
    hint = f"current: {current}" if current else "empty"
    clear_note = ", '-' to clear" if clearable and current else ""
    raw = input(f"{label} [{hint}{clear_note}]: ").strip()
    if not raw:
        return current
    if clearable and raw == "-":
        return ""
    return raw


def edit_connection(
    index: int, entries: Sequence[HostEntry], config_path: Path | None = None
) -> bool:
    """Interactively edit an existing connection at its real CSV index."""
    if not (0 <= index < len(entries)):
        print(f"Invalid number for edit: {index}")
        return False

    path = config_path or get_default_config_path()
    current = entries[index]
    print(f"Editing {current.label()} (press Enter to keep current value)")
    try:
        username = _prompt_edit_field("Username", current.user)
        hostname = _prompt_edit_field("IP or hostname", current.host)
        raw_port = _prompt_edit_field("Port", str(current.port))
        description = _prompt_edit_field(
            "Description", current.description, clearable=True
        )
        identity_file = _prompt_edit_field(
            "Identity file", current.identity_file, clearable=True
        )
        extra_args = _prompt_edit_field(
            "Extra ssh args", current.extra_args, clearable=True
        )

        updated = HostEntry(
            user=username,
            host=hostname,
            port=validate_port(raw_port),
            description=description,
            identity_file=identity_file,
            extra_args=extra_args,
        )
        update_connection(index, updated, path)
        print(f"Updated: {updated.label()}")
        return True
    except (KeyboardInterrupt, EOFError):
        print("\nEdit cancelled.")
        return False
    except ValueError as exc:
        print(f"Error updating host: {exc}")
        return False


def delete_connection(
    index: int,
    entries: Sequence[HostEntry],
    config_path: Path | None = None,
    *,
    confirm: bool = True,
) -> bool:
    """Delete a connection by its real CSV index, with optional confirmation."""
    if not (0 <= index < len(entries)):
        print(f"Invalid number for deletion: {index}")
        return False

    target = entries[index]
    if confirm:
        try:
            answer = input(f"Delete {target.label()}? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\nDeletion cancelled.")
            return False
        if answer not in {"y", "yes"}:
            print("Deletion cancelled.")
            return False

    path = config_path or get_default_config_path()
    removed, _ = remove_connection(index, path)
    print(f"Deleted: {removed.label()}")
    return True


def open_in_editor(config_path: Path) -> int:
    """Open hosts.csv in the user's preferred editor."""
    create_config_file(config_path)
    editor_cmd = (
        os.environ.get("VISUAL", "").strip()
        or os.environ.get("EDITOR", "").strip()
        or "vi"
    )
    cmd = [*shlex.split(editor_cmd), str(config_path)]
    try:
        result = subprocess.run(cmd, check=False)
        return result.returncode
    except FileNotFoundError:
        print(f"Error: editor '{editor_cmd}' not found.", file=sys.stderr)
        return 127


def _resolve_view_index(raw_index: str, view_indices: Sequence[int]) -> int | None:
    try:
        display_idx = int(raw_index.strip())
    except ValueError:
        return None
    if 0 <= display_idx < len(view_indices):
        return view_indices[display_idx]
    return None


def interactive_menu(
    config_path: Path | None = None,
    *,
    initial_query: str | None = None,
    term: str | None = None,
) -> int:
    """Run the interactive SSH connection manager menu loop."""
    path = create_config_file(config_path)
    entries = read_connections(path)
    active_queries: list[str] = (
        [initial_query.strip()] if initial_query and initial_query.strip() else []
    )

    print(f"Using SSH connection info file: {path}")

    while True:
        if active_queries:
            view_indices = [
                i
                for i, entry in enumerate(entries)
                if all(entry.matches(q) for q in active_queries)
            ]
        else:
            view_indices = list(range(len(entries)))

        view_entries = [entries[i] for i in view_indices]
        display_connections_table(view_entries)

        actions = "q to quit, a to add, e to edit, d to delete"
        if active_queries:
            actions += ", r to reset filter"

        try:
            raw_input = input(f"Input number or keyword ({actions}): ").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            return 0

        if not raw_input:
            continue

        lower_input = raw_input.lower()
        if lower_input == "q":
            return 0
        if lower_input == "r" and active_queries:
            active_queries.clear()
            continue
        if lower_input == "a":
            if add_connection(path):
                entries = read_connections(path)
                active_queries.clear()
            continue
        if lower_input == "e":
            if not view_indices:
                print("No connections available to edit.")
                continue
            try:
                idx_input = input("Input number to edit: ")
            except (KeyboardInterrupt, EOFError):
                print("\nEdit cancelled.")
                continue
            real_index = _resolve_view_index(idx_input, view_indices)
            if real_index is None:
                print(f"Invalid number for edit: {idx_input.strip()}")
                continue
            if edit_connection(real_index, entries, path):
                entries = read_connections(path)
            continue
        if lower_input == "d":
            if not view_indices:
                print("No connections available to delete.")
                continue
            try:
                idx_input = input("Input number to delete: ")
            except (KeyboardInterrupt, EOFError):
                print("\nDeletion cancelled.")
                continue
            real_index = _resolve_view_index(idx_input, view_indices)
            if real_index is None:
                print(f"Invalid number for deletion: {idx_input.strip()}")
                continue
            if delete_connection(real_index, entries, path):
                entries = read_connections(path)
                if active_queries and not any(
                    all(e.matches(q) for q in active_queries) for e in entries
                ):
                    active_queries.clear()
            continue

        real_index = _resolve_view_index(raw_input, view_indices)
        if real_index is not None:
            return connect_to_host(entries[real_index], term=term)

        matching_indices = [
            idx for idx in view_indices if entries[idx].matches(raw_input)
        ]
        if not matching_indices:
            print(f"Can't find any matching connections for '{raw_input}'.")
        elif len(matching_indices) == 1:
            return connect_to_host(entries[matching_indices[0]], term=term)
        else:
            print(
                f"Found {len(matching_indices)} matches for "
                f"'{raw_input}', please select again!"
            )
            active_queries.append(raw_input)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="zll",
        description="Simple SSH connection manager (key-based auth only).",
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="Row number or search keyword to connect directly.",
    )
    parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="List saved SSH connections and exit.",
    )
    parser.add_argument(
        "-a",
        "--add",
        action="store_true",
        help="Interactively add a new SSH connection and exit.",
    )
    parser.add_argument(
        "-e",
        "--edit",
        action="store_true",
        help="Open hosts.csv in $VISUAL / $EDITOR and exit.",
    )
    parser.add_argument(
        "--import-ssh",
        nargs="?",
        const="~/.ssh/config",
        metavar="PATH",
        help="Import hosts from an OpenSSH config file (default: ~/.ssh/config).",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help="Path to hosts.csv (overrides default and ZLL_CONFIG).",
    )
    parser.add_argument(
        "--term",
        default=None,
        help="Override TERM passed to ssh (also configurable via ZLL_TERM).",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Main entry point for the zll CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    config_path = args.config.expanduser() if args.config else get_default_config_path()
    create_config_file(config_path)

    if args.edit:
        return open_in_editor(config_path)

    if args.import_ssh is not None:
        ssh_path = Path(args.import_ssh).expanduser()
        try:
            added, skipped = import_from_ssh_config(ssh_path, config_path)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"Imported {added} host(s) from {ssh_path} ({skipped} skipped).")
        return 0

    if args.add:
        return 0 if add_connection(config_path) else 1

    if args.list:
        entries = read_connections(config_path)
        if args.target:
            entries = [e for e in entries if e.matches(args.target)]
        display_connections_table(entries)
        return 0

    if args.target is not None:
        entries = read_connections(config_path)
        query = args.target.strip()
        try:
            idx = int(query)
        except ValueError:
            idx = -1
        if 0 <= idx < len(entries):
            return connect_to_host(entries[idx], term=args.term)

        matches = [e for e in entries if e.matches(query)]
        if not matches:
            print(
                f"Can't find any matching connections for '{query}'.", file=sys.stderr
            )
            return 1
        if len(matches) == 1:
            return connect_to_host(matches[0], term=args.term)
        return interactive_menu(config_path, initial_query=query, term=args.term)

    return interactive_menu(config_path, term=args.term)


def cli() -> None:
    """Console script entry point returning process exit code."""
    raise SystemExit(main())


if __name__ == "__main__":
    cli()
