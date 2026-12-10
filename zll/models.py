from __future__ import annotations

import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 22
BASE_CSV_HEADER = ("User", "Host", "Port", "Description")
EXTENDED_CSV_HEADER = (
    "User",
    "Host",
    "Port",
    "Description",
    "IdentityFile",
    "ExtraArgs",
)


def validate_port(port_value: str | int) -> int:
    """Parse and validate a TCP port number in 1..65535."""
    if isinstance(port_value, bool):
        raise ValueError("Port must be an integer between 1 and 65535")
    text = str(port_value).strip()
    if not text:
        return DEFAULT_PORT
    port = int(text)
    if not (1 <= port <= 65535):
        raise ValueError("Port must be between 1 and 65535")
    return port


def validate_host_field(value: str, field_name: str) -> str:
    """Validate username or hostname against empty values and option/shell hazards."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} is required")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError(f"{field_name} must not contain whitespace")
    if cleaned.startswith("-"):
        raise ValueError(f"{field_name} must not start with '-'")
    return cleaned


@dataclass(frozen=True)
class HostEntry:
    """Single SSH connection entry."""

    user: str
    host: str
    port: int = DEFAULT_PORT
    description: str = ""
    identity_file: str = ""
    extra_args: str = ""

    def __post_init__(self) -> None:
        user = validate_host_field(self.user, "Username")
        host = validate_host_field(self.host, "Hostname")
        port = validate_port(self.port)
        description = self.description.strip()
        identity_file = self.identity_file.strip()
        extra_args = self.extra_args.strip()
        if extra_args:
            # Validate shell-style quoting eagerly so malformed args fail early.
            shlex.split(extra_args)
        object.__setattr__(self, "user", user)
        object.__setattr__(self, "host", host)
        object.__setattr__(self, "port", port)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "identity_file", identity_file)
        object.__setattr__(self, "extra_args", extra_args)

    @property
    def has_extended_fields(self) -> bool:
        return bool(self.identity_file or self.extra_args)

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}"

    def label(self) -> str:
        base = f"{self.user}@{self.host}:{self.port}"
        if self.description:
            return f"{base} ({self.description})"
        return base

    def matches(self, query: str) -> bool:
        """Case-insensitive match against host, user, user@host, or description."""
        needle = query.strip().lower()
        if not needle:
            return True
        haystacks = (
            self.host.lower(),
            self.user.lower(),
            self.target.lower(),
            self.description.lower(),
        )
        return any(needle in value for value in haystacks)

    def build_ssh_command(self) -> list[str]:
        """Build an argv list for subprocess without shell interpolation."""
        cmd = ["ssh", "-p", str(self.port)]
        if self.identity_file:
            expanded = str(Path(self.identity_file).expanduser())
            cmd.extend(["-i", expanded])
        if self.extra_args:
            cmd.extend(shlex.split(self.extra_args))
        cmd.extend(["--", self.target])
        return cmd

    def to_csv_row(self, *, extended: bool = False) -> list[str]:
        row = [self.user, self.host, str(self.port), self.description]
        if extended:
            row.extend([self.identity_file, self.extra_args])
        return row

    @classmethod
    def from_csv_row(cls, row: Sequence[str]) -> HostEntry:
        """Create a HostEntry from a 2-to-6+ column CSV row."""
        if len(row) < 2:
            raise ValueError("Row must contain at least User and Host columns")
        user = row[0]
        host = row[1]
        raw_port = row[2] if len(row) > 2 else ""
        description = row[3] if len(row) > 3 else ""
        identity_file = row[4] if len(row) > 4 else ""
        extra_args = row[5] if len(row) > 5 else ""
        return cls(
            user=user,
            host=host,
            port=validate_port(raw_port),
            description=description,
            identity_file=identity_file,
            extra_args=extra_args,
        )
