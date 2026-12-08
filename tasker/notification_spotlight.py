#!/usr/bin/env python3
# 0BSD (BSD Zero Clause)
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "Appium-Python-Client>=4.0",
#     "selenium>=4.20",
# ]
# ///
"""Turn off HyperOS Notification spotlight per app through Appium/UiAutomator2.

Notification spotlight is the per-app lock-screen/Hyper Island notification
style. Its state lives in SystemUI's private ``app_notification`` preferences
as ``<package>_focus`` and defaults to on. The Settings app is the only
rootless writer, through Settings > Notifications & status bar > App
notifications. This helper opens each app's notification page, finds the
Notification spotlight switch, and turns it off.

Prerequisites:

    npm install -g appium appium-uiautomator2-driver
    appium driver install uiautomator2

The phone must be unlocked and reachable over adb (USB or wireless debugging).
With no package arguments, every third-party package is visited:

    uv run tasker/notification_spotlight.py --udid 192.168.1.15:38063

Limit or target packages:

    uv run tasker/notification_spotlight.py com.whatsapp org.jitsi.meet
    uv run tasker/notification_spotlight.py --limit 10

Use ``--dry-run`` to report the current switches without changing them.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

APPIUM_PACKAGES = (
    "io.appium.settings",
    "io.appium.uiautomator2.server",
    "io.appium.uiautomator2.server.test",
)
SETTINGS_PACKAGE = "com.android.settings"
SETTINGS_ACTIVITY = ".Settings"
NOTIFICATION_SETTINGS_ACTION = "android.settings.APP_NOTIFICATION_SETTINGS"
APP_PACKAGE_EXTRA = "android.provider.extra.APP_PACKAGE"
SPOTLIGHT_TEXT = "Notification spotlight"
LOGGER = logging.getLogger("notification_spotlight")


def parse_adb_devices(output: str) -> list[str]:
    """Return the serial numbers of adb devices in the ``device`` state."""
    devices = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


def run(
    command: list[str],
    *,
    check: bool = True,
    timeout: float = 120,
) -> subprocess.CompletedProcess[str]:
    """Run a host command and return its result."""
    LOGGER.debug("run: %s", " ".join(command))
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        raise SystemExit(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stderr.strip()}"
        )
    return result


def select_device(udid: str | None) -> str:
    """Return the adb serial to use, preferring a TCP wireless-debugging entry."""
    if udid is not None:
        return udid
    result = run(["adb", "devices"], check=False)
    devices = list(dict.fromkeys(parse_adb_devices(result.stdout)))
    if not devices:
        raise SystemExit("no adb device in the 'device' state; connect the phone")
    tcp = [device for device in devices if ":" in device and "._adb-tls" not in device]
    if len(tcp) == 1:
        return tcp[0]
    if len(devices) == 1:
        return devices[0]
    if tcp:
        LOGGER.warning("multiple adb devices; using %s", tcp[0])
        return tcp[0]
    raise SystemExit(f"multiple adb devices; pass --udid: {', '.join(devices)}")


def third_party_packages(udid: str) -> list[str]:
    """Return the installed third-party packages."""
    result = run(
        ["adb", "-s", udid, "shell", "pm", "list", "packages", "-3"],
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            "could not list packages: "
            f"{(result.stderr or result.stdout).strip()}"
        )
    packages = {
        line.removeprefix("package:").strip()
        for line in result.stdout.splitlines()
        if line.startswith("package:")
    }
    return sorted(packages)


def stay_on(udid: str) -> str | None:
    """Return the current stay-awake-while-plugged-in value."""
    result = run(
        [
            "adb",
            "-s",
            udid,
            "shell",
            "settings",
            "get",
            "global",
            "stay_on_while_plugged_in",
        ],
        check=False,
    )
    value = result.stdout.strip()
    return value if value.isdigit() else None


def keep_screen_on(udid: str) -> str | None:
    """Enable stay-awake and return the previous value."""
    previous = stay_on(udid)
    LOGGER.info("Keeping the screen on while plugged in")
    run(["adb", "-s", udid, "shell", "svc", "power", "stayon", "true"], check=False)
    return previous


def restore_screen_timeout(udid: str, previous: str | None) -> None:
    """Restore the previous stay-awake setting."""
    if previous is not None:
        run(
            [
                "adb",
                "-s",
                udid,
                "shell",
                "settings",
                "put",
                "global",
                "stay_on_while_plugged_in",
                previous,
            ],
            check=False,
        )
    else:
        run(
            ["adb", "-s", udid, "shell", "svc", "power", "stayon", "false"],
            check=False,
        )


def open_notification_settings(udid: str, package: str) -> None:
    """Open the app notification settings page for *package*.

    ``FLAG_ACTIVITY_CLEAR_TOP`` makes the existing Settings page reload with the
    new package. Without it the activity keeps showing the previous app.
    """
    run(
        [
            "adb",
            "-s",
            udid,
            "shell",
            "am",
            "start",
            "-W",
            "-f",
            "0x04000000",
            "-a",
            NOTIFICATION_SETTINGS_ACTION,
            "--es",
            APP_PACKAGE_EXTRA,
            package,
        ],
        check=False,
        timeout=30,
    )


def go_back(udid: str) -> None:
    """Leave the notification page so the next app opens cleanly."""
    run(["adb", "-s", udid, "shell", "input", "keyevent", "4"], check=False)


def appium_ready(url: str, *, timeout: float = 1.0) -> bool:
    """Return whether an Appium server responds as ready."""
    try:
        with urllib.request.urlopen(
            f"{url.rstrip('/')}/status", timeout=timeout
        ) as response:
            return b'"ready":true' in response.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for_appium(url: str, *, timeout: float = 30.0) -> bool:
    """Wait for an Appium server to become ready."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if appium_ready(url):
            return True
        time.sleep(0.2)
    return False


@contextmanager
def appium_server(
    appium: str,
    *,
    url: str | None,
    port: int,
):
    """Yield an Appium base URL, starting a server when needed."""
    if url is not None:
        base_url = url.rstrip("/")
        if not wait_for_appium(base_url, timeout=5):
            raise SystemExit(f"Appium is not ready at {base_url}")
        yield base_url
        return

    base_url = f"http://127.0.0.1:{port}"
    if appium_ready(base_url):
        LOGGER.info("Using existing Appium at %s", base_url)
        yield base_url
        return

    LOGGER.info("Starting Appium on %s", base_url)
    process = subprocess.Popen(
        [appium, "--port", str(port), "--log-level", "error"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.5)
        if process.poll() is not None:
            raise SystemExit("Appium exited before becoming ready")
        if not wait_for_appium(base_url):
            raise SystemExit("Appium did not become ready")
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def check_adb() -> None:
    """Fail if adb is not in PATH."""
    if shutil.which("adb") is None:
        raise SystemExit("adb is not in PATH")


def check_prereqs(appium: str, appium_url: str | None) -> None:
    """Check adb and the Appium UiAutomator2 driver."""
    check_adb()
    if appium_url is not None:
        return
    if shutil.which(appium) is None:
        raise SystemExit(
            f"{appium!r} is not in PATH; install it with:\n"
            "  npm install -g appium appium-uiautomator2-driver\n"
            "  appium driver install uiautomator2"
        )
    result = run([appium, "driver", "list", "--installed", "--json"], check=False)
    output = result.stdout.strip() or result.stderr.strip()
    try:
        drivers = json.loads(output)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"could not read Appium driver list: {exc}") from exc
    if not isinstance(drivers, dict) or "uiautomator2" not in drivers:
        raise SystemExit(
            "Appium's uiautomator2 driver is not installed; run:\n"
            "  appium driver install uiautomator2"
        )


def create_driver(base_url: str, udid: str):
    """Create and configure an Appium UiAutomator2 session."""
    from appium import webdriver
    from appium.options.android import UiAutomator2Options

    options = UiAutomator2Options()
    options.platform_name = "Android"
    options.automation_name = "UiAutomator2"
    options.device_name = udid
    options.udid = udid
    options.no_reset = True
    options.set_capability("appium:appPackage", SETTINGS_PACKAGE)
    options.set_capability("appium:appActivity", SETTINGS_ACTIVITY)
    options.set_capability("appium:shouldTerminateApp", False)
    options.set_capability("appium:uiautomator2ServerInstallTimeout", 120000)
    options.set_capability("appium:adbExecTimeout", 60000)
    options.set_capability("appium:newCommandTimeout", 120)

    driver = webdriver.Remote(base_url, options=options)
    driver.update_settings(
        {"waitForIdleTimeout": 0, "actionAcknowledgmentTimeout": 0}
    )
    return driver


def find_spotlight_switch(driver):
    """Return the Notification spotlight switch, or ``None``."""
    from appium.webdriver.common.appiumby import AppiumBy

    elements = driver.find_elements(
        AppiumBy.XPATH,
        "//android.widget.Switch"
        f"[contains(@content-desc, '{SPOTLIGHT_TEXT}')]",
    )
    return elements[0] if elements else None


def notification_page_loaded(driver) -> bool:
    """Return whether the app notification settings page is visible."""
    from appium.webdriver.common.appiumby import AppiumBy

    if driver.find_elements(AppiumBy.XPATH, "//*[@text='Show notifications']"):
        return True
    return find_spotlight_switch(driver) is not None


def disable_spotlight(driver, wait, package: str, *, dry_run: bool) -> str:
    """Turn off the spotlight switch for *package* and return a status word."""
    from selenium.common.exceptions import TimeoutException

    try:
        wait.until(lambda current: notification_page_loaded(current))
    except TimeoutException:
        return "unsupported"

    switch = find_spotlight_switch(driver)
    if switch is None:
        return "unsupported"
    if switch.get_attribute("enabled") == "false":
        return "switch-disabled"
    if switch.get_attribute("clickable") == "false":
        return "switch-disabled"
    if switch.get_attribute("checked") != "true":
        return "already-off"
    if dry_run:
        return "would-disable"

    switch.click()
    try:
        wait.until(
            lambda current: (
                (current_switch := find_spotlight_switch(current)) is not None
                and current_switch.get_attribute("checked") == "false"
            )
        )
    except TimeoutException:
        return "error|not-changed"
    return "disabled"


def cleanup_appium(udid: str, mode: str) -> None:
    """Stop or uninstall Appium's helper packages."""
    if mode == "none":
        return
    run(
        [
            "adb",
            "-s",
            udid,
            "shell",
            "cmd",
            "notification",
            "disallow_listener",
            "io.appium.settings/io.appium.settings.NLService",
            "0",
        ],
        check=False,
    )
    for ime in ("AppiumIME", "EmptyIME", "UnicodeIME"):
        run(
            [
                "adb",
                "-s",
                udid,
                "shell",
                "ime",
                "disable",
                f"io.appium.settings/.{ime}",
            ],
            check=False,
        )
    if mode == "uninstall":
        for package in APPIUM_PACKAGES:
            run(["adb", "-s", udid, "uninstall", package], check=False)
        return
    for package in APPIUM_PACKAGES[:2]:
        run(
            ["adb", "-s", udid, "shell", "am", "force-stop", package],
            check=False,
        )


def set_spotlight(
    *,
    udid: str,
    packages: list[str],
    url: str,
    timeout: float,
    dry_run: bool,
) -> int:
    """Visit each package and turn its spotlight switch off."""
    from selenium.common.exceptions import WebDriverException
    from selenium.webdriver.support.ui import WebDriverWait

    try:
        driver = create_driver(url, udid)
    except WebDriverException as exc:
        message = str(exc)
        if (
            "INSTALL_FAILED_USER_RESTRICTED" in message
            or "Install canceled by user" in message
        ):
            raise SystemExit(
                "Android blocked the UiAutomator2 server install. Unlock the "
                "phone, enable Developer options > Install via USB, and accept "
                "the install prompt when Appium starts. Then rerun this command."
            ) from exc
        raise

    counts = {
        "disabled": 0,
        "would-disable": 0,
        "already-off": 0,
        "unsupported": 0,
        "switch-disabled": 0,
        "error": 0,
    }
    try:
        wait = WebDriverWait(driver, timeout, poll_frequency=0.1)
        for index, package in enumerate(packages, start=1):
            open_notification_settings(udid, package)
            result = disable_spotlight(driver, wait, package, dry_run=dry_run)
            key = result.split("|", 1)[0]
            counts[key] = counts.get(key, 0) + 1
            print(f"{result}|{package}", flush=True)
            if key == "error":
                LOGGER.warning("could not change %s", package)
            elif key == "unsupported":
                LOGGER.info("%s has no Notification spotlight switch", package)
            LOGGER.debug("%d/%d %s", index, len(packages), package)
            time.sleep(0.1)
    finally:
        go_back(udid)
        driver.quit()

    print(
        "summary"
        f"|disabled={counts['disabled']}"
        f"|would_disable={counts['would-disable']}"
        f"|already_off={counts['already-off']}"
        f"|unsupported={counts['unsupported']}"
        f"|switch_disabled={counts['switch-disabled']}"
        f"|errors={counts['error']}",
        flush=True,
    )
    return 1 if counts["error"] else 0


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "packages",
        nargs="*",
        help="packages to process (default: every third-party package)",
    )
    parser.add_argument("--udid", help="adb serial (default: the connected device)")
    parser.add_argument(
        "--appium-url",
        help="reuse an Appium server, e.g. http://127.0.0.1:4723",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=4723,
        help="port for a self-started Appium server (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="seconds to wait for each Settings page (default: %(default)s)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="stop after this many packages (default: no limit)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report the switches without changing them",
    )
    parser.add_argument(
        "--appium",
        default="appium",
        help="Appium executable (default: %(default)s)",
    )
    parser.add_argument(
        "--no-stay-awake",
        action="store_true",
        help="do not set svc power stayon true while visiting apps",
    )
    parser.add_argument(
        "--cleanup",
        choices=("stop", "uninstall", "none"),
        default="stop",
        help=(
            "after the run: stop Appium helpers (default), uninstall the "
            "helper APKs, or leave them running"
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase log verbosity (-v info, -vv debug)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the Notification spotlight workflow."""
    args = build_parser().parse_args(argv)
    level = logging.WARNING
    if args.verbose == 1:
        level = logging.INFO
    elif args.verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")
    logging.getLogger("selenium").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    check_prereqs(args.appium, args.appium_url)
    udid = select_device(args.udid)
    packages = args.packages or third_party_packages(udid)
    if args.limit:
        packages = packages[: args.limit]
    if not packages:
        print("summary|disabled=0|would_disable=0|already_off=0|unsupported=0|switch_disabled=0|errors=0")
        return 0

    previous_stay_on: str | None = None
    try:
        if not args.no_stay_awake:
            previous_stay_on = keep_screen_on(udid)
        with appium_server(
            args.appium, url=args.appium_url, port=args.port
        ) as url:
            return set_spotlight(
                udid=udid,
                packages=packages,
                url=url,
                timeout=args.timeout,
                dry_run=args.dry_run,
            )
    finally:
        cleanup_appium(udid, args.cleanup)
        if not args.no_stay_awake:
            restore_screen_timeout(udid, previous_stay_on)


if __name__ == "__main__":
    raise SystemExit(main())
