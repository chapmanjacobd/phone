# 0BSD (BSD Zero Clause)

"""Tests for the safe Android configuration snapshot."""

from __future__ import annotations


def test_parse_package_names(snap) -> None:
    text = "package:com.google.android.ims\npackage:com.termux\n"

    assert snap.parse_package_names(text) == {
        "com.google.android.ims",
        "com.termux",
    }


def test_parse_installers(snap) -> None:
    text = (
        "package:com.whatsapp  installer=com.android.vending\n"
        "package:com.termux  installer=dev.imranr.obtainium.fdroid\n"
        "package:cn.wps.xiaomi.abroad.lite  installer=null\n"
    )

    assert snap.parse_installers(text) == {
        "com.whatsapp": "com.android.vending",
        "com.termux": "dev.imranr.obtainium.fdroid",
        "cn.wps.xiaomi.abroad.lite": "null",
    }


def test_build_app_files_splits_by_installer_and_collects_disabled(snap) -> None:
    installer_packages = (
        "package:com.android.deskclock  installer=null\n"
        "package:com.google.android.ims  installer=com.android.vending\n"
        "package:com.whatsapp  installer=com.android.vending\n"
        "package:com.termux  installer=dev.imranr.obtainium.fdroid\n"
        "package:cn.wps.xiaomi.abroad.lite  installer=null\n"
    )
    system_packages = (
        "package:com.android.deskclock\npackage:com.google.android.ims\n"
    )
    disabled_packages = "package:com.google.android.ims\n"
    system_all = (
        "package:com.android.deskclock\n"
        "package:com.google.android.ims\n"
        "package:com.android.virtualization.terminal\n"
    )

    assert snap.build_app_files(
        installer_packages, system_packages, disabled_packages, system_all
    ) == {
        "apps-system.txt": "com.android.deskclock\n",
        "apps-disabled.txt": "com.google.android.ims\n",
        "apps-system-uninstalled.txt": "com.android.virtualization.terminal\n",
        "apps-com.android.vending.txt": "com.whatsapp\n",
        "apps-dev.imranr.obtainium.fdroid.txt": "com.termux\n",
        "apps-unknown.txt": "cn.wps.xiaomi.abroad.lite\n",
    }


def test_settings_keep_only_allowlisted_keys(snap) -> None:
    text = (
        "android_id=c68a459a5273b58d\n"
        "font_scale=1.1\n"
        "miui_noise=1\n"
        "time_12_24=24\n"
    )

    assert snap.parse_settings(text, {"font_scale", "time_12_24"}) == (
        "font_scale\t1.1\n"
        "time_12_24\t24\n"
    )


def test_settings_escape_tabs_and_newlines(snap) -> None:
    text = "font_scale=1.1\tlarge\n"

    assert (
        snap.parse_settings(text, {"font_scale"})
        == "font_scale\t1.1\\tlarge\n"
    )


def test_quick_settings_tiles_preserve_order(snap) -> None:
    assert (
        snap.parse_quick_settings_tiles(
            "wifi,cell,custom(com.foo/.Tile),wifi"
        )
        == "wifi\ncell\ncustom(com.foo/.Tile)\n"
    )


def test_roles_are_sorted_and_blank_holders_dropped(snap) -> None:
    text = (
        "999\tandroid.app.role.BROWSER\tcom.android.chrome\n"
        "0\tandroid.app.role.SMS\tcom.google.android.apps.messaging\n"
        "0\tandroid.app.role.NOTES\t\n"
    )

    assert snap.parse_roles(text) == (
        "0\tandroid.app.role.SMS\tcom.google.android.apps.messaging\n"
        "999\tandroid.app.role.BROWSER\tcom.android.chrome\n"
    )


def test_split_sections(snap) -> None:
    output = (
        "@@SNAPSHOT PACKAGES_SYSTEM\n"
        "package:com.android.deskclock\n"
        "@@SNAPSHOT SETTINGS_SYSTEM\n"
        "font_scale=1.1\n"
    )

    assert snap.split_sections(output) == {
        "PACKAGES_SYSTEM": "package:com.android.deskclock",
        "SETTINGS_SYSTEM": "font_scale=1.1",
    }


def test_capture_writes_every_tracked_file(snap) -> None:
    sections = [
        "@@SNAPSHOT PACKAGES_INSTALLER",
        "package:com.whatsapp  installer=com.android.vending",
        "@@SNAPSHOT PACKAGES_SYSTEM",
        "@@SNAPSHOT PACKAGES_DISABLED",
        "@@SNAPSHOT PACKAGES_SYSTEM_ALL",
        "package:com.android.virtualization.terminal",
        "@@SNAPSHOT SETTINGS_SYSTEM",
        "font_scale=1.1",
        "@@SNAPSHOT SETTINGS_SECURE",
        "sysui_qs_tiles=wifi,cell",
        "@@SNAPSHOT SETTINGS_GLOBAL",
        "cached_apps_freezer=disabled",
        "private_dns_mode=opportunistic",
        "@@SNAPSHOT ROLES",
        "0\tandroid.app.role.SMS\tcom.google.android.apps.messaging",
    ]

    files = snap.capture("\n".join(sections) + "\n")

    assert sorted(files) == [
        "apps-com.android.vending.txt",
        "apps-disabled.txt",
        "apps-system-uninstalled.txt",
        "apps-system.txt",
        "quick-settings-tiles.txt",
        "roles.tsv",
        "settings-global.tsv",
        "settings-secure.tsv",
        "settings-system.tsv",
    ]
    assert files["apps-com.android.vending.txt"] == "com.whatsapp\n"
    assert files["apps-system.txt"] == ""
    assert files["apps-disabled.txt"] == ""
    assert (
        files["apps-system-uninstalled.txt"]
        == "com.android.virtualization.terminal\n"
    )
    assert files["settings-system.tsv"] == "font_scale\t1.1\n"
    assert files["settings-global.tsv"] == (
        "cached_apps_freezer\tdisabled\n"
        "private_dns_mode\topportunistic\n"
    )
    assert files["quick-settings-tiles.txt"] == "wifi\ncell\n"
