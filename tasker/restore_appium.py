#!/usr/bin/env python3
# SPDX-License-Identifier: WTFPL
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "Appium-Python-Client>=4.0",
#     "selenium>=4.20",
# ]
# ///
"""Fast Tasker full-backup restore through Appium/UiAutomator2.

This is the host-side development loop. It renders ``tasker/tasker.xml`` with
``secrets.json``, pushes the backup over adb, and drives Tasker's
``Data > Restore`` screen through Appium's UiAutomator2 driver. The phone-side
rish path is in ``restore.py``.

Prerequisites:

    npm install -g appium appium-uiautomator2-driver
    appium driver install uiautomator2

The first session installs the UiAutomator2 server APKs on the phone; Android
may ask you to allow that install. Run from the repo:

    uv run tasker/restore_appium.py
    uv run tasker/restore_appium.py path/to/backup.xml

Use ``--appium-url`` to reuse an already running Appium server.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

TASKER_DIR = Path(__file__).resolve().parent
TRACKED = TASKER_DIR / "tasker.xml"
TASKER_PACKAGE = "net.dinglisch.android.taskerm"
TASKER_MAIN_ACTIVITY = "net.dinglisch.android.taskerm.Tasker"
REMOTE_BACKUP = "/storage/emulated/0/tasker-restore.xml"
APPIUM_PACKAGES = (
    "io.appium.settings",
    "io.appium.uiautomator2.server",
    "io.appium.uiautomator2.server.test",
)
LOGGER = logging.getLogger(__name__)


def parse_adb_devices(output: str) -> list[str]:
    """Return the serial numbers of adb devices in the ``device`` state."""
    devices = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


def xpath_text(text: str, *, contains: bool = False) -> str:
    """Build an XPath for a node's text."""
    if "'" in text:
        literal = f'"{text}"'
    else:
        literal = f"'{text}'"
    if contains:
        return f"//*[contains(@text, {literal})]"
    return f"//*[@text={literal}]"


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


def prepare_backup(source: Path | None) -> tuple[Path, bool]:
    """Render or validate a full backup and return its path and cleanup flag."""
    cleanup = False
    if source is None:
        with tempfile.NamedTemporaryFile(
            prefix="tasker-restore-", suffix=".xml", delete=False
        ) as handle:
            local = Path(handle.name)
        run(
            [
                sys.executable,
                str(TASKER_DIR / "tasker.py"),
                "render",
                str(TRACKED),
                "-o",
                str(local),
            ],
            timeout=30,
        )
        cleanup = True
    else:
        local = source.expanduser().resolve()

    if not local.is_file():
        raise SystemExit(f"{local} does not exist")
    text = local.read_text(encoding="utf-8")
    if "{{" in text:
        raise SystemExit(f"{local} still contains secret tokens; render it first")
    if "<TaskerData" not in text:
        raise SystemExit(f"{local} is not a full Tasker data backup")
    return local, cleanup


def select_device(udid: str | None) -> str:
    """Return the adb serial to use."""
    if udid is not None:
        return udid
    result = run(["adb", "devices"])
    devices = parse_adb_devices(result.stdout)
    if not devices:
        raise SystemExit("no adb device in the 'device' state; connect the phone")
    if len(devices) > 1:
        raise SystemExit(
            f"multiple adb devices; pass --udid: {', '.join(devices)}"
        )
    return devices[0]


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


def disable_appium_services(udid: str) -> None:
    """Disable the helper's notification listener and input methods.

    Appium enables these services and leaves them enabled after a session, so
    the system can restart the process after a reboot even without a boot
    receiver.
    """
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


def installed_appium_packages(udid: str) -> set[str]:
    """Return the Appium helper packages that are installed on the device."""
    result = run(
        ["adb", "-s", udid, "shell", "pm", "list", "packages"],
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            "could not list installed packages: "
            f"{(result.stderr or result.stdout).strip()}"
        )
    installed = {
        line.removeprefix("package:").strip()
        for line in result.stdout.splitlines()
        if line.startswith("package:")
    }
    return installed & set(APPIUM_PACKAGES)


def uninstall_appium(udid: str) -> set[str]:
    """Uninstall the Appium helper packages and return any still installed."""
    installed = installed_appium_packages(udid)
    for package in APPIUM_PACKAGES:
        if package not in installed:
            LOGGER.debug("%s is not installed", package)
            continue
        result = run(["adb", "-s", udid, "uninstall", package], check=False)
        output = (result.stdout or result.stderr).strip()
        if result.returncode != 0 or "Failure" in output:
            LOGGER.warning("Could not uninstall %s: %s", package, output)
        else:
            LOGGER.info("Uninstalled %s", package)

    remaining = installed_appium_packages(udid)
    if remaining:
        LOGGER.error("Still installed: %s", ", ".join(sorted(remaining)))
    else:
        LOGGER.info("No Appium helper packages are installed")
    return remaining


def cleanup_appium(udid: str, mode: str) -> None:
    """Stop or uninstall Appium's helper packages.

    ``io.appium.settings`` requests READ_SMS, background location, Bluetooth,
    RECORD_AUDIO, and other sensitive permissions, and it exports unprotected
    receivers. Stop its foreground service and system-bound services after each
    run, or uninstall the helpers when the development loop is finished.
    """
    if mode == "none":
        return
    disable_appium_services(udid)
    if mode == "uninstall":
        uninstall_appium(udid)
        return
    for package in APPIUM_PACKAGES[:2]:
        run(
            ["adb", "-s", udid, "shell", "am", "force-stop", package],
            check=False,
        )
    LOGGER.info("Stopped Appium helper processes and disabled its listener/IME")


def appium_ready(url: str, *, timeout: float = 1.0) -> bool:
    """Return whether an Appium server responds as ready."""
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/status", timeout=timeout) as response:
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


def create_driver(base_url: str, udid: str, timeout: float):
    """Create and configure an Appium UiAutomator2 session."""
    from appium import webdriver
    from appium.options.android import UiAutomator2Options

    options = UiAutomator2Options()
    options.platform_name = "Android"
    options.automation_name = "UiAutomator2"
    options.device_name = udid
    options.udid = udid
    options.no_reset = True
    options.set_capability("appium:appPackage", TASKER_PACKAGE)
    options.set_capability("appium:appActivity", TASKER_MAIN_ACTIVITY)
    options.set_capability("appium:uiautomator2ServerInstallTimeout", 120000)
    options.set_capability("appium:adbExecTimeout", 60000)
    options.set_capability("appium:newCommandTimeout", 120)

    driver = webdriver.Remote(base_url, options=options)
    driver.update_settings(
        {"waitForIdleTimeout": 0, "actionAcknowledgmentTimeout": 0}
    )
    return driver


def restore(driver, wait, remote_backup: str) -> None:
    """Drive Tasker's restore UI through Appium."""
    from appium.webdriver.common.appiumby import AppiumBy
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.support import expected_conditions as EC

    def wait_text(text: str, *, contains: bool = False):
        return wait.until(
            EC.presence_of_element_located((AppiumBy.XPATH, xpath_text(text, contains=contains)))
        )

    driver.activate_app(TASKER_PACKAGE)
    try:
        wait_text("PROFILES")
    except TimeoutException:
        driver.press_keycode(4)
        wait_text("PROFILES")

    driver.find_element(
        AppiumBy.XPATH, "//*[@content-desc='More options']"
    ).click()
    wait_text("Data").click()
    wait_text("Restore").click()
    wait_text("User Local Backup").click()

    field = wait.until(
        EC.presence_of_element_located(
            (AppiumBy.XPATH, "//*[contains(@resource-id, 'edittext')]")
        )
    )
    field.click()
    field.clear()
    field.send_keys(remote_backup)
    driver.execute_script("mobile: performEditorAction", {"action": "done"})
    wait_text("This will overwrite existing data.", contains=True)
    wait_text("OK").click()

    wait_text("PROFILES")
    save = driver.find_elements(AppiumBy.XPATH, "//*[@content-desc='Save & Apply']")
    if save:
        save[0].click()
        wait_text("PROFILES")


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "backup",
        nargs="?",
        type=Path,
        help="full backup to restore (default: render tasker/tasker.xml)",
    )
    parser.add_argument("--udid", help="adb serial (default: the only device)")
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
        default=30.0,
        help="seconds to wait for each UI step (default: %(default)s)",
    )
    parser.add_argument(
        "--appium",
        default="appium",
        help="Appium executable (default: %(default)s)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="render the backup and print its path without changing the phone",
    )
    parser.add_argument(
        "--no-stay-awake",
        action="store_true",
        help="do not set svc power stayon true while restoring",
    )
    parser.add_argument(
        "--cleanup",
        choices=("stop", "uninstall", "none"),
        default="stop",
        help=(
            "after restoring: stop Appium helpers (default), uninstall the "
            "helper APKs, or leave them running"
        ),
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="uninstall the Appium helper APKs over adb and exit",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="log host commands and Appium steps",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the Appium restore workflow."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )
    logging.getLogger("selenium").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    if args.uninstall:
        check_adb()
        remaining = uninstall_appium(select_device(args.udid))
        if remaining:
            raise SystemExit(
                "could not uninstall Appium helper packages: "
                + ", ".join(sorted(remaining))
            )
        return 0

    source = args.backup.expanduser().resolve() if args.backup else None
    if source is not None and not source.is_file():
        raise SystemExit(f"{source} does not exist")
    local, cleanup = prepare_backup(source)
    udid: str | None = None
    previous_stay_on: str | None = None
    try:
        if args.dry_run:
            print(local)
            return 0

        check_prereqs(args.appium, args.appium_url)
        udid = select_device(args.udid)
        if not args.no_stay_awake:
            previous_stay_on = keep_screen_on(udid)
        LOGGER.info("Pushing backup to %s", REMOTE_BACKUP)
        run(["adb", "-s", udid, "push", str(local), REMOTE_BACKUP])

        from selenium.common.exceptions import WebDriverException
        from selenium.webdriver.support.ui import WebDriverWait

        with appium_server(args.appium, url=args.appium_url, port=args.port) as url:
            try:
                driver = create_driver(url, udid, args.timeout)
            except WebDriverException as exc:
                message = str(exc)
                if (
                    "INSTALL_FAILED_USER_RESTRICTED" in message
                    or "Install canceled by user" in message
                ):
                    raise SystemExit(
                        "Android blocked the UiAutomator2 server install. "
                        "Unlock the phone, enable Developer options > Install "
                        "via USB, and accept the install prompt when Appium "
                        "starts. Then rerun this command."
                    ) from exc
                raise
            try:
                wait = WebDriverWait(driver, args.timeout, poll_frequency=0.1)
                LOGGER.info("Restoring %s", REMOTE_BACKUP)
                restore(driver, wait, REMOTE_BACKUP)
            except WebDriverException:
                try:
                    LOGGER.error(
                        "Current screen:\n%s", driver.page_source[:2000]
                    )
                except WebDriverException:
                    LOGGER.debug("Could not read current screen", exc_info=True)
                raise
            finally:
                driver.quit()
        LOGGER.info("Restored %s", REMOTE_BACKUP)
        return 0
    finally:
        if udid is not None:
            cleanup_appium(udid, args.cleanup)
            if not args.no_stay_awake:
                restore_screen_timeout(udid, previous_stay_on)
        if cleanup:
            local.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
