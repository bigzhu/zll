from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from zll import (
    DEFAULT_PORT,
    HostEntry,
    add_connection,
    append_connection,
    connect_to_host,
    create_config_file,
    delete_connection,
    edit_connection,
    format_connections_table,
    get_default_config_path,
    import_from_ssh_config,
    interactive_menu,
    main,
    parse_ssh_config,
    read_connections,
    remove_connection,
    update_connection,
    validate_port,
    write_connections,
)
from zll.zll import display_width


class TestHostEntry:
    def test_valid_basic_and_defaults(self) -> None:
        entry = HostEntry(user="root", host="192.168.1.10")
        assert entry.port == DEFAULT_PORT
        assert entry.target == "root@192.168.1.10"
        assert not entry.has_extended_fields
        assert entry.build_ssh_command() == [
            "ssh",
            "-p",
            "22",
            "--",
            "root@192.168.1.10",
        ]

    def test_empty_port_defaults_to_22(self) -> None:
        entry = HostEntry.from_csv_row(["root", "10.0.0.1", "", "Web Server"])
        assert entry.port == 22
        assert entry.description == "Web Server"

    def test_short_row_two_columns(self) -> None:
        entry = HostEntry.from_csv_row(["admin", "db.local"])
        assert entry.user == "admin"
        assert entry.host == "db.local"
        assert entry.port == 22
        assert entry.description == ""

    @pytest.mark.parametrize("bad_port", ["0", "65536", "-1", "abc", True])
    def test_invalid_port_rejected(self, bad_port: str | int | bool) -> None:
        with pytest.raises(ValueError):
            validate_port(bad_port)

    @pytest.mark.parametrize(
        ("user", "host"),
        [
            ("", "example.com"),
            ("root", ""),
            ("root;rm", "bad host"),
            ("-oProxyCommand=id", "example.com"),
            ("root", "-oProxyCommand=id"),
        ],
    )
    def test_invalid_user_or_host_rejected(self, user: str, host: str) -> None:
        with pytest.raises(ValueError):
            HostEntry(user=user, host=host)

    def test_case_insensitive_matches(self) -> None:
        entry = HostEntry(
            user="Admin",
            host="Web-Prod.Example.com",
            port=2222,
            description="主力 Web 服务器",
        )
        assert entry.matches("web")
        assert entry.matches("WEB-PROD")
        assert entry.matches("admin@web")
        assert entry.matches("主力")
        assert not entry.matches("database")

    def test_extended_ssh_command(self) -> None:
        entry = HostEntry(
            user="ops",
            host="10.0.0.5",
            port=2200,
            description="Bastion target",
            identity_file="~/.ssh/id_prod",
            extra_args='-J jump@bastion.example.com -o "ServerAliveInterval 60"',
        )
        cmd = entry.build_ssh_command()
        assert cmd[:4] == ["ssh", "-p", "2200", "-i"]
        assert cmd[4].endswith("/.ssh/id_prod")
        assert cmd[5:] == [
            "-J",
            "jump@bastion.example.com",
            "-o",
            "ServerAliveInterval 60",
            "--",
            "ops@10.0.0.5",
        ]


class TestStorage:
    def test_default_config_path_env_override(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        custom = tmp_path / "custom.csv"
        monkeypatch.setenv("ZLL_CONFIG", str(custom))
        assert get_default_config_path() == custom

    def test_default_config_path_macos_compat(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ZLL_CONFIG", raising=False)
        path = get_default_config_path()
        assert path.name == "hosts.csv"
        if sys.platform == "darwin":
            assert path == Path.home() / "Library/Application Support/zll/hosts.csv"

    def test_create_read_write_roundtrip(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cfg = tmp_path / "nested" / "hosts.csv"
        create_config_file(cfg)
        assert cfg.exists()
        assert read_connections(cfg) == []

        # Write legacy 4-col format with empty port, blank line, and one bad row.
        cfg.write_text(
            "User,Host,Port,Description\n"
            "\n"
            "root,192.168.1.1,,Web Server\n"
            "badonlyonecol\n"
            "ops,192.168.1.2,2222,DB\n",
            encoding="utf-8-sig",
        )
        entries = read_connections(cfg)
        assert len(entries) == 2
        assert entries[0] == HostEntry("root", "192.168.1.1", 22, "Web Server")
        assert entries[1] == HostEntry("ops", "192.168.1.2", 2222, "DB")
        assert "skipping invalid row 4" in capsys.readouterr().err

    def test_write_keeps_4_cols_until_extended_used(self, tmp_path: Path) -> None:
        cfg = tmp_path / "hosts.csv"
        e1 = HostEntry("root", "10.0.0.1", 22, "Node 1")
        write_connections([e1], cfg)
        assert cfg.read_text(encoding="utf-8").splitlines()[0] == (
            "User,Host,Port,Description"
        )

        e2 = HostEntry("ops", "10.0.0.2", 2222, "Node 2", "~/.ssh/id_ed25519", "-A")
        append_connection(e2, cfg)
        lines = cfg.read_text(encoding="utf-8").splitlines()
        assert lines[0] == "User,Host,Port,Description,IdentityFile,ExtraArgs"
        assert len(read_connections(cfg)) == 2

    def test_update_and_remove_connection(self, tmp_path: Path) -> None:
        cfg = tmp_path / "hosts.csv"
        write_connections(
            [
                HostEntry("u1", "h1", 22, "first"),
                HostEntry("u2", "h2", 22, "second"),
            ],
            cfg,
        )
        update_connection(1, HostEntry("u2", "h2-new", 2200, "updated"), cfg)
        assert read_connections(cfg)[1].host == "h2-new"

        removed, remaining = remove_connection(0, cfg)
        assert removed.host == "h1"
        assert len(remaining) == 1
        assert remaining[0].host == "h2-new"

        with pytest.raises(IndexError):
            remove_connection(5, cfg)

    def test_parse_and_import_ssh_config(self, tmp_path: Path) -> None:
        ssh_cfg = tmp_path / "ssh_config"
        ssh_cfg.write_text(
            "# comment\n"
            "Host *\n"
            "    ServerAliveInterval 60\n"
            "\n"
            "Host prod-web\n"
            "    HostName 10.1.2.3\n"
            "    User deploy\n"
            "    Port 2222\n"
            "    IdentityFile ~/.ssh/id_prod\n"
            "    ProxyJump jump@bastion\n"
            "\n"
            "Host db-box\n"
            "    HostName=10.1.2.4\n"
            "    User=postgres\n",
            encoding="utf-8",
        )
        parsed = parse_ssh_config(ssh_cfg, default_user="fallback")
        assert len(parsed) == 2
        assert parsed[0] == HostEntry(
            user="deploy",
            host="10.1.2.3",
            port=2222,
            description="prod-web",
            identity_file="~/.ssh/id_prod",
            extra_args="-J jump@bastion",
        )
        assert parsed[1] == HostEntry(
            user="postgres", host="10.1.2.4", port=22, description="db-box"
        )

        hosts_csv = tmp_path / "hosts.csv"
        added, skipped = import_from_ssh_config(ssh_cfg, hosts_csv)
        assert (added, skipped) == (2, 0)
        # Re-importing skips duplicates
        added2, skipped2 = import_from_ssh_config(ssh_cfg, hosts_csv)
        assert (added2, skipped2) == (0, 2)


class TestTableAndConnect:
    def test_cjk_table_alignment(self) -> None:
        assert display_width("中文") == 4
        assert display_width("abc") == 3
        table = format_connections_table(
            [
                HostEntry("root", "10.0.0.1", 22, "中文测试"),
                HostEntry("admin", "10.0.0.2", 2222, "ASCII"),
            ]
        )
        lines = table.splitlines()
        assert len(lines) == 3
        assert "IdentityFile" not in lines[0]
        assert display_width(lines[1]) == display_width(lines[2])

    def test_connect_to_host_uses_subprocess_and_real_exit_code(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TERM", "xterm-256color")
        entry = HostEntry("root", "10.0.0.1", 2222, "Web")
        completed = MagicMock(returncode=255)
        with patch("zll.zll.subprocess.run", return_value=completed) as mock_run:
            rc = connect_to_host(entry)
        assert rc == 255
        args, kwargs = mock_run.call_args
        assert args[0] == ["ssh", "-p", "2222", "--", "root@10.0.0.1"]
        assert kwargs["env"]["TERM"] == "xterm-256color"
        assert "shell" not in kwargs

    def test_connect_to_host_term_override_and_missing_ssh(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TERM", raising=False)
        entry = HostEntry("root", "10.0.0.1")
        with patch(
            "zll.zll.subprocess.run", return_value=MagicMock(returncode=0)
        ) as mock_run:
            assert connect_to_host(entry, term="screen-256color") == 0
        assert mock_run.call_args.kwargs["env"]["TERM"] == "screen-256color"

        with patch("zll.zll.subprocess.run", side_effect=FileNotFoundError):
            assert connect_to_host(entry) == 127


class TestInteractiveAndCLI:
    def test_add_edit_delete_flows(self, tmp_path: Path) -> None:
        cfg = tmp_path / "hosts.csv"
        create_config_file(cfg)

        with patch(
            "builtins.input",
            side_effect=["alice", "app.example.com", "2222", "App Server", "", ""],
        ):
            assert add_connection(cfg) is True
        entries = read_connections(cfg)
        assert entries == [HostEntry("alice", "app.example.com", 2222, "App Server")]

        # Edit: keep username/host, change port, clear description with '-'
        with patch(
            "builtins.input",
            side_effect=["", "", "2200", "-", "~/.ssh/id_app", ""],
        ):
            assert edit_connection(0, entries, cfg) is True
        entries = read_connections(cfg)
        assert entries[0] == HostEntry(
            "alice", "app.example.com", 2200, "", "~/.ssh/id_app", ""
        )

        # Delete cancelled
        with patch("builtins.input", side_effect=["n"]):
            assert delete_connection(0, entries, cfg) is False
        assert len(read_connections(cfg)) == 1

        # Delete confirmed
        with patch("builtins.input", side_effect=["y"]):
            assert delete_connection(0, entries, cfg) is True
        assert read_connections(cfg) == []

    def test_filtered_delete_removes_correct_csv_row(self, tmp_path: Path) -> None:
        """Deleting item 0 in a filtered view must NOT delete CSV row 0."""
        cfg = tmp_path / "hosts.csv"
        write_connections(
            [
                HostEntry("root", "10.0.0.1", 22, "Alpha Core"),
                HostEntry("root", "10.0.0.2", 22, "Prod Web 1"),
                HostEntry("root", "10.0.0.3", 22, "Prod Web 2"),
            ],
            cfg,
        )
        # Filter by 'prod' -> view shows [0]=Prod Web 1, [1]=Prod Web 2
        # Delete view index 0 -> confirm 'y' -> quit 'q'
        with patch("builtins.input", side_effect=["prod", "d", "0", "y", "q"]):
            rc = interactive_menu(cfg)
        assert rc == 0
        remaining = read_connections(cfg)
        assert [e.description for e in remaining] == ["Alpha Core", "Prod Web 2"]

    def test_filtered_edit_and_reset_filter(self, tmp_path: Path) -> None:
        cfg = tmp_path / "hosts.csv"
        write_connections(
            [
                HostEntry("root", "10.0.0.1", 22, "Alpha"),
                HostEntry("root", "10.0.0.2", 22, "Beta One"),
                HostEntry("root", "10.0.0.3", 22, "Beta Two"),
            ],
            cfg,
        )
        # Filter 'beta' -> edit view index 1 (Beta Two) -> reset 'r' -> quit 'q'
        inputs = [
            "beta",
            "e",
            "1",
            "",
            "",
            "2222",
            "Beta Two Updated",
            "",
            "",
            "r",
            "q",
        ]
        with patch("builtins.input", side_effect=inputs):
            rc = interactive_menu(cfg)
        assert rc == 0
        entries = read_connections(cfg)
        assert entries[0].description == "Alpha"
        assert entries[1].description == "Beta One"
        assert entries[2].port == 2222
        assert entries[2].description == "Beta Two Updated"

    def test_interactive_eof_exits_cleanly(self, tmp_path: Path) -> None:
        cfg = tmp_path / "hosts.csv"
        create_config_file(cfg)
        with patch("builtins.input", side_effect=EOFError):
            assert interactive_menu(cfg) == 0

    def test_cli_direct_connect_list_and_import(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cfg = tmp_path / "hosts.csv"
        write_connections(
            [
                HostEntry("root", "10.0.0.1", 22, "Web Server"),
                HostEntry("admin", "10.0.0.2", 2222, "DB Server"),
            ],
            cfg,
        )

        # --list with filter
        assert main(["-c", str(cfg), "-l", "web"]) == 0
        out = capsys.readouterr().out
        assert "10.0.0.1" in out
        assert "10.0.0.2" not in out

        # Direct connect by keyword (case-insensitive)
        with patch(
            "zll.zll.subprocess.run", return_value=MagicMock(returncode=0)
        ) as mock_run:
            assert main(["-c", str(cfg), "WEB"]) == 0
        assert mock_run.call_args.args[0] == ["ssh", "-p", "22", "--", "root@10.0.0.1"]

        # Direct connect by index
        with patch(
            "zll.zll.subprocess.run", return_value=MagicMock(returncode=0)
        ) as mock_run:
            assert main(["-c", str(cfg), "1"]) == 0
        assert mock_run.call_args.args[0] == [
            "ssh",
            "-p",
            "2222",
            "--",
            "admin@10.0.0.2",
        ]

        # Non-existent query returns exit code 1
        assert main(["-c", str(cfg), "doesnotexist"]) == 1

        # --edit launches configured editor
        with (
            patch.dict("os.environ", {"EDITOR": "nano"}),
            patch(
                "zll.zll.subprocess.run", return_value=MagicMock(returncode=0)
            ) as mock_run,
        ):
            assert main(["-c", str(cfg), "-e"]) == 0
        assert mock_run.call_args.args[0] == ["nano", str(cfg)]

        # --import-ssh missing file returns 1
        assert main(["-c", str(cfg), "--import-ssh", str(tmp_path / "missing")]) == 1
        assert isinstance(
            subprocess.CompletedProcess([], 0), subprocess.CompletedProcess
        )
