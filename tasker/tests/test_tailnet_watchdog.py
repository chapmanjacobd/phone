#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the Tailscale and sshd watchdog."""

from __future__ import annotations

from pathlib import Path

import pytest
from _support import load_script

tnw = load_script("tailnet_watchdog", "tailnet_watchdog.py")


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(tnw)
    assert failures == 0


def test_default_tailnet_ip_reads_the_tracked_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TAILNET_IP", raising=False)
    tracked = Path(__file__).parents[1] / "tailnet-ip"

    assert tnw.default_tailnet_ip() == tracked.read_text(encoding="utf-8").strip()


def test_default_tailnet_ip_accepts_an_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAILNET_IP", "100.64.0.2")

    assert tnw.default_tailnet_ip() == "100.64.0.2"


def test_tailnet_up_reads_the_tailscale_address() -> None:
    text = (
        "tun0: flags=4305<UP,POINTOPOINT,RUNNING,NOARP,MULTICAST>  mtu 1280\n"
        "        inet 100.64.0.1  netmask 255.255.255.255  destination 100.64.0.1\n"
    )

    assert tnw.tailnet_up("100.64.0.1", text)
    assert not tnw.tailnet_up("100.64.0.2", text)
    assert not tnw.tailnet_up("100.64.0.1", "        inet 100.64.0.10  netmask 255.255.255.0")


def test_tailnet_up_reads_an_ipv6_address() -> None:
    text = "tun0:\n        inet6 fd7a:115c:a1e0::1  prefixlen 64  scopeid 0x0\n"

    assert tnw.tailnet_up("fd7a:115c:a1e0::1", text)
    assert not tnw.tailnet_up("fd7a:115c:a1e0::10", text)
    assert not tnw.tailnet_up("100.64.0.1", text)


def test_default_tailnet_ip_rejects_a_non_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAILNET_IP", "not-an-address")

    with pytest.raises(SystemExit, match="not an IP address"):
        tnw.default_tailnet_ip()


def test_restart_sshd_refuses_to_run_outside_android(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tnw, "android_shell_available", lambda: False)

    ok, message = tnw.restart_sshd("100.64.0.1", 8022, wait=1.0)

    assert not ok
    assert "outside Android" in message


def test_port_open_closes_the_probe_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = False

    class Connection:
        def close(self) -> None:
            nonlocal closed
            closed = True

    def fake_connect(address: tuple[str, int], timeout: float) -> Connection:
        assert address == ("100.64.0.1", 8022)
        return Connection()

    monkeypatch.setattr(tnw.socket, "create_connection", fake_connect)

    assert tnw.port_open("100.64.0.1", 8022, timeout=2.0)
    assert closed


def test_port_open_is_false_when_the_connection_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_connect(address: tuple[str, int], timeout: float) -> None:
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(tnw.socket, "create_connection", fake_connect)

    assert not tnw.port_open("100.64.0.1", 8022, timeout=2.0)


def test_connect_tailscale_uses_the_exported_receiver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_run(
        command: list[str], **kwargs: object
    ) -> tnw.subprocess.CompletedProcess[str]:
        calls.append(command)
        return tnw.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(tnw.subprocess, "run", fake_run)
    monkeypatch.setattr(tnw, "_binary", lambda name, fallback: name)

    ok, message = tnw.connect_tailscale()

    assert ok
    assert message == ""
    assert calls == [
        [
            "am",
            "broadcast",
            "-a",
            "com.tailscale.ipn.CONNECT_VPN",
            "-n",
            "com.tailscale.ipn/com.tailscale.ipn.IPNReceiver",
        ]
    ]


def test_sshd_pids_ignores_session_processes(tmp_path: Path) -> None:
    listener = tmp_path / "42"
    listener.mkdir()
    (listener / "cmdline").write_bytes(b"/usr/bin/sshd\x00-D\x00-e\x00")
    session = tmp_path / "43"
    session.mkdir()
    (session / "cmdline").write_bytes(b"/usr/libexec/sshd-session\x00-D\x00")
    unrelated = tmp_path / "44"
    unrelated.mkdir()
    (unrelated / "cmdline").write_bytes(b"/usr/bin/fish\x00")

    assert tnw.sshd_pids(tmp_path) == [42]


def test_restart_sshd_kills_only_the_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(tnw, "android_shell_available", lambda: True)
    monkeypatch.setattr(tnw, "sshd_pids", lambda: [42])
    monkeypatch.setattr(tnw.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(tnw, "wait_for_port", lambda *args, **kwargs: True)

    ok, message = tnw.restart_sshd("100.64.0.1", 8022, wait=1.0)

    assert ok
    assert message == ""
    assert killed == [(42, tnw.signal.SIGTERM)]


def test_check_reports_ok_when_both_are_healthy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: "inet 100.64.0.1")
    monkeypatch.setattr(tnw, "port_open", lambda *args, **kwargs: True)

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1"]) == 0

    assert capsys.readouterr().out == "ok|tailscale up|sshd listening\n"


def test_check_reconnects_tailscale_then_checks_sshd(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    states = iter(["no tailscale", "inet 100.64.0.1", "inet 100.64.0.1"])
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: next(states))
    monkeypatch.setattr(tnw, "connect_tailscale", lambda: (True, ""))
    monkeypatch.setattr(tnw, "wait_for_tailnet", lambda *args, **kwargs: True)
    monkeypatch.setattr(tnw, "port_open", lambda *args, **kwargs: False)
    monkeypatch.setattr(tnw, "restart_sshd", lambda *args, **kwargs: (True, ""))

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "reconnect|tailscale|com.tailscale.ipn.CONNECT_VPN",
        "restart|sshd|100.64.0.1:8022",
    ]


def test_check_reports_a_failed_tailscale_reconnect(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: "no tailscale")
    monkeypatch.setattr(tnw, "connect_tailscale", lambda: (True, ""))
    monkeypatch.setattr(tnw, "wait_for_tailnet", lambda *args, **kwargs: False)

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1"]) == 1

    assert capsys.readouterr().out.startswith("error|tailscale|")


def test_check_restarts_sshd_when_the_tailnet_is_up(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: "inet 100.64.0.1")
    monkeypatch.setattr(tnw, "port_open", lambda *args, **kwargs: False)
    monkeypatch.setattr(tnw, "restart_sshd", lambda *args, **kwargs: (True, ""))

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1"]) == 0

    assert capsys.readouterr().out == "restart|sshd|100.64.0.1:8022\n"


def test_check_reports_a_failed_sshd_restart(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: "inet 100.64.0.1")
    monkeypatch.setattr(tnw, "port_open", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        tnw, "restart_sshd", lambda *args, **kwargs: (False, "still down")
    )

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1"]) == 1

    assert capsys.readouterr().out == "error|sshd|still down\n"


def test_dry_run_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(tnw, "ifconfig_text", lambda: "no tailscale")
    monkeypatch.setattr(
        tnw, "connect_tailscale", lambda: calls.append("connect") or (True, "")
    )

    assert tnw.main(["check", "--tailnet-ip", "100.64.0.1", "--dry-run"]) == 0

    assert calls == []
    assert capsys.readouterr().out.startswith("would-reconnect|tailscale|")
