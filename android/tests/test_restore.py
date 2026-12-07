# 0BSD (BSD Zero Clause)

"""Tests for replaying the tracked Android configuration."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def commands(restore, tracked_dir: Path) -> list[str]:
    return [step.command for step in restore.build_plan(tracked_dir)]


def test_plan_contains_expected_commands(restore, tracked_dir: Path) -> None:
    plan = [
        step.command
        for step in restore.build_plan(tracked_dir, only=set(restore.CATEGORIES))
    ]

    assert "pm disable-user --user 0 com.google.android.ims" in plan
    assert (
        "pm uninstall -k --user 0 com.android.virtualization.terminal" in plan
    )
    assert "settings put system font_scale 1.1" in plan
    assert "settings put system time_12_24 24" in plan
    assert "settings put global cached_apps_freezer disabled" in plan
    assert "settings put global private_dns_mode opportunistic" in plan
    assert "settings put secure accessibility_enabled 1" in plan
    assert (
        "settings put secure enabled_accessibility_services com.a/.Svc" in plan
    )
    assert "settings put secure enabled_notification_listeners com.c/.Nls" in plan
    assert (
        "settings put secure default_input_method "
        "com.google.android.inputmethod.latin/"
        "com.android.inputmethod.latin.LatinIME" in plan
    )
    assert (
        "settings put secure enabled_input_methods "
        "com.google.android.inputmethod.latin/"
        "com.android.inputmethod.latin.LatinIME" in plan
    )
    assert (
        "cmd role add-role-holder --user 0 android.app.role.SMS "
        "com.google.android.apps.messaging" in plan
    )
    assert (
        "cmd role add-role-holder --user 999 android.app.role.BROWSER "
        "com.android.chrome" in plan
    )
    assert (
        "cmd statusbar set-tiles 'wifi,cell,custom(com.foo/.Tile)'" in plan
    )


def test_plan_does_not_restore_removed_categories(
    restore, tracked_dir: Path
) -> None:
    plan = commands(restore, tracked_dir)

    assert not any(command.startswith("cmd appops") for command in plan)
    assert not any(command.startswith("dumpsys deviceidle") for command in plan)
    assert not any(command.startswith("cmd overlay") for command in plan)
    assert not any(command.startswith("cmd uimode") for command in plan)


def test_package_state_is_opt_in(restore, tracked_dir: Path) -> None:
    assert not any(step.category == "packages" for step in restore.build_plan(tracked_dir))

    packages = restore.build_plan(tracked_dir, only={"packages"})

    assert [step.command for step in packages] == [
        "pm disable-user --user 0 com.google.android.ims",
        "pm uninstall -k --user 0 com.android.virtualization.terminal",
    ]


def test_plan_deletes_null_settings(restore, tracked_dir: Path) -> None:
    assert "settings delete secure adaptive_sleep" in commands(restore, tracked_dir)


def test_plan_shell_quotes_values_with_spaces(
    restore, tmp_path: Path
) -> None:
    (tmp_path / "settings-secure.tsv").write_text(
        "assistant\ta b\n", encoding="utf-8"
    )

    assert commands(restore, tmp_path) == [
        "settings put secure assistant 'a b'"
    ]


def test_plan_skips_keys_outside_the_allowlist(
    restore, tmp_path: Path
) -> None:
    (tmp_path / "settings-system.tsv").write_text(
        "font_scale\t1.1\nandroid_id\tc68a459a5273b58d\n", encoding="utf-8"
    )

    assert commands(restore, tmp_path) == ["settings put system font_scale 1.1"]


def test_only_limits_the_plan(restore, tracked_dir: Path) -> None:
    plan = restore.build_plan(tracked_dir, only={"roles"})

    assert [step.category for step in plan] == ["roles", "roles"]


def test_apply_runs_one_script_and_reports_success(restore, tracked_dir: Path) -> None:
    plan = restore.build_plan(tracked_dir)
    seen: list[str] = []

    def fake_run(script: str):
        seen.append(script)
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="\n".join(
                f"@@RC {index} 0" for index in range(len(plan))
            )
            + "\n",
            stderr="",
        )

    results = restore.run_plan(plan, fake_run)

    assert len(seen) == 1
    assert all(result.returncode == 0 for result in results)
    assert "set +e" in seen[0]
    assert "cmd role add-role-holder --user 0 android.app.role.SMS" in seen[0]


def test_apply_reports_failed_commands(restore, tracked_dir: Path) -> None:
    plan = restore.build_plan(tracked_dir, only={"tiles"})

    def fake_run(script: str):
        return subprocess.CompletedProcess(
            args=[], returncode=0, stdout="@@RC 0 1\n", stderr=""
        )

    results = restore.run_plan(plan, fake_run)

    assert results[0].step.command == (
        "cmd statusbar set-tiles 'wifi,cell,custom(com.foo/.Tile)'"
    )
    assert results[0].returncode == 1


def test_main_dry_run_prints_commands_without_running(
    restore, tracked_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    def fail(*args, **kwargs):
        raise AssertionError("restore must not touch the device without --apply")

    monkeypatch.setattr(restore, "run_remote", fail)

    assert restore.main(["--input", str(tracked_dir)]) == 0

    output = capsys.readouterr()
    assert "settings put system font_scale 1.1" in output.out
    assert "dry run" in output.err


def test_main_apply_uses_run_remote(
    restore, tracked_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    scripts: list[str] = []

    def fake_run(script: str, **kwargs):
        scripts.append(script)
        return subprocess.CompletedProcess(
            args=[], returncode=0, stdout="@@RC 0 0\n", stderr=""
        )

    monkeypatch.setattr(restore, "run_remote", fake_run)

    assert restore.main(["--input", str(tracked_dir), "--apply", "--only", "tiles"]) == 0

    assert len(scripts) == 1
    assert "cmd statusbar set-tiles" in scripts[0]
