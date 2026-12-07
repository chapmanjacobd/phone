#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for the Tasker config tracker."""

from __future__ import annotations

import argparse
import re
import shlex
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from _support import load_script
from hypothesis import given
from hypothesis import strategies as st

_REPO = Path(__file__).parents[2]
_TRACKED = _REPO / "tasker" / "tasker.xml"
_FISH_FUNCTIONS = _REPO / ".config" / "fish" / "functions"
_BIN = _REPO / "bin"
_SHORTCUTS_PREFIX = "/data/data/com.termux/files/home/.shortcuts/"
# Commands provided by the OS rather than this repository. Abbreviations are
# deliberately not accepted here because `fish -c` does not expand them.
_EXTERNAL_COMMANDS = {"open", "pkill"}
tc = load_script("tasker_config", "tasker.py")


def _tracked_root() -> ET.Element:
    return ET.parse(_TRACKED).getroot()


def _by_name(root: ET.Element, tag: str) -> dict[str, ET.Element]:
    return {element.findtext("nme"): element for element in root.findall(tag)}


def _named(root: ET.Element, tag: str, name: str) -> ET.Element:
    return next(
        element
        for element in root.findall(tag)
        if element.findtext("nme") == name
    )


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(tc)
    assert failures == 0


def test_default_secrets_path_is_next_to_backup() -> None:
    assert tc.default_secrets_path().parent == tc.default_tracked_path().parent
    assert tc.default_secrets_path().name == "secrets.json"


def test_redact_is_stable_and_deduplicates() -> None:
    text = "AA:BB:CC:DD:EE:FF and AA:BB:CC:DD:EE:FF and 11:22:33:44:55:66"
    once, values = tc.redact(text, {})
    twice, values_again = tc.redact(once, values)

    assert once == "{{BT_MAC_1}} and {{BT_MAC_1}} and {{BT_MAC_2}}"
    assert values == {
        "{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF",
        "{{BT_MAC_2}}": "11:22:33:44:55:66",
    }
    assert twice == once
    assert values_again == values


def test_render_round_trips() -> None:
    raw = "MAC AA:BB:CC:DD:EE:FF IP 192.168.1.50 mail me@example.com"
    sanitized, values = tc.redact(raw, {})
    assert "AA:BB:CC:DD:EE:FF" not in sanitized
    assert "192.168.1.50" not in sanitized
    assert "me@example.com" not in sanitized
    assert tc.render(sanitized, values) == raw


def test_render_reports_missing_tokens() -> None:
    with pytest.raises(tc.MissingSecretsError, match=r"\{\{BT_MAC_9\}\}"):
        tc.render("{{BT_MAC_9}}", {})


def test_main_reports_missing_tokens_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n'
        '<Task sr="task1"><nme>{{BT_MAC_1}}</nme></Task>\n'
        "</TaskerData>\n",
        encoding="utf-8",
    )

    result = tc.main(
        [
            "--secrets",
            str(tmp_path / "missing.json"),
            "--tracked",
            str(tracked),
            "render",
            str(tracked),
            "-o",
            str(tmp_path / "out.xml"),
        ]
    )

    assert result == 2
    assert "missing values for" in capsys.readouterr().err


def test_save_secrets_is_private_and_versioned(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"

    tc.save_secrets(path, {"{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF"})

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert tc.load_secrets(path) == {"{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF"}
    assert [item.name for item in tmp_path.iterdir()] == ["secrets.json"]


def test_save_secrets_does_not_restrict_the_repository_directory(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "repo"
    directory.mkdir(mode=0o755)

    tc.save_secrets(directory / "secrets.json", {})

    assert stat.S_IMODE(directory.stat().st_mode) == 0o755


def test_load_secrets_rejects_unversioned_files(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    path.write_text('{"values": {}}', encoding="utf-8")

    with pytest.raises(ValueError, match="version"):
        tc.load_secrets(path)


def test_pull_backup_skips_the_shared_cleanup_without_its_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(tc, "pull", lambda *_args, **_kwargs: "raw")
    monkeypatch.setattr(
        tc, "remove_remote", lambda _phone, remote, **_kwargs: calls.append(remote)
    )

    args = argparse.Namespace(
        secrets=tmp_path / "missing.json",
        phone="phone",
        remote="/data/data/com.termux/files/home/.local/state/tasker/backup.xml",
        transport="ssh",
        adb_serial=None,
        keep_backup=False,
    )

    assert tc.pull_backup(args) == "raw"
    assert calls == [args.remote]


def test_render_can_allow_missing_tokens() -> None:
    assert tc.render("{{BT_MAC_9}}", {}, allow_missing=True) == "{{BT_MAC_9}}"


def test_redact_drops_runtime_variables() -> None:
    raw = (
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n'
        '\t<Task sr="task1">\n'
        "\t\t<nme>Morning Restore</nme>\n"
        "\t</Task>\n"
        '\t<Variable sr="vars0">\n'
        "\t\t<n>%MORNING_DATE</n>\n"
        "\t\t<v>11-29-26</v>\n"
        "\t</Variable>\n"
        '\t<Setting sr="prefs0">\n'
        "\t\t<n>lang</n>\n"
        "\t\t<t>s</t>\n"
        "\t\t<v>en</v>\n"
        "\t</Setting>\n"
        "</TaskerData>\n"
    )

    sanitized, values = tc.redact(raw, {})

    assert sanitized == (
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n'
        '\t<Task sr="task1">\n'
        "\t\t<nme>Morning Restore</nme>\n"
        "\t</Task>\n"
        "</TaskerData>\n"
    )
    assert values == {}


def test_diff_ignores_runtime_variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n'
        '\t<Task sr="task1">\n'
        "\t\t<nme>Morning Restore</nme>\n"
        "\t</Task>\n"
        "</TaskerData>\n",
        encoding="utf-8",
    )
    raw_backup = tracked.read_text(encoding="utf-8").replace(
        "</TaskerData>\n",
        '\t<Variable sr="vars0">\n'
        "\t\t<n>%MORNING_DATE</n>\n"
        "\t\t<v>11-30-26</v>\n"
        "\t</Variable>\n"
        "</TaskerData>\n",
    )
    monkeypatch.setattr(tc, "fresh_pull", lambda args: raw_backup)

    args = argparse.Namespace(
        secrets=tmp_path / "secrets.json",
        tracked=tracked,
        phone="phone",
        remote="/data/data/com.termux/files/home/.local/state/tasker/backup.xml",
    )

    assert tc.cmd_diff(args) == 0


def test_assert_clean_rejects_mac() -> None:
    with pytest.raises(SystemExit):
        tc.assert_clean("still here: AA:BB:CC:DD:EE:FF")


def test_assert_clean_rejects_email() -> None:
    with pytest.raises(SystemExit):
        tc.assert_clean("contact me@example.com")


def test_uuid_is_redacted() -> None:
    raw = "project e90371b6-e665-41ff-b43b-a90e685de88a"
    sanitized, values = tc.redact(raw, {})

    assert "e90371b6-e665-41ff-b43b-a90e685de88a" not in sanitized
    assert tc.render(sanitized, values) == raw


def test_url_password_and_auth_header_are_redacted() -> None:
    raw = "https://user:hunter2@example.com/path\nAuthorization: Bearer abc.def.ghi\n"
    sanitized, values = tc.redact(raw, {})

    assert "hunter2" not in sanitized
    assert "abc.def.ghi" not in sanitized
    assert tc.render(sanitized, values) == raw


def test_tracked_profiles_are_enabled() -> None:
    root = _tracked_root()
    disabled = [
        profile.findtext("nme")
        for profile in root.findall("Profile")
        if profile.findtext("limit") == "true"
    ]

    assert disabled == []


def test_project_xml_contains_all_profiles_and_tasks() -> None:
    backup = """<TaskerData sr="" dvi="1" tv="6.6.20">
\t<Profile sr="prof1" ve="2"><id>1</id><nme>P</nme><mid0>10</mid0></Profile>
\t<Task sr="task10"><id>10</id><nme>T</nme><Action sr="act0" ve="7"><code>548</code></Action></Task>
\t<Project sr="proj0" ve="2"><name>Base</name><pids>1</pids><tids>10</tids></Project>
</TaskerData>"""

    root = ET.fromstring(tc.project_xml(backup, "Phone"))

    assert root.tag == "TaskerData"
    assert [p.findtext("nme") for p in root.findall("Profile")] == ["P"]
    assert [t.findtext("nme") for t in root.findall("Task")] == ["T"]
    project = root.find("Project")
    assert project is not None
    assert project.get("sr") == "proj0"
    assert project.findtext("name") == "Phone"
    assert project.findtext("pids") == "1"
    assert project.findtext("tids") == "10"


@given(
    st.lists(
        st.tuples(
            st.lists(
                st.integers(min_value=0, max_value=255),
                min_size=6,
                max_size=6,
            ),
            st.lists(
                st.integers(min_value=0, max_value=255),
                min_size=6,
                max_size=6,
            ),
        ),
        min_size=1,
        max_size=5,
    )
)
def test_redact_round_trips_generated_macs(
    pairs: list[tuple[list[int], list[int]]],
) -> None:
    macs = [":".join(f"{octet:02X}" for octet in mac) for pair in pairs for mac in pair]
    raw = "\n".join(macs)
    sanitized, values = tc.redact(raw, {})

    assert not tc.findings(sanitized)
    assert tc.render(sanitized, values) == raw


def _termux_actions() -> list[tuple[str, str, str | None]]:
    """Return (task name, executable, arguments) for every Termux action."""
    root = _tracked_root()
    actions: list[tuple[str, str, str | None]] = []
    for task in root.findall("Task"):
        name = task.findtext("nme") or "<unnamed>"
        for vals in task.iter("Vals"):
            executable = vals.findtext("com.termux.tasker.extra.EXECUTABLE")
            if not executable:
                continue
            arguments = vals.findtext("com.termux.execute.arguments")
            actions.append((name, executable, arguments))
    return actions


def test_apply_uploads_broadcasts_and_verifies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n'
        '<Profile sr="prof1" ve="2"><Event sr="con0" ve="2">'
        "<code>599</code><Str sr=\"arg0\" ve=\"3\">{{TASKER_RESTORE_ACTION}}</Str>"
        "</Event></Profile>\n"
        "</TaskerData>\n",
        encoding="utf-8",
    )
    backup_action = "b3f1d7b0-4a2e-4b5f-9d4c-6f2b8a1c3e5d"
    backup_temp_id = "0b0e8e4f-06b3-4f9a-9d5b-0e3f6a1c2d7e"
    restore_action = "e90371b6-e665-41ff-b43b-a90e685de88a"
    restore_temp_id = "6a1f0c2e-8d4b-4f3a-b7c9-2e5d1a0f9b4c"
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": backup_action,
            "{{TASKER_BACKUP_TEMP_ID}}": backup_temp_id,
            "{{TASKER_RESTORE_ACTION}}": restore_action,
            "{{TASKER_RESTORE_TEMP_ID}}": restore_temp_id,
        },
    )
    calls: list[tuple[str, tuple[object, ...]]] = []

    monkeypatch.setattr(
        tc,
        "upload",
        lambda *args, **kwargs: calls.append(("upload", args)),
    )
    monkeypatch.setattr(
        tc,
        "broadcast",
        lambda *args, **kwargs: calls.append(("broadcast", args)),
    )
    monkeypatch.setattr(
        tc,
        "pull",
        lambda *args, **kwargs: tc.render(
            tracked.read_text(encoding="utf-8"), tc.load_secrets(secrets)
        ),
    )
    monkeypatch.setattr(
        tc,
        "persist_live_config",
        lambda _args, xml, _values: calls.append(("persist", (xml,))),
    )
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda *args, **kwargs: calls.append(("remove", args)),
    )
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)

    args = argparse.Namespace(
        secrets=secrets,
        tracked=tracked,
        phone="phone",
        remote="/data/data/com.termux/files/home/.local/state/tasker/backup.xml",
        restore_remote="/data/data/com.termux/files/home/.local/state/tasker/restore.xml",
        transport="ssh",
        adb_serial=None,
        allow_missing=False,
        wait=0,
        no_verify=False,
        live=False,
        keep_backup=False,
    )

    assert tc.cmd_apply(args) == 0

    uploads = [arguments for name, arguments in calls if name == "upload"]
    assert len(uploads) == 1
    _, remote, uploaded = uploads[0]
    assert remote == args.restore_remote
    assert uploaded == tracked.read_text(encoding="utf-8").replace(
        "{{TASKER_RESTORE_ACTION}}", restore_action
    )

    broadcasts = [arguments[1] for name, arguments in calls if name == "broadcast"]
    assert broadcasts == [restore_action, backup_action, backup_action]

    persisted = [arguments[0] for name, arguments in calls if name == "persist"]
    assert persisted == [
        tracked.read_text(encoding="utf-8").replace(
            "{{TASKER_RESTORE_ACTION}}", restore_action
        )
    ]

    removed = {arguments[1] for name, arguments in calls if name == "remove"}
    assert removed == {
        args.restore_remote,
        args.remote,
        f"/storage/emulated/0/tasker-restore-{restore_temp_id}.xml",
        f"/storage/emulated/0/tasker-backup-{backup_temp_id}.xml",
    }


def _apply_args(
    tmp_path: Path,
    tracked: Path,
    secrets: Path,
) -> argparse.Namespace:
    return argparse.Namespace(
        secrets=secrets,
        tracked=tracked,
        phone="phone",
        remote="/data/data/com.termux/files/home/.local/state/tasker/backup.xml",
        restore_remote="/data/data/com.termux/files/home/.local/state/tasker/restore.xml",
        transport="ssh",
        adb_serial=None,
        allow_missing=False,
        wait=0,
        no_verify=False,
        live=False,
        keep_backup=False,
    )


def test_apply_keeps_the_rendered_restore_when_persist_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": "backup-action",
            "{{TASKER_BACKUP_TEMP_ID}}": "backup-temp",
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    calls: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc, "broadcast", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        tc, "pull", lambda *args, **kwargs: '<TaskerData sr="" dvi="1">\n</TaskerData>\n'
    )

    def fail_persist(*args: object, **kwargs: object) -> None:
        raise SystemExit("editor is locked")

    monkeypatch.setattr(tc, "persist_live_config", fail_persist)
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: calls.append(("remove", (remote,))),
    )

    assert tc.cmd_apply(_apply_args(tmp_path, tracked, secrets)) == 1

    removed = {arguments[0] for name, arguments in calls if name == "remove"}
    assert (
        "/data/data/com.termux/files/home/.local/state/tasker/restore.xml"
        not in removed
    )
    assert "/storage/emulated/0/tasker-restore-restore-temp.xml" in removed


def test_apply_keeps_the_rendered_restore_when_no_verify_persist_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    args = _apply_args(tmp_path, tracked, secrets)
    args.no_verify = True
    removed: list[str] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc, "broadcast", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)

    def fail_persist(*args: object, **kwargs: object) -> None:
        raise SystemExit("editor is locked")

    monkeypatch.setattr(tc, "persist_live_config", fail_persist)
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: removed.append(remote),
    )

    assert tc.cmd_apply(args) == 1

    assert args.restore_remote not in removed
    assert "/storage/emulated/0/tasker-restore-restore-temp.xml" in removed


def test_apply_live_verifies_but_skips_the_editor_save(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": "backup-action",
            "{{TASKER_BACKUP_TEMP_ID}}": "backup-temp",
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    broadcasts: list[str] = []
    removed: list[str] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tc, "broadcast", lambda _phone, action, **kwargs: broadcasts.append(action)
    )
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        tc,
        "pull",
        lambda *args, **kwargs: tc.render(
            tracked.read_text(encoding="utf-8"), tc.load_secrets(secrets)
        ),
    )
    monkeypatch.setattr(
        tc,
        "persist_live_config",
        lambda *args, **kwargs: pytest.fail("live apply must not save"),
    )
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: removed.append(remote),
    )

    args = _apply_args(tmp_path, tracked, secrets)
    args.live = True

    assert tc.cmd_apply(args) == 0

    assert broadcasts == ["restore-action", "backup-action"]
    assert args.restore_remote in removed


def test_apply_live_no_verify_skips_the_backup_and_editor_save(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": "backup-action",
            "{{TASKER_BACKUP_TEMP_ID}}": "backup-temp",
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    broadcasts: list[str] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tc, "broadcast", lambda _phone, action, **kwargs: broadcasts.append(action)
    )
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        tc,
        "persist_live_config",
        lambda *args, **kwargs: pytest.fail("live apply must not save"),
    )
    monkeypatch.setattr(tc, "remove_remote", lambda *args, **kwargs: None)

    args = _apply_args(tmp_path, tracked, secrets)
    args.live = True
    args.no_verify = True

    assert tc.cmd_apply(args) == 0

    assert broadcasts == ["restore-action"]
    assert "running config only" in capsys.readouterr().out


def test_persist_live_config_runs_the_phone_restore_helper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {"{{TASKER_RESTORE_TEMP_ID}}": "restore-temp"})
    calls: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(
        tc,
        "upload",
        lambda *args, **kwargs: calls.append(("upload", args)),
    )
    monkeypatch.setattr(
        tc,
        "_run",
        lambda *args, **kwargs: calls.append(("run", args)) or "",
    )
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda *args, **kwargs: calls.append(("remove", args)),
    )

    args = _apply_args(tmp_path, tracked, secrets)
    values = tc.load_secrets(secrets)
    tc.persist_live_config(args, "<TaskerData></TaskerData>", values)

    shared = "/storage/emulated/0/tasker-restore-restore-temp.xml"
    uploads = [arguments for name, arguments in calls if name == "upload"]
    assert uploads == [("phone", shared, "<TaskerData></TaskerData>")]
    commands = [arguments[0] for name, arguments in calls if name == "run"]
    assert commands == [
        [
            "ssh",
            "phone",
            f'python3 "$HOME/tasker/restore.py" {shared}',
        ]
    ]
    removed = [arguments[1] for name, arguments in calls if name == "remove"]
    assert removed == [shared]


def test_persist_live_config_removes_the_shared_copy_when_restore_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {"{{TASKER_RESTORE_TEMP_ID}}": "restore-temp"})
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)

    def fail_restore(*args: object, **kwargs: object) -> None:
        raise SystemExit("locked")

    monkeypatch.setattr(tc, "_run", fail_restore)
    removed: list[str] = []
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: removed.append(remote),
    )

    args = _apply_args(tmp_path, tracked, secrets)
    with pytest.raises(SystemExit):
        tc.persist_live_config(
            args, "<TaskerData></TaskerData>", tc.load_secrets(secrets)
        )

    assert removed == ["/storage/emulated/0/tasker-restore-restore-temp.xml"]


def test_apply_keeps_the_rendered_restore_when_verification_differs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": "backup-action",
            "{{TASKER_BACKUP_TEMP_ID}}": "backup-temp",
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    calls: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc, "broadcast", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        tc, "pull", lambda *args, **kwargs: '<TaskerData sr="" dvi="1">\n</TaskerData>\n'
    )
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: calls.append(("remove", (remote,))),
    )

    assert tc.cmd_apply(_apply_args(tmp_path, tracked, secrets)) == 1

    removed = {arguments[0] for name, arguments in calls if name == "remove"}
    assert (
        "/data/data/com.termux/files/home/.local/state/tasker/restore.xml"
        not in removed
    )
    assert "/storage/emulated/0/tasker-restore-restore-temp.xml" in removed


def test_push_removes_the_rendered_project_after_import(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {})
    args = tc.build_parser().parse_args(
        [
            "--tracked",
            str(tracked),
            "--secrets",
            str(secrets),
            "--project-remote",
            "/storage/emulated/0/phone.prj.xml",
            "push",
        ]
    )
    removed: list[str] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc, "import_xml", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: removed.append(remote),
    )

    assert args.func(args) == 0

    assert removed == ["/storage/emulated/0/phone.prj.xml"]


def test_ssh_import_uses_adb_to_confirm_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(tc.shutil, "which", lambda name: "/usr/bin/adb")
    monkeypatch.setattr(tc, "_run", lambda *args, **kwargs: calls.append("launch"))
    monkeypatch.setattr(
        tc, "_adb_confirm_import", lambda *args: calls.append("confirm")
    )

    tc.import_xml("phone", "/storage/emulated/0/import.prj.xml", transport="ssh")

    assert calls == ["launch", "confirm"]


def test_ssh_import_skips_confirmation_without_adb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(tc.shutil, "which", lambda name: None)
    monkeypatch.setattr(tc, "_run", lambda *args, **kwargs: calls.append("launch"))
    monkeypatch.setattr(
        tc, "_adb_confirm_import", lambda *args: calls.append("confirm")
    )

    tc.import_xml("phone", "/storage/emulated/0/import.prj.xml", transport="ssh")

    assert calls == ["launch"]


def test_has_restore_trigger_finds_the_receiver_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = "e90371b6-e665-41ff-b43b-a90e685de88a"
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {"{{TASKER_RESTORE_ACTION}}": action})
    args = argparse.Namespace(secrets=secrets, phone="phone", adb_serial="USB123")
    monkeypatch.setattr(
        tc,
        "_adb",
        lambda *_args: f'    Filter #0: BroadcastFilter{{2f7f8b0}}\n'
        f'      Action: "{action}"\n',
    )

    assert tc.cmd_has_restore_trigger(args) == 0


def test_has_restore_trigger_ignores_broadcast_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = "e90371b6-e665-41ff-b43b-a90e685de88a"
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {"{{TASKER_RESTORE_ACTION}}": action})
    args = argparse.Namespace(secrets=secrets, phone="phone", adb_serial="USB123")
    monkeypatch.setattr(
        tc,
        "_adb",
        lambda *_args: f'  BroadcastRecord{{630e11f}}\n    action={action}\n',
    )

    assert tc.cmd_has_restore_trigger(args) == 1


def test_adb_rejects_termux_private_path() -> None:
    with pytest.raises(SystemExit, match="use --transport ssh"):
        tc.check_private_remote(
            "/data/data/com.termux/files/home/.local/state/tasker/backup.xml", "adb"
        )
    tc.check_private_remote("/storage/emulated/0/tasker.xml", "adb")


def test_adb_device_serials_parses_ready_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = (
        "List of devices attached\n"
        "USB123\tdevice\n"
        "adb-USB123-abc (2)._adb-tls-connect._tcp\tdevice\n"
        "OFFLINE\tunauthorized\n"
        "\n"
    )
    monkeypatch.setattr(tc, "_run", lambda command: output)

    assert tc._adb_device_serials() == [
        "USB123",
        "adb-USB123-abc (2)._adb-tls-connect._tcp",
    ]


def test_select_adb_serial_honors_configured_serial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        tc, "_run", lambda *args, **kwargs: pytest.fail("unexpected adb call")
    )

    assert tc.select_adb_serial("phone", "USB123") == "USB123"


def test_select_adb_serial_uses_only_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tc, "_adb_device_serials", lambda: ["USB123"])

    assert tc.select_adb_serial("phone") == "USB123"


def test_select_adb_serial_skips_emulator_for_phone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identities = {
        "phone": "example_product\nEXAMPLE_MODEL\nexample_device",
        "emulator-5554": "emulator_product\nEMULATOR_MODEL\nemulator_device",
        "USB123": "example_product\nEXAMPLE_MODEL\nexample_device",
    }
    monkeypatch.setattr(tc, "_adb_device_serials", lambda: list(identities)[1:])
    monkeypatch.setattr(tc, "_phone_identity", lambda phone: identities[phone])
    monkeypatch.setattr(tc, "_adb_identity", lambda serial: identities[serial])

    assert tc.select_adb_serial("phone") == "USB123"


def test_select_adb_serial_prefers_usb_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wireless = "adb-USB123-abc._adb-tls-connect._tcp"
    monkeypatch.setattr(tc, "_adb_device_serials", lambda: ["USB123", wireless])
    monkeypatch.setattr(tc, "_phone_identity", lambda phone: "example_product")
    monkeypatch.setattr(tc, "_adb_identity", lambda serial: "example_product")
    monkeypatch.setattr(tc, "_adb_hardware_serial", lambda serial: "USB123")

    assert tc.select_adb_serial("phone") == "USB123"


def test_select_adb_serial_reports_ambiguous_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tc, "_adb_device_serials", lambda: ["PHONE_A", "PHONE_B"])
    monkeypatch.setattr(tc, "_phone_identity", lambda phone: "example_product")
    monkeypatch.setattr(tc, "_adb_identity", lambda serial: "example_product")
    monkeypatch.setattr(tc, "_adb_hardware_serial", lambda serial: serial)

    with pytest.raises(SystemExit, match="--adb-serial"):
        tc.select_adb_serial("phone")


def test_remove_remote_falls_back_to_selected_adb_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    remote = "/storage/emulated/0/tasker-restore-abc.xml"
    commands: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> str:
        commands.append(list(command))
        if command[0] == "ssh":
            raise SystemExit("permission denied")
        if command == ["adb", "devices"]:
            return "List of devices attached\nUSB123\tdevice\n"
        return ""

    monkeypatch.setattr(tc, "_run", fake_run)

    tc.remove_remote("phone", remote, transport="ssh")

    assert ["adb", "-s", "USB123", "shell", "rm", "-f", remote] in commands


def test_tasker_shortcut_executables_exist() -> None:
    missing = []
    for task, executable, _ in _termux_actions():
        if not executable.startswith(_SHORTCUTS_PREFIX):
            continue
        path = _REPO / ".shortcuts" / executable.removeprefix(_SHORTCUTS_PREFIX)
        if not path.is_file():
            missing.append(f"{task}: {executable}")

    assert not missing, "Tasker references missing shortcuts: " + ", ".join(missing)


def test_task_actions_are_numbered_contiguously() -> None:
    root = _tracked_root()
    bad = []
    for task in root.findall("Task"):
        ids = sorted(
            int(action.get("sr", "act0").removeprefix("act"))
            for action in task.findall("Action")
        )
        if ids != list(range(len(ids))):
            bad.append(f"{task.findtext('nme')}: {ids}")

    assert not bad, "Tasker action ids have gaps: " + ", ".join(bad)


def test_termux_executables_are_absolute() -> None:
    relative = [
        f"{task}: {executable}"
        for task, executable, _ in _termux_actions()
        if not executable.startswith("/")
    ]

    assert not relative, "Tasker uses relative Termux executables: " + ", ".join(
        relative
    )


def test_screen_off_drain_profiles_and_tasks() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    check = profiles["Screen-off Drain"]
    window = check.find("Time")
    assert window is not None
    assert (
        window.findtext("fh"),
        window.findtext("fm"),
        window.findtext("rep"),
        window.findtext("repval"),
        window.findtext("th"),
        window.findtext("tm"),
    ) == ("0", "0", "2", "15", "23", "59")
    assert check.findtext("flags") == "11"

    arm = profiles["Screen-off Drain Arm"]
    assert arm.findtext("Event/code") == "210"
    assert arm.findtext("mid0") == "84"
    arm_task = tasks["Screen-off Drain Arm"]
    perform = arm_task.find("Action")
    assert perform is not None
    assert perform.findtext("code") == "130"
    assert perform.findtext("Str[@sr='arg0']") == "Screen-off Drain Poll"

    test_profile = profiles["Screen-off Drain Test"]
    assert (
        test_profile.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.SCREEN_OFF_DRAIN_TEST"
    )

    poll = tasks["Screen-off Drain Poll"]
    assert poll.findtext("showinnot") == "false"
    termux = next(
        action
        for action in poll.findall("Action")
        if action.findtext("code") == "1256900802"
    )
    vals = termux.find("Bundle/Vals")
    assert vals is not None
    assert vals.findtext("com.termux.execute.arguments") == "poll --min-mah 5"
    assert vals.findtext("com.termux.tasker.extra.EXECUTABLE") == (
        "/data/data/com.termux/files/home/.shortcuts/tasks/screen-off-drain.sh"
    )
    assert vals.findtext("com.termux.tasker.extra.WAIT_FOR_RESULT") == "true"
    timeout = termux.find("Int[@sr='arg3']")
    assert timeout is not None
    assert timeout.get("val") == "60"
    screen_off = termux.find("ConditionList/Condition")
    assert screen_off is not None
    assert screen_off.findtext("lhs") == "%SCREEN"
    assert screen_off.findtext("op") == "0"
    assert screen_off.findtext("rhs") == "off"

    notify = next(
        action
        for action in poll.findall("Action")
        if action.findtext("code") == "523"
    )
    assert notify.findtext("Str[@sr='arg0']") == "Screen-off drain"
    assert notify.findtext("Str[@sr='arg1']") == "%stdout"
    assert notify.find("ConditionList/Condition/lhs").text == "%SCREEN"
    notify_condition = next(
        action
        for action in poll.findall("Action")
        if action.findtext("code") == "37"
    ).find("ConditionList/Condition")
    assert notify_condition is not None
    assert notify_condition.findtext("op") == "4"
    assert notify_condition.findtext("rhs") == r"^(?!\%stdout$)\S"

    test_task = tasks["Screen-off Drain Test"]
    test_vals = next(
        action
        for action in test_task.findall("Action")
        if action.findtext("code") == "1256900802"
    ).find("Bundle/Vals")
    assert test_vals is not None
    assert test_vals.findtext("com.termux.execute.arguments") == (
        "poll --dry-run --force --min-mah 5"
    )
    test_condition = next(
        action
        for action in test_task.findall("Action")
        if action.findtext("code") == "37"
    ).find("ConditionList/Condition")
    assert test_condition is not None
    assert test_condition.findtext("op") == "4"
    assert test_condition.findtext("rhs") == r"^(?!\%stdout$)\S"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"82", "83", "84"} <= set(project.findtext("pids", "").split(","))
    assert {"82", "83", "84"} <= set(project.findtext("tids", "").split(","))


def test_screen_off_drain_helper_is_tracked() -> None:
    helper = _REPO / ".shortcuts" / "tasks" / "screen-off-drain.sh"
    assert helper.is_file()
    assert helper.stat().st_mode & 0o111


def test_adb_stay_awake_profiles_and_tasks() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    for name, setting in (
        ("ADB Stay Awake", "adb_enabled"),
        ("ADB Wi-Fi Stay Awake", "adb_wifi_enabled"),
    ):
        profile = profiles[name]
        assert profile.findtext("flags") == "11"
        assert profile.findtext("mid0") == "87"
        state = profile.find("State[@sr='con0']")
        assert state is not None
        assert state.findtext("code") == "186"
        assert state.find("Int[@sr='arg0']").get("val") == "0"
        assert state.findtext("Str[@sr='arg1']") == setting
        assert state.findtext("Str[@sr='arg2']") == "1"
        window = profile.find("Time[@sr='con1']")
        assert window is not None
        assert tuple(
            window.findtext(part) for part in ("fh", "fm", "th", "tm")
        ) == ("7", "0", "22", "59")

    nightly = profiles["ADB Stay Awake Off"]
    assert nightly.findtext("flags") == "11"
    assert nightly.findtext("mid0") == "88"
    window = nightly.find("Time[@sr='con0']")
    assert window is not None
    # The off window covers the whole night so a Tasker start after 23:59
    # still clears stay-awake instead of leaving it armed until 07:00.
    assert tuple(
        window.findtext(part) for part in ("fh", "fm", "th", "tm")
    ) == ("23", "0", "6", "59")

    for name, value in (
        ("ADB Stay Awake On", "15"),
        ("ADB Stay Awake Off", "0"),
    ):
        task = tasks[name]
        assert task.findtext("showinnot") == "false"
        action = task.find("Action")
        assert action is not None
        assert action.findtext("code") == "235"
        assert action.find("Int[@sr='arg0']").get("val") == "2"
        assert action.findtext("Str[@sr='arg1']") == "stay_on_while_plugged_in"
        assert action.findtext("Str[@sr='arg2']") == value

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"87", "88", "89"} <= set(project.findtext("pids", "").split(","))
    assert {"87", "88"} <= set(project.findtext("tids", "").split(","))


def test_sunrise_google_home_profile_and_tasks() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    profile = profiles["Sunrise Google Home"]
    assert profile.findtext("flags") == "11"
    assert profile.findtext("mid0") == "89"
    state = profile.find("State[@sr='con0']")
    assert state is not None
    assert state.findtext("code") == "123"
    assert state.find("Int[@sr='arg0']").get("val") == "1"
    window = profile.find("Time[@sr='con1']")
    assert window is not None
    assert tuple(
        window.findtext(part)
        for part in ("fh", "fm", "rep", "repval", "th", "tm")
    ) == ("9", "0", "2", "15", "11", "0")
    day = profile.find("Day[@sr='con2']")
    assert day is not None
    assert [day.findtext(f"wday{index}") for index in range(2)] == ["1", "7"]

    task = tasks["Sunrise Google Home"]
    assert task.findtext("showinnot") == "false"
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "104",
        "547",
        "38",
    ]
    condition = actions[0].find("ConditionList/Condition")
    assert condition is not None
    assert condition.findtext("lhs") == "%SUNRISE_DATE"
    assert condition.findtext("op") == "1"
    assert condition.findtext("rhs") == "%DATE"
    assert actions[1].findtext("Str[@sr='arg0']") == "googlehome://automations"
    assert actions[2].findtext("Str[@sr='arg0']") == "%SUNRISE_DATE"
    assert actions[2].findtext("Str[@sr='arg1']") == "%DATE"

    test_profile = profiles["Sunrise Google Home Test"]
    assert (
        test_profile.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.SUNRISE_TEST"
    )
    test_task = tasks["Sunrise Google Home Test"]
    assert test_task.find("Action").findtext("code") == "104"
    assert test_task.find("Action").findtext("Str[@sr='arg0']") == (
        "googlehome://automations"
    )

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"90", "91"} <= set(project.findtext("pids", "").split(","))
    assert {"89", "90"} <= set(project.findtext("tids", "").split(","))


def test_tracked_config_uses_secret_action_tokens() -> None:
    text = _TRACKED.read_text(encoding="utf-8")

    assert "com.chapmanjacobd.phone.TASKER_BACKUP" not in text
    assert "{{TASKER_BACKUP_ACTION}}" in text
    assert "{{TASKER_RESTORE_ACTION}}" in text
    assert "{{TASKER_BACKUP_TEMP_ID}}" in text
    assert "{{TASKER_RESTORE_TEMP_ID}}" in text


def test_restore_task_copies_reads_deletes_then_imports() -> None:
    root = _tracked_root()
    task = _named(root, "Task", "Restore Tasker Config")
    actions = task.findall("Action")

    assert [action.findtext("code") for action in actions] == [
        "1256900802",
        "417",
        "406",
        "153",
    ]
    temp = "/storage/emulated/0/tasker-restore-{{TASKER_RESTORE_TEMP_ID}}.xml"
    assert actions[1].findtext("Str[@sr='arg0']") == temp
    assert actions[1].findtext("Str[@sr='arg1']") == "%tasker_restore_data"
    assert actions[2].findtext("Str[@sr='arg0']") == temp
    assert actions[3].find("Int[@sr='arg0']").get("val") == "1"
    assert actions[3].find("Int[@sr='arg1']").get("val") == "0"
    assert actions[3].findtext("Str[@sr='arg2']") == "%tasker_restore_data"


def test_backup_task_moves_shared_temp_into_termux_home() -> None:
    root = _tracked_root()
    task = _named(root, "Task", "Tasker Backup")
    actions = task.findall("Action")

    assert [action.findtext("code") for action in actions] == ["322", "1256900802"]
    assert actions[0].findtext("Str[@sr='arg0']") == (
        "/storage/emulated/0/tasker-backup-{{TASKER_BACKUP_TEMP_ID}}.xml"
    )
    bundle = actions[1].find("Bundle/Vals")
    arguments = bundle.findtext("com.termux.execute.arguments")
    assert "backup-{{TASKER_BACKUP_TEMP_ID}}.xml" in arguments
    assert "/data/data/com.termux/files/home/.local/state/tasker/backup.xml" in arguments


def test_scheduled_tasker_backup_is_removed() -> None:
    root = _tracked_root()
    names = {profile.findtext("nme") for profile in root.findall("Profile")}

    assert "Tasker Backup Trigger" in names
    assert "Tasker Backup" not in names


def test_nightly_basicsync_restarts_in_auto_mode_when_battery_is_above_half() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Nightly BasicSync")
    battery = profile.find("State[@sr='con0']")
    time = profile.find("Time[@sr='con1']")
    task = _named(root, "Task", "BasicSync Restart")
    actions = _actions_in_order(task)

    assert battery is not None
    assert battery.findtext("code") == "140"
    assert battery.find("Int[@sr='arg0']").get("val") == "51"
    assert battery.find("Int[@sr='arg1']").get("val") == "100"
    assert time is not None
    assert time.findtext("fh") == "3"
    assert time.findtext("fm") == "0"
    assert [action.findtext("code") for action in actions] == [
        "37",
        "547",
        "877",
        "30",
        "877",
        "38",
    ]
    guard = actions[0].find("ConditionList/Condition")
    assert guard is not None
    assert guard.findtext("lhs") == "%BASICSYNC_DATE"
    assert guard.findtext("op") == "1"
    assert guard.findtext("rhs") == "%DATE"
    assert actions[1].findtext("Str[@sr='arg0']") == "%BASICSYNC_DATE"
    assert actions[1].findtext("Str[@sr='arg1']") == "%DATE"
    assert actions[2].findtext("Str[@sr='arg0']") == "com.chiller3.basicsync.STOP"
    assert actions[3].find("Int[@sr='arg1']").get("val") == "15"
    assert (
        actions[4].findtext("Str[@sr='arg0']") == "com.chiller3.basicsync.AUTO_MODE"
    )
    for action in (actions[2], actions[4]):
        assert action.findtext("Str[@sr='arg7']") == "com.chiller3.basicsync"
        assert action.find("Int[@sr='arg9']").get("val") == "0"


def test_redact_reuses_action_token() -> None:
    action = "e90371b6-e665-41ff-b43b-a90e685de88a"
    sanitized, values = tc.redact(
        action, {"{{TASKER_RESTORE_ACTION}}": action}
    )

    assert sanitized == "{{TASKER_RESTORE_ACTION}}"
    assert values == {"{{TASKER_RESTORE_ACTION}}": action}


def test_tasker_fish_commands_exist() -> None:
    missing = []
    for task, executable, arguments in _termux_actions():
        if Path(executable).name != "fish" or not arguments:
            continue
        tokens = shlex.split(arguments)
        if tokens[:1] != ["-c"] or len(tokens) < 2:
            continue
        commands = {
            match.group(1)
            for match in re.finditer(r"(?:^|[;&|(]\s*)([A-Za-z0-9_.-]+)", tokens[1])
        }
        for command in sorted(commands):
            if command in _EXTERNAL_COMMANDS:
                continue
            if (_FISH_FUNCTIONS / f"{command}.fish").is_file():
                continue
            if (_BIN / command).is_file():
                continue
            missing.append(f"{task}: {command}")

    assert not missing, "Tasker references missing fish commands: " + ", ".join(missing)


def _actions_in_order(task: ET.Element) -> list[ET.Element]:
    """Return Tasker actions in numeric order rather than export order."""
    return sorted(
        task.findall("Action"),
        key=lambda action: int(action.get("sr", "act0").removeprefix("act")),
    )


def test_tracked_actions_use_tasker_export_order() -> None:
    """Tasker writes action keys in string order when it exports a backup.

    ``apply`` compares a fresh export with the tracked file, so a task stored
    in any other order fails verification even though Tasker runs the actions
    in numeric ``sr`` order.
    """
    out_of_order = {}
    for task in _tracked_root().findall("Task"):
        ids = [action.get("sr", "") for action in task.findall("Action")]
        if ids != sorted(ids):
            out_of_order[task.findtext("nme") or task.get("sr", "")] = ids

    assert not out_of_order


def test_bt_volume_memory_uses_connection_event() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "BT Volume Memory")
    task = _named(root, "Task", "BT Volume Change")

    event = profile.find("Event[@sr='con0']")
    assert event is not None
    assert event.findtext("code") == "2080"
    assert event.find("Bundle[@sr='arg0']") is not None
    assert event.find("Str[@sr='arg1']") is not None
    assert event.find("Str[@sr='arg2']") is not None
    assert profile.findtext("mid0") == "70"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "547",
        "547",
        "1256900802",
        "43",
        "547",
        "1256900802",
        "38",
    ]
    condition = actions[0].find("ConditionList/Condition")
    assert condition is not None
    assert condition.findtext("lhs") == "%bt_connected"
    assert condition.findtext("op") == "0"
    assert condition.findtext("rhs") == "true"

    variables = [
        (
            action.findtext("Str[@sr='arg0']"),
            action.findtext("Str[@sr='arg1']"),
        )
        for action in actions
        if action.findtext("code") == "547"
    ]
    assert variables == [
        ("%BtAddress", "%bt_address"),
        ("%BtConnected", "1"),
        ("%BtConnected", "0"),
    ]

    commands = [
        action.find("Bundle/Vals/com.termux.execute.arguments").text
        for action in actions
        if action.findtext("code") == "1256900802"
    ]
    assert commands == [
        "-c 'bt.volume connect %bt_address'",
        "-c 'bt.volume disconnect %bt_address'",
    ]


def test_music_tasks_no_longer_set_media_volume() -> None:
    root = _tracked_root()
    for name in ("OtherMusic", "MusicOff"):
        task = _named(root, "Task", name)
        assert [
            action.findtext("code")
            for action in task.findall("Action")
            if action.findtext("code") == "307"
        ] == [], name


def test_morning_restore_sets_wakeup_volume_to_five() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Morning Restore")
    task = _named(root, "Task", "Morning Restore")

    event = profile.find("Event[@sr='con0']")
    window = profile.find("Time[@sr='con1']")
    assert event is not None
    assert event.findtext("code") == "1000"
    assert window is not None
    assert (window.findtext("fh"), window.findtext("fm")) == ("7", "0")
    assert (window.findtext("th"), window.findtext("tm")) == ("23", "59")
    assert profile.findtext("mid0") == "72"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "37",
        "1256900802",
        "307",
        "43",
        "307",
        "38",
        "547",
        "38",
    ]
    date_condition = actions[0].find("ConditionList/Condition")
    assert date_condition is not None
    assert date_condition.findtext("lhs") == "%MORNING_DATE"
    assert date_condition.findtext("op") == "1"
    assert date_condition.findtext("rhs") == "%DATE"

    assert actions[5].find("Int[@sr='arg0']").get("val") == "5"

    assert actions[7].findtext("Str[@sr='arg0']") == "%MORNING_DATE"
    assert actions[7].findtext("Str[@sr='arg1']") == "%DATE"


def test_quiet_timer_arms_for_silent_and_every_dnd_mode() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    for name, setting, value in (
        ("Quiet Timer Silent On", "mode_ringer", "0"),
        ("Quiet Timer DND Priority On", "zen_mode", "1"),
        ("Quiet Timer DND None On", "zen_mode", "2"),
        ("Quiet Timer DND Alarms On", "zen_mode", "3"),
    ):
        profile = profiles[name]
        event = profile.find("Event[@sr='con0']")
        assert event is not None
        assert event.findtext("code") == "2075"
        assert event.find("Int[@sr='arg0']").get("val") == "0"
        assert event.findtext("Str[@sr='arg1']") == setting
        assert event.findtext("Str[@sr='arg2']") == value
        assert profile.findtext("mid0") == "9900"
        assert profile.findtext("flags") == "11"

    arm = _actions_in_order(tasks["Quiet Timer On"])
    assert [action.findtext("code") for action in arm] == [
        "37",
        "137",
        "38",
        "37",
        "137",
        "38",
        "130",
        "130",
    ]
    assert [
        action.findtext("Str[@sr='arg0']")
        for action in arm
        if action.findtext("code") == "130"
    ] == ["Quiet Timer Default", "Quiet Timer Prompt"]

    default = _actions_in_order(tasks["Quiet Timer Default"])
    assert [action.findtext("code") for action in default] == ["30", "130"]
    assert default[0].find("Int[@sr='arg4']").get("val") == "1"
    assert default[1].findtext("Str[@sr='arg0']") == "Quiet Timer Disable"

    prompt = _actions_in_order(tasks["Quiet Timer Prompt"])
    assert [action.findtext("code") for action in prompt] == [
        "547",
        "378",
        "37",
        "547",
        "43",
        "547",
        "43",
        "547",
        "43",
        "547",
        "43",
        "547",
        "38",
        "130",
    ]
    dialog = prompt[1]
    assert dialog.findtext("Str[@sr='arg2']") == (
        "When should silent mode and Do Not Disturb turn off?"
    )
    assert dialog.findtext("Str[@sr='arg3']") == "30m,1h 40m,3h,8h,24h"
    assert dialog.findtext("Str[@sr='arg4']") == "24h"

    choices = [
        (
            action.findtext("ConditionList/Condition/lhs"),
            action.findtext("ConditionList/Condition/rhs"),
        )
        for action in prompt
        if action.findtext("code") == "37"
        or (
            action.findtext("code") == "43" and action.find("ConditionList") is not None
        )
    ]
    assert choices == [
        ("%ld_selected", "30m"),
        ("%ld_selected", "1h 40m"),
        ("%ld_selected", "3h"),
        ("%ld_selected", "8h"),
    ]

    minutes = [
        action.findtext("Str[@sr='arg1']")
        for action in prompt
        if action.findtext("code") == "547"
    ]
    assert minutes == ["1440", "30", "100", "180", "480", "1440"]
    assert prompt[-1].findtext("Str[@sr='arg0']") == "Quiet Timer Start"
    assert prompt[-1].findtext("Str[@sr='arg2']") == "%quiet_minutes"

    timer = _actions_in_order(tasks["Quiet Timer Start"])
    assert [action.findtext("code") for action in timer] == [
        "547",
        "37",
        "547",
        "38",
        "547",
        "547",
        "547",
        "30",
        "130",
    ]
    guard = timer[1].find("ConditionList/Condition")
    assert guard is not None
    assert guard.findtext("lhs") == "%quiet_minutes"
    assert guard.findtext("op") == "5"
    assert guard.findtext("rhs") == "^[0-9]+$"

    wait = timer[7]
    assert wait.findtext("Int[@sr='arg2']/var") == "%quiet_remainder"
    assert wait.findtext("Int[@sr='arg3']/var") == "%quiet_hours"
    assert wait.findtext("Int[@sr='arg4']/var") == "%quiet_days"
    assert timer[8].findtext("Str[@sr='arg0']") == "Quiet Timer Disable"


def test_quiet_timer_off_profiles_only_cancel_the_pending_timer() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    for name, setting, value in (
        ("Quiet Timer Silent Vibrate", "mode_ringer", "1"),
        ("Quiet Timer Silent Normal", "mode_ringer", "2"),
        ("Quiet Timer DND Off", "zen_mode", "0"),
    ):
        profile = profiles[name]
        event = profile.find("Event[@sr='con0']")
        assert event is not None
        assert event.findtext("code") == "2075"
        assert event.findtext("Str[@sr='arg1']") == setting
        assert event.findtext("Str[@sr='arg2']") == value
        assert profile.findtext("mid0") == "9904"

    cancel = _actions_in_order(tasks["Quiet Timer Cancel"])
    assert [action.findtext("code") for action in cancel] == ["137", "137", "137"]
    assert {action.findtext("Str[@sr='arg1']") for action in cancel} == {
        "Quiet Timer Start",
        "Quiet Timer Prompt",
        "Quiet Timer Default",
    }


def test_quiet_timer_manual_intents_arm_and_disable_the_same_tasks() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    manual_on = profiles["Quiet Timer On (manual)"]
    assert (
        manual_on.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.QUIET_TIMER"
    )
    assert manual_on.findtext("mid0") == "9906"

    manual_off = profiles["Quiet Timer Off (manual)"]
    assert (
        manual_off.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.QUIET_TIMER_OFF"
    )
    assert manual_off.findtext("mid0") == "9905"

    enable = _actions_in_order(tasks["Quiet Timer Enable"])
    assert [action.findtext("code") for action in enable] == ["312", "130"]
    assert enable[0].find("Int[@sr='arg0']").get("val") == "0"
    assert enable[1].findtext("Str[@sr='arg0']") == "Quiet Timer On"


def test_quiet_timer_scheduled_profile_owns_the_night_window() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    scheduled = profiles["Quiet Timer Scheduled"]
    window = scheduled.find("Time[@sr='con0']")
    assert window is not None
    assert tuple(window.findtext(part) for part in ("fh", "fm", "th", "tm")) == (
        "22",
        "20",
        "9",
        "30",
    )
    assert scheduled.findtext("mid0") == "9911"
    assert scheduled.findtext("mid1") == "9905"
    assert scheduled.findtext("flags") == "11"

    on = _actions_in_order(tasks["Quiet Timer Scheduled On"])
    assert [action.findtext("code") for action in on] == ["547", "307", "130"]
    assert on[0].findtext("Str[@sr='arg0']") == "%QUIET_SCHEDULED"
    assert on[0].findtext("Str[@sr='arg1']") == "1"
    assert on[1].find("Int[@sr='arg0']").get("val") == "5"
    assert on[2].findtext("Str[@sr='arg0']") == "Quiet Timer Enable"

    assert "Quiet Hours Start" not in profiles
    assert "Quiet Hours" not in tasks

    arm = _actions_in_order(tasks["Quiet Timer On"])
    assert [action.findtext("code") for action in arm] == [
        "37",
        "137",
        "38",
        "37",
        "137",
        "38",
        "130",
        "130",
    ]
    evening = arm[0].find("ConditionList/Condition")
    assert evening is not None
    assert evening.findtext("lhs") == "%TIME"
    assert evening.findtext("op") == "7"
    assert evening.findtext("rhs") == "22.19"
    morning = arm[3].find("ConditionList/Condition")
    assert morning is not None
    assert morning.findtext("lhs") == "%TIME"
    assert morning.findtext("op") == "6"
    assert morning.findtext("rhs") == "09.31"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    pids = project.findtext("pids", "").split(",")
    assert "9910" in pids
    assert "25" not in pids
    tids = project.findtext("tids", "").split(",")
    assert "9911" in tids
    assert "26" not in tids


def test_quiet_timer_disables_silent_and_dnd_at_nine_thirty() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    morning = profiles["Quiet Timer Morning"]
    window = morning.find("Time[@sr='con0']")
    assert window is not None
    assert tuple(window.findtext(part) for part in ("fh", "fm", "th", "tm")) == (
        "9",
        "30",
        "9",
        "32",
    )
    assert morning.findtext("mid0") == "9905"
    assert morning.findtext("flags") == "11"

    disable = _actions_in_order(tasks["Quiet Timer Disable"])
    assert [action.findtext("code") for action in disable] == [
        "137",
        "137",
        "137",
        "312",
        "310",
        "549",
    ]
    assert {
        action.findtext("Str[@sr='arg1']")
        for action in disable
        if action.findtext("code") == "137"
    } == {
        "Quiet Timer Start",
        "Quiet Timer Prompt",
        "Quiet Timer Default",
    }
    assert disable[3].find("Int[@sr='arg0']").get("val") == "2"
    assert disable[4].find("Int[@sr='arg0']").get("val") == "0"
    assert disable[5].findtext("Str[@sr='arg0']") == "%QUIET_SCHEDULED"

    for name in (
        "Quiet Timer Default",
        "Quiet Timer Prompt",
        "Quiet Timer Start",
        "Quiet Timer Cancel",
        "Quiet Timer Disable",
    ):
        assert tasks[name].findtext("showinnot") == "false", name

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {
        "9900",
        "9901",
        "9902",
        "9903",
        "9904",
        "9905",
        "9906",
        "9907",
    } <= set(project.findtext("pids", "").split(","))
    assert {"9900", "9901", "9902", "9903", "9904", "9905"} <= set(
        project.findtext("tids", "").split(",")
    )


def test_late_morning_brightness_resets_only_when_extra_dim_is_on() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Late Morning Brightness")
    task = _named(root, "Task", "Late Morning Brightness")

    window = profile.find("Time[@sr='con0']")
    assert window is not None
    assert (window.findtext("fh"), window.findtext("fm")) == ("10", "0")
    assert (window.findtext("th"), window.findtext("tm")) == ("10", "2")
    assert profile.findtext("mid0") == "81"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "235",
        "37",
        "130",
        "547",
        "38",
        "38",
    ]
    date_condition = actions[0].find("ConditionList/Condition")
    assert date_condition is not None
    assert date_condition.findtext("lhs") == "%BRIGHTNESS_DATE"
    assert date_condition.findtext("op") == "1"
    assert date_condition.findtext("rhs") == "%DATE"

    read_extra_dim = actions[1]
    assert read_extra_dim.find("Int[@sr='arg0']").get("val") == "1"
    assert read_extra_dim.findtext("Str[@sr='arg1']") == (
        "reduce_bright_colors_activated"
    )
    assert read_extra_dim.findtext("Str[@sr='arg2']") == ""
    assert read_extra_dim.findtext("Str[@sr='arg4']") == "%extra_dim_on"

    extra_dim_condition = actions[2].find("ConditionList/Condition")
    assert extra_dim_condition is not None
    assert extra_dim_condition.findtext("lhs") == "%extra_dim_on"
    assert extra_dim_condition.findtext("op") == "0"
    assert extra_dim_condition.findtext("rhs") == "1"

    assert actions[3].findtext("Str[@sr='arg0']") == "Brightness Reset"
    assert actions[4].findtext("Str[@sr='arg0']") == "%BRIGHTNESS_DATE"
    assert actions[4].findtext("Str[@sr='arg1']") == "%DATE"


def test_brightness_reset_recalibrates_before_enabling_auto() -> None:
    root = _tracked_root()
    task = _named(root, "Task", "Brightness Reset")

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "235",
        "810",
        "130",
        "30",
        "235",
    ]

    custom_off = actions[0]
    assert custom_off.find("Int[@sr='arg0']").get("val") == "0"
    assert custom_off.findtext("Str[@sr='arg1']") == "screen_brightness_mode"
    assert custom_off.findtext("Str[@sr='arg2']") == "0"

    brightness = actions[1]
    assert brightness.find("Int[@sr='arg0']").get("val") == "1"
    assert brightness.find("Int[@sr='arg1']").get("val") == "1"
    assert brightness.find("Int[@sr='arg2']").get("val") == "1"

    assert actions[2].findtext("Str[@sr='arg0']") == "ExtraDimOff"
    assert actions[3].find("Int[@sr='arg1']").get("val") == "1"

    custom_on = actions[4]
    assert custom_on.find("Int[@sr='arg0']").get("val") == "0"
    assert custom_on.findtext("Str[@sr='arg1']") == "screen_brightness_mode"
    assert custom_on.findtext("Str[@sr='arg2']") == "1"


def test_charge_off_brightness_resets_only_when_extra_dim_is_on() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Charger Off Brightness")
    task = _named(root, "Task", "Charger Off Brightness")

    power = profile.find("State[@sr='con0']")
    assert power is not None
    assert power.findtext("code") == "10"
    assert power.findtext("pin") == "true"
    assert power.find("Int[@sr='arg0']").get("val") == "0"
    assert profile.findtext("mid0") == "97"
    assert profile.findtext("flags") == "11"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "235",
        "37",
        "130",
        "38",
    ]

    read_extra_dim = actions[0]
    assert read_extra_dim.find("Int[@sr='arg0']").get("val") == "1"
    assert read_extra_dim.findtext("Str[@sr='arg1']") == (
        "reduce_bright_colors_activated"
    )
    assert read_extra_dim.findtext("Str[@sr='arg4']") == "%extra_dim_on"

    condition = actions[1].find("ConditionList/Condition")
    assert condition is not None
    assert condition.findtext("lhs") == "%extra_dim_on"
    assert condition.findtext("op") == "0"
    assert condition.findtext("rhs") == "1"

    assert actions[2].findtext("Str[@sr='arg0']") == "Brightness Reset"
    assert task.findtext("showinnot") == "false"
    assert _named(root, "Task", "Brightness Reset").findtext("showinnot") == "false"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"96", "97"} <= set(project.findtext("tids", "").split(","))
    assert "99" in project.findtext("pids", "").split(",")


def test_night_charge_extra_dim_turns_on_while_charging_in_window() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Night Charge ExtraDim")
    power = profile.find("State[@sr='con0']")
    window = profile.find("Time[@sr='con1']")

    assert power is not None
    assert power.findtext("code") == "10"
    assert power.find("Int[@sr='arg0']").get("val") == "0"
    assert window is not None
    assert (window.findtext("fh"), window.findtext("fm")) == ("22", "30")
    assert (window.findtext("th"), window.findtext("tm")) == ("4", "0")
    assert profile.findtext("mid0") == "21"

    task = _named(root, "Task", "ExtraDimOn")
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == ["235", "810", "235"]

    custom_off = actions[0]
    assert custom_off.findtext("Str[@sr='arg1']") == "screen_brightness_mode"
    assert custom_off.findtext("Str[@sr='arg2']") == "0"

    brightness = actions[1]
    assert brightness.find("Int[@sr='arg0']").get("val") == "1"
    assert brightness.find("Int[@sr='arg1']").get("val") == "1"
    assert brightness.find("Int[@sr='arg2']").get("val") == "1"

    custom_on = actions[2]
    assert custom_on.findtext("Str[@sr='arg1']") == "reduce_bright_colors_activated"
    assert custom_on.findtext("Str[@sr='arg2']") == "1"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert profile.findtext("id") in project.findtext("pids", "").split(",")


def test_battery_protection_checks_on_power_and_morning_window() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")

    daily = profiles["Battery Protection"]
    assert daily.findtext("flags") == "11"
    assert daily.find("Time") is None
    power = daily.find("State[@sr='con0']")
    assert power is not None
    assert power.findtext("code") == "10"
    assert power.find("Int[@sr='arg0']").get("val") == "0"

    morning = profiles["Battery Protection Morning"]
    assert morning.findtext("flags") == "11"
    assert morning.findtext("mid0") == "78"
    assert morning.findtext("mid1") == "79"
    window = morning.find("Time[@sr='con0']")
    assert window is not None
    assert tuple(
        window.findtext(part) for part in ("fh", "fm", "th", "tm")
    ) == ("6", "0", "7", "0")

    tasks = _by_name(root, "Task")
    for name in ("Battery Protection Check", "Battery Protection Cap"):
        assert tasks[name].findtext("showinnot") == "false"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert "92" in project.findtext("pids", "").split(",")


@pytest.mark.parametrize(
    ("profile_name", "task_names"),
    [
        ("Upload Steps", ("Open PersonifyHealth",)),
        (
            "Night Charge Airplane",
            ("Night Charge Airplane On", "Night Charge Airplane Off"),
        ),
        ("Nightly BasicSync", ("BasicSync Restart",)),
        ("Morning Restore", ("Morning Restore",)),
        ("Quiet Timer Morning", ("Quiet Timer Disable",)),
        (
            "Quiet Timer Scheduled",
            (
                "Quiet Timer Scheduled On",
                "Quiet Timer Enable",
                "Quiet Timer Disable",
            ),
        ),
        ("Late Morning Brightness", ("Late Morning Brightness",)),
        ("Notification Import", ("Notification Import",)),
        (
            "Battery Protection Morning",
            ("Battery Protection Check", "Battery Protection Cap"),
        ),
        ("Night Charge ExtraDim", ("ExtraDimOn", "ExtraDimOff")),
        ("Screen-off Drain", ("Screen-off Drain Poll",)),
        ("Schedule Reconcile Tick", ("Schedule Reconcile",)),
        ("Reboot Every 3 Days", ("Reboot If Due",)),
        ("Tailnet Watchdog", ("Tailnet Watchdog Check",)),
    ],
)
def test_time_scheduled_items_stay_out_of_running_notification(
    profile_name: str, task_names: tuple[str, ...]
) -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", profile_name)

    assert profile.find("Time") is not None, profile_name
    assert profile.findtext("flags") == "11", profile_name

    for name in task_names:
        task = _named(root, "Task", name)
        assert task.findtext("showinnot") == "false", name


def test_notification_archive_skips_ignored_apps_and_spools_others() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Notification Archive")
    task = _named(root, "Task", "Notification Archive")

    event = profile.find("Event[@sr='con0']")
    assert event is not None
    assert event.findtext("code") == "461"
    assert profile.findtext("mid0") == "73"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "137",
        "38",
        "598",
        "598",
        "410",
    ]
    condition = actions[0].find("ConditionList/Condition")
    assert condition is not None
    assert condition.findtext("lhs") == "%notif_app"
    assert condition.findtext("op") == "4"
    ignored = condition.findtext("rhs")
    assert r"com\.google\.android\.gm" in ignored
    assert r"com\.whatsapp" in ignored
    assert r"com\.chase\.sig\.android" in ignored

    write = actions[5]
    assert write.findtext("Str[@sr='arg0']") == (
        "/storage/emulated/0/Documents/.tasker-notifications.tsv"
    )
    assert write.findtext("Str[@sr='arg1']") == (
        "%TIMES\t%notif_app\t%notif_title\t%notif_text"
    )
    assert write.find("Int[@sr='arg2']").get("val") == "1"
    assert write.find("Int[@sr='arg3']").get("val") == "1"


def test_notification_import_runs_at_three_ten() -> None:
    root = _tracked_root()
    profile = _named(root, "Profile", "Notification Import")
    task = _named(root, "Task", "Notification Import")

    window = profile.find("Time[@sr='con0']")
    assert window is not None
    assert (window.findtext("fh"), window.findtext("fm")) == ("3", "10")
    assert (window.findtext("th"), window.findtext("tm")) == ("3", "12")
    assert profile.findtext("mid0") == "75"

    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "547",
        "1256900802",
        "38",
    ]
    guard = actions[0].find("ConditionList/Condition")
    assert guard is not None
    assert guard.findtext("lhs") == "%NOTIF_IMPORT_DATE"
    assert guard.findtext("op") == "1"
    assert guard.findtext("rhs") == "%DATE"
    assert actions[1].findtext("Str[@sr='arg0']") == "%NOTIF_IMPORT_DATE"
    assert actions[1].findtext("Str[@sr='arg1']") == "%DATE"
    assert actions[2].findtext("Bundle/Vals/com.termux.execute.arguments") == (
        "-c 'notif import'"
    )


def test_night_airplane_marks_ownership_for_reconcile() -> None:
    root = _tracked_root()

    on = _actions_in_order(_named(root, "Task", "Night Charge Airplane On"))
    assert [action.findtext("code") for action in on] == ["547", "333"]
    assert on[0].findtext("Str[@sr='arg0']") == "%NIGHT_AIRPLANE"
    assert on[0].findtext("Str[@sr='arg1']") == "1"
    assert on[1].find("Int[@sr='arg0']").get("val") == "1"

    off = _actions_in_order(_named(root, "Task", "Night Charge Airplane Off"))
    assert [action.findtext("code") for action in off] == ["333", "549"]
    assert off[0].find("Int[@sr='arg0']").get("val") == "0"
    assert off[1].findtext("Str[@sr='arg0']") == "%NIGHT_AIRPLANE"


def test_schedule_reconcile_catches_up_missed_transitions() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    task = _named(root, "Task", "Schedule Reconcile")

    start = profiles["Schedule Reconcile Start"]
    assert start.findtext("flags") == "11"
    assert start.findtext("mid0") == "9912"
    event = start.find("Event[@sr='con0']")
    assert event is not None
    assert event.findtext("code") == "307"

    tick = profiles["Schedule Reconcile Tick"]
    assert tick.findtext("flags") == "11"
    assert tick.findtext("mid0") == "9912"
    window = tick.find("Time[@sr='con0']")
    assert window is not None
    assert (
        window.findtext("fh"),
        window.findtext("fm"),
        window.findtext("rep"),
        window.findtext("repval"),
        window.findtext("th"),
        window.findtext("tm"),
    ) == ("0", "0", "2", "15", "23", "59")

    assert task.findtext("showinnot") == "false"
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "37",
        "130",
        "38",
        "37",
        "130",
        "38",
        "37",
        "130",
        "38",
        "37",
        "130",
        "547",
        "38",
        "37",
        "130",
        "38",
        "37",
        "130",
        "38",
    ]

    def condition(action_index: int, condition_index: int = 0) -> ET.Element:
        element = actions[action_index].find(
            f"ConditionList/Condition[@sr='c{condition_index}']"
        )
        assert element is not None
        return element

    assert condition(0).findtext("lhs") == "%NIGHT_AIRPLANE"
    assert condition(0).findtext("op") == "0"
    assert condition(0).findtext("rhs") == "1"
    assert condition(0, 1).findtext("lhs") == "%TIME"
    assert condition(0, 1).findtext("op") == "7"
    assert condition(0, 1).findtext("rhs") == "5.99"
    assert actions[1].findtext("Str[@sr='arg0']") == "Night Charge Airplane Off"

    assert condition(3).findtext("lhs") == "%QUIET_SCHEDULED"
    assert condition(3).findtext("op") == "0"
    assert condition(3).findtext("rhs") == "1"
    assert condition(3, 1).findtext("lhs") == "%TIME"
    assert condition(3, 1).findtext("op") == "7"
    assert condition(3, 1).findtext("rhs") == "9.29"
    assert actions[4].findtext("Str[@sr='arg0']") == "Quiet Timer Disable"

    assert condition(6).findtext("lhs") == "%TIME"
    assert condition(6).findtext("op") == "7"
    assert condition(6).findtext("rhs") == "6.99"
    assert actions[7].findtext("Str[@sr='arg0']") == "Morning Restore"

    assert condition(9).findtext("lhs") == "%TIME"
    assert condition(9).findtext("op") == "7"
    assert condition(9).findtext("rhs") == "9.99"
    assert condition(9, 1).findtext("lhs") == "%BRIGHTNESS_DATE"
    assert condition(9, 1).findtext("op") == "1"
    assert condition(9, 1).findtext("rhs") == "%DATE"
    assert actions[10].findtext("Str[@sr='arg0']") == "Late Morning Brightness"
    assert actions[11].findtext("Str[@sr='arg0']") == "%BRIGHTNESS_DATE"
    assert actions[11].findtext("Str[@sr='arg1']") == "%DATE"

    assert condition(13).findtext("lhs") == "%TIME"
    assert condition(13).findtext("op") == "7"
    assert condition(13).findtext("rhs") == "3.12"
    assert actions[14].findtext("Str[@sr='arg0']") == "Notification Import"

    assert condition(16).findtext("lhs") == "%TIME"
    assert condition(16).findtext("op") == "7"
    assert condition(16).findtext("rhs") == "3.02"
    assert condition(16, 1).findtext("lhs") == "%BATT"
    assert condition(16, 1).findtext("op") == "7"
    assert condition(16, 1).findtext("rhs") == "50"
    assert actions[17].findtext("Str[@sr='arg0']") == "BasicSync Restart"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"9911", "9912"} <= set(project.findtext("pids", "").split(","))
    assert "9912" in project.findtext("tids", "").split(",")


def test_reboot_if_due_checks_uptime_at_five_and_requests_a_restart() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    profile = profiles["Reboot Every 3 Days"]
    window = profile.find("Time[@sr='con0']")
    assert window is not None
    assert tuple(
        window.findtext(part) for part in ("fh", "fm", "th", "tm")
    ) == ("5", "0", "5", "2")
    assert profile.findtext("flags") == "11"
    assert profile.findtext("mid0") == "91"

    task = tasks["Reboot If Due"]
    assert task.findtext("showinnot") == "false"
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "549",
        "1256900802",
        "37",
        "877",
        "38",
        "37",
        "523",
        "38",
    ]

    helper = actions[1].find("Bundle/Vals")
    assert helper is not None
    assert helper.findtext("com.termux.execute.arguments") == "check --uptime %UPS"
    assert helper.findtext("com.termux.tasker.extra.EXECUTABLE") == (
        "/data/data/com.termux/files/home/.shortcuts/tasks/reboot-if-due.sh"
    )
    assert helper.findtext("com.termux.tasker.extra.WAIT_FOR_RESULT") == "true"

    shizuku_missing = actions[2].find("ConditionList/Condition")
    assert shizuku_missing is not None
    assert shizuku_missing.findtext("lhs") == "%result"
    assert shizuku_missing.findtext("op") == "0"
    assert shizuku_missing.findtext("rhs") == "2"

    updater = actions[3]
    assert updater.findtext("Str[@sr='arg0']") == "android.intent.action.MAIN"
    assert updater.findtext("Str[@sr='arg7']") == "com.google.android.gms"
    assert updater.findtext("Str[@sr='arg8']") == (
        "com.google.android.gms.update.SystemUpdateActivity"
    )
    assert updater.find("Int[@sr='arg9']").get("val") == "1"

    failure = actions[5].find("ConditionList/Condition")
    assert failure is not None
    assert failure.findtext("lhs") == "%stdout"
    assert failure.findtext("op") == "4"
    assert failure.findtext("rhs") == "^error"
    assert actions[6].findtext("Str[@sr='arg0']") == "Reboot if due"
    assert actions[6].findtext("Str[@sr='arg1']") == "%stdout"

    test_profile = profiles["Reboot If Due Test"]
    assert (
        test_profile.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.REBOOT_IF_DUE_TEST"
    )
    test_task = tasks["Reboot If Due Test"]
    test_vals = next(
        action for action in test_task.findall("Action")
        if action.findtext("code") == "1256900802"
    ).find("Bundle/Vals")
    assert test_vals is not None
    assert test_vals.findtext("com.termux.execute.arguments") == (
        "check --dry-run --uptime %UPS"
    )

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"93", "94"} <= set(project.findtext("pids", "").split(","))
    assert {"91", "92"} <= set(project.findtext("tids", "").split(","))


def test_tailscale_is_started_on_boot_without_opening_the_app_forever() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    profile = profiles["Tailscale On Boot"]
    assert profile.findtext("Event/code") == "411"
    assert profile.findtext("flags") == "11"
    assert profile.findtext("mid0") == "93"

    task = tasks["Tailscale On Boot"]
    assert task.findtext("showinnot") == "false"
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "30",
        "877",
        "30",
        "877",
        "30",
        "877",
        "30",
        "25",
    ]
    assert [
        action.find("Int[@sr='arg1']").get("val")
        for action in actions
        if action.findtext("code") == "30"
    ] == ["20", "15", "10", "5"]

    connects = [
        action
        for action in actions
        if action.findtext("code") == "877"
        and action.findtext("Str[@sr='arg0']") == "com.tailscale.ipn.CONNECT_VPN"
    ]
    assert len(connects) == 2
    for connect in connects:
        assert connect.findtext("Str[@sr='arg7']") == "com.tailscale.ipn"
        assert connect.findtext("Str[@sr='arg8']") == "com.tailscale.ipn.IPNReceiver"
        assert connect.find("Int[@sr='arg9']").get("val") == "0"

    launch = next(
        action
        for action in actions
        if action.findtext("code") == "877"
        and action.findtext("Str[@sr='arg0']") == "android.intent.action.MAIN"
    )
    assert launch.findtext("Str[@sr='arg7']") == "com.tailscale.ipn"
    assert launch.findtext("Str[@sr='arg8']") == "com.tailscale.ipn.MainActivity"
    assert launch.find("Int[@sr='arg9']").get("val") == "1"

    test_profile = profiles["Tailscale On Boot Test"]
    assert (
        test_profile.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.TAILSCALE_TEST"
    )

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"95", "96"} <= set(project.findtext("pids", "").split(","))
    assert "93" in project.findtext("tids", "").split(",")


def test_tailnet_watchdog_runs_every_five_minutes_and_notifies_on_errors() -> None:
    root = _tracked_root()
    profiles = _by_name(root, "Profile")
    tasks = _by_name(root, "Task")

    profile = profiles["Tailnet Watchdog"]
    window = profile.find("Time[@sr='con0']")
    assert window is not None
    assert tuple(
        window.findtext(part) for part in ("fh", "fm", "rep", "repval", "th", "tm")
    ) == ("0", "0", "2", "5", "23", "59")
    assert profile.findtext("flags") == "11"
    assert profile.findtext("mid0") == "94"

    task = tasks["Tailnet Watchdog Check"]
    assert task.findtext("showinnot") == "false"
    actions = _actions_in_order(task)
    assert [action.findtext("code") for action in actions] == [
        "549",
        "1256900802",
        "37",
        "523",
        "38",
    ]

    helper = actions[1].find("Bundle/Vals")
    assert helper is not None
    assert helper.findtext("com.termux.execute.arguments") == "check"
    assert helper.findtext("com.termux.tasker.extra.EXECUTABLE") == (
        "/data/data/com.termux/files/home/.shortcuts/tasks/tailnet-watchdog.sh"
    )
    assert helper.findtext("com.termux.tasker.extra.WAIT_FOR_RESULT") == "true"
    assert actions[1].find("Int[@sr='arg3']").get("val") == "90"

    error = actions[2].find("ConditionList/Condition")
    assert error is not None
    assert error.findtext("lhs") == "%stdout"
    assert error.findtext("op") == "4"
    assert error.findtext("rhs") == "error"
    assert actions[3].findtext("Str[@sr='arg0']") == "Tailnet watchdog"
    assert actions[3].findtext("Str[@sr='arg1']") == "%stdout"

    test_profile = profiles["Tailnet Watchdog Test"]
    assert (
        test_profile.findtext("Event/Str[@sr='arg0']")
        == "com.chapmanjacobd.phone.TAILNET_WATCHDOG_TEST"
    )
    test_task = tasks["Tailnet Watchdog Test"]
    test_vals = next(
        action for action in test_task.findall("Action")
        if action.findtext("code") == "1256900802"
    ).find("Bundle/Vals")
    assert test_vals is not None
    assert test_vals.findtext("com.termux.execute.arguments") == "check --dry-run"

    project = root.find("Project[@sr='proj0']")
    assert project is not None
    assert {"97", "98"} <= set(project.findtext("pids", "").split(","))
    assert {"94", "95"} <= set(project.findtext("tids", "").split(","))


def test_trigger_backup_removes_the_old_backup_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_BACKUP_ACTION}}": "backup-action",
        },
    )
    args = argparse.Namespace(
        secrets=secrets,
        phone="phone",
        remote="/data/data/com.termux/files/home/.local/state/tasker/backup.xml",
        transport="ssh",
        adb_serial=None,
        wait=0,
    )
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: calls.append(("remove", remote)),
    )
    monkeypatch.setattr(
        tc,
        "broadcast",
        lambda _phone, action, **kwargs: calls.append(("broadcast", action)),
    )
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)

    tc.trigger_backup(args)

    assert calls == [
        ("remove", args.remote),
        ("broadcast", "backup-action"),
    ]


def test_apply_removes_the_shared_handoff_even_with_keep_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1" tv="6.6.20">\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{TASKER_RESTORE_ACTION}}": "restore-action",
            "{{TASKER_RESTORE_TEMP_ID}}": "restore-temp",
        },
    )
    args = _apply_args(tmp_path, tracked, secrets)
    args.no_verify = True
    args.keep_backup = True
    removed: list[str] = []
    monkeypatch.setattr(tc, "upload", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc, "broadcast", lambda *args, **kwargs: None)
    monkeypatch.setattr(tc.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(tc, "persist_live_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tc,
        "remove_remote",
        lambda _phone, remote, **kwargs: removed.append(remote),
    )

    assert tc.cmd_apply(args) == 0

    assert removed == ["/storage/emulated/0/tasker-restore-restore-temp.xml"]


def test_apply_refuses_missing_tokens_even_with_allow_missing(
    tmp_path: Path,
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1">\n<Str>{{MISSING}}</Str>\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(secrets, {})
    args = _apply_args(tmp_path, tracked, secrets)
    args.allow_missing = True

    with pytest.raises(tc.MissingSecretsError, match="missing values"):
        tc.cmd_apply(args)


def test_secrets_prune_removes_tokens_not_in_the_tracked_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1">\n<Str>{{BT_MAC_1}}</Str>\n</TaskerData>\n',
        encoding="utf-8",
    )
    secrets = tmp_path / "secrets.json"
    tc.save_secrets(
        secrets,
        {
            "{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF",
            "{{BT_MAC_2}}": "11:22:33:44:55:66",
        },
    )
    args = argparse.Namespace(
        tracked=tracked,
        secrets=secrets,
        dry_run=False,
    )

    assert tc.cmd_secrets_prune(args) == 0

    assert tc.load_secrets(secrets) == {"{{BT_MAC_1}}": "AA:BB:CC:DD:EE:FF"}
    assert "removed 1 unused secret value(s)" in capsys.readouterr().out


def test_config_diff_ignores_the_project_modification_time(
    tmp_path: Path,
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1">\n'
        '<Project sr="proj0"><mdate>111</mdate></Project>\n'
        "</TaskerData>\n",
        encoding="utf-8",
    )
    current = (
        '<TaskerData sr="" dvi="1">\n'
        '<Project sr="proj0"><mdate>222</mdate></Project>\n'
        "</TaskerData>\n"
    )

    assert tc.config_diff(
        tracked,
        current,
        phone="phone",
        remote="/backup.xml",
    ) == []


@pytest.mark.parametrize(
    "current",
    [
        (
            '<TaskerData sr="" dvi="1">\n<Action>\n'
            '<Int sr="arg2" val="0"/>\n</Action>\n</TaskerData>\n'
        ),
        (
            '<TaskerData sr="" dvi="1">\n<Action>\n'
            '<Int val="0" sr="arg2" />\n</Action>\n</TaskerData>\n'
        ),
    ],
    ids=["empty-element-spacing", "attribute-order"],
)
def test_config_diff_ignores_xml_serialization(
    tmp_path: Path, current: str
) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1">\n<Action>\n<Int sr="arg2" val="0" />\n'
        "</Action>\n</TaskerData>\n",
        encoding="utf-8",
    )

    assert tc.config_diff(
        tracked,
        current,
        phone="phone",
        remote="/backup.xml",
    ) == []


def test_config_diff_reports_a_changed_value(tmp_path: Path) -> None:
    tracked = tmp_path / "tasker.xml"
    tracked.write_text(
        '<TaskerData sr="" dvi="1">\n<Action>\n<Int sr="arg2" val="0"/>\n'
        "</Action>\n</TaskerData>\n",
        encoding="utf-8",
    )
    current = (
        '<TaskerData sr="" dvi="1">\n<Action>\n<Int sr="arg2" val="1"/>\n'
        "</Action>\n</TaskerData>\n"
    )

    diff = tc.config_diff(
        tracked,
        current,
        phone="phone",
        remote="/backup.xml",
    )

    assert any('val="1"' in line for line in diff)
