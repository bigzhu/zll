from __future__ import annotations

import csv
import getpass
import os
import shlex
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from platformdirs import user_data_dir

from .models import (
    BASE_CSV_HEADER,
    DEFAULT_PORT,
    EXTENDED_CSV_HEADER,
    HostEntry,
    validate_port,
)

APP_NAME = "zll"
APP_AUTHOR = "bigzhu"
CONFIG_FILE_NAME = "hosts.csv"
CONFIG_ENV_VAR = "ZLL_CONFIG"


def get_default_config_path() -> Path:
    """Resolve the active hosts.csv path, honoring ZLL_CONFIG if set."""
    override = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    return Path(user_data_dir(APP_NAME, APP_AUTHOR)) / CONFIG_FILE_NAME


def create_config_file(config_path: Path | None = None) -> Path:
    """Ensure the CSV configuration file exists and return its path."""
    path = config_path or get_default_config_path()
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(BASE_CSV_HEADER)
    return path


def _is_header_row(row: Sequence[str]) -> bool:
    if len(row) < 2:
        return False
    return row[0].strip().lower() == "user" and row[1].strip().lower() in {
        "host",
        "hostname",
        "ip",
    }


def read_connections(config_path: Path | None = None) -> list[HostEntry]:
    """Read SSH connections from CSV, skipping blanks and warning on bad rows."""
    path = create_config_file(config_path)
    entries: list[HostEntry] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        for line_no, raw_row in enumerate(reader, start=1):
            if not raw_row or not any(cell.strip() for cell in raw_row):
                continue
            if line_no == 1 and _is_header_row(raw_row):
                continue
            try:
                entries.append(HostEntry.from_csv_row(raw_row))
            except ValueError as exc:
                print(
                    f"Warning: skipping invalid row {line_no} in {path}: {exc}",
                    file=sys.stderr,
                )
    return entries


def write_connections(
    entries: Sequence[HostEntry], config_path: Path | None = None
) -> Path:
    """Atomically write all HostEntry records to the CSV configuration file."""
    path = config_path or get_default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    use_extended = any(entry.has_extended_fields for entry in entries)
    header = EXTENDED_CSV_HEADER if use_extended else BASE_CSV_HEADER

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(header)
            for entry in entries:
                writer.writerow(entry.to_csv_row(extended=use_extended))
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return path


def append_connection(
    entry: HostEntry, config_path: Path | None = None
) -> list[HostEntry]:
    """Append a HostEntry to the configuration file and return the updated list."""
    path = config_path or get_default_config_path()
    entries = read_connections(path)
    entries.append(entry)
    write_connections(entries, path)
    return entries


def update_connection(
    index: int, entry: HostEntry, config_path: Path | None = None
) -> list[HostEntry]:
    """Replace the HostEntry at the given 0-based index and persist."""
    path = config_path or get_default_config_path()
    entries = read_connections(path)
    if not (0 <= index < len(entries)):
        raise IndexError(f"Connection index out of range: {index}")
    entries[index] = entry
    write_connections(entries, path)
    return entries


def remove_connection(
    index: int, config_path: Path | None = None
) -> tuple[HostEntry, list[HostEntry]]:
    """Remove the HostEntry at the 0-based index and return (removed, remaining)."""
    path = config_path or get_default_config_path()
    entries = read_connections(path)
    if not (0 <= index < len(entries)):
        raise IndexError(f"Connection index out of range: {index}")
    removed = entries.pop(index)
    write_connections(entries, path)
    return removed, entries


def _is_concrete_alias(pattern: str) -> bool:
    return bool(pattern) and not any(ch in pattern for ch in "*?!")


def parse_ssh_config(
    ssh_config_path: Path, default_user: str | None = None
) -> list[HostEntry]:
    """Parse concrete Host blocks from an OpenSSH config file."""
    if not ssh_config_path.exists():
        raise FileNotFoundError(f"SSH config not found: {ssh_config_path}")

    fallback_user = default_user or getpass.getuser()
    blocks: list[tuple[list[str], dict[str, str]]] = []
    current_aliases: list[str] = []
    current_opts: dict[str, str] = {}

    for raw_line in ssh_config_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # Handle both "Key Value" and "Key=Value" OpenSSH syntax.
        if "=" in line and (
            " " not in line.split("=", 1)[0] and "\t" not in line.split("=", 1)[0]
        ):
            key, value = line.split("=", 1)
            key = key.strip().lower()
            value = value.strip()
        else:
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            key, value = parts[0].lower(), parts[1].strip()

        if key == "host":
            if current_aliases:
                blocks.append((current_aliases, current_opts))
            current_aliases = [
                tok for tok in shlex.split(value) if _is_concrete_alias(tok)
            ]
            current_opts = {}
        elif current_aliases and key not in current_opts:
            # OpenSSH uses first-match-wins for options inside a Host block.
            current_opts[key] = value

    if current_aliases:
        blocks.append((current_aliases, current_opts))

    entries: list[HostEntry] = []
    for aliases, opts in blocks:
        hostname = opts.get("hostname", "").strip()
        user = opts.get("user", fallback_user).strip()
        raw_port = opts.get("port", str(DEFAULT_PORT)).strip()
        identity_file = opts.get("identityfile", "").strip().strip("\"'")
        proxy_jump = opts.get("proxyjump", "").strip()
        extra_args = f"-J {shlex.quote(proxy_jump)}" if proxy_jump else ""

        for alias in aliases:
            target_host = hostname or alias
            description = alias if hostname and alias != hostname else ""
            try:
                entry = HostEntry(
                    user=user,
                    host=target_host,
                    port=validate_port(raw_port),
                    description=description,
                    identity_file=identity_file,
                    extra_args=extra_args,
                )
            except ValueError:
                continue
            entries.append(entry)
    return entries


def import_from_ssh_config(
    ssh_config_path: Path, config_path: Path | None = None
) -> tuple[int, int]:
    """Import non-duplicate hosts from an OpenSSH config file.

    Returns:
        Tuple of (added_count, skipped_count)
    """
    path = config_path or get_default_config_path()
    existing = read_connections(path)
    existing_keys = {(e.user, e.host, e.port) for e in existing}

    candidates = parse_ssh_config(ssh_config_path)
    added = 0
    skipped = 0
    for candidate in candidates:
        key = (candidate.user, candidate.host, candidate.port)
        if key in existing_keys:
            skipped += 1
            continue
        existing.append(candidate)
        existing_keys.add(key)
        added += 1

    if added:
        write_connections(existing, path)
    return added, skipped
