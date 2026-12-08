"""Tests for the `neigh` script (run: pytest -q neigh_tests.py)."""

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("neigh")
_loader = importlib.machinery.SourceFileLoader("neigh_mod", str(SCRIPT))
_spec = importlib.util.spec_from_loader("neigh_mod", _loader)
neigh = importlib.util.module_from_spec(_spec)
_loader.exec_module(neigh)


@pytest.mark.parametrize(
    "line, expected",
    [
        (
            "192.168.1.31 dev enp4s0 lladdr 2c:cf:67:c5:59:e6 REACHABLE",
            {"ip": "192.168.1.31", "mac": "2c:cf:67:c5:59:e6", "iface": "enp4s0", "state": "REACHABLE"},
        ),
        (
            "192.168.1.180 dev enp4s0 FAILED",
            {"ip": "192.168.1.180", "mac": None, "iface": "enp4s0", "state": "FAILED"},
        ),
        (
            "192.168.1.1 dev enp4s0 lladdr d4:0d:ab:3c:9f:68 router REACHABLE",
            {"ip": "192.168.1.1", "mac": "d4:0d:ab:3c:9f:68", "iface": "enp4s0", "state": "REACHABLE"},
        ),
    ],
)
def test_parse_ip_neigh(line, expected):
    (dev,) = neigh.parse_ip_neigh(line)
    assert dev.ip == expected["ip"]
    assert dev.mac == expected["mac"]
    assert dev.iface == expected["iface"]
    assert dev.state == expected["state"]


def test_parse_ip_neigh_skips_blank_and_garbage():
    assert neigh.parse_ip_neigh("\n not-a-neighbour\n") == []


def test_parse_arp_incomplete():
    (dev,) = neigh.parse_arp(
        "Address HWtype HWaddress Flags Mask Iface\n"
        "192.168.1.180 (incomplete) enp4s0\n"
    )
    assert dev.ip == "192.168.1.180"
    assert dev.mac is None
    assert dev.iface == "enp4s0"


def test_avahi_unescape_octal():
    assert neigh._avahi_unescape(r"box-2\032\0912c\058cf\093") == "box-2 [2c:cf]"


def test_parse_avahi_resolved():
    text = (
        r"=;enp4s0;IPv4;box-2\032\0912c\058cf\05867\058c5\05859\058e6\093;_workstation._tcp;local;box-2.local;192.168.1.31;9;"
        "\n"
        r"=;enp4s0;IPv4;box-2;_ssh._tcp;local;box-2.local;192.168.1.31;22;"
        "\n"
        r"=;tailscale0;IPv6;pakon;_kdeconnect._udp;local;pakon.local;fd7a::1;1716;"
        "\n"
    )
    devices = neigh.parse_avahi(text)
    assert [d.ip for d in devices] == ["192.168.1.31", "192.168.1.31", "fd7a::1"]
    assert devices[0].hostname == "box-2"
    assert devices[0].iface == "enp4s0"
    assert devices[0].state == "mdns"
    assert devices[2].services == {"kdeconnect"}


def test_parse_avahi_interface_filter():
    text = r"=;enp4s0;IPv4;box;_ssh._tcp;local;box.local;192.168.1.31;22;"
    assert neigh.parse_avahi(text, iface="wlp5s0") == []
    assert len(neigh.parse_avahi(text, iface="enp4s0")) == 1


def test_merge_combines_arp_and_mdns():
    arp = neigh.parse_ip_neigh("192.168.1.31 dev enp4s0 lladdr 2c:cf:67:c5:59:e6 REACHABLE")
    mdns = neigh.parse_avahi(
        r"=;enp4s0;IPv4;box-2;_workstation._tcp;local;box-2.local;192.168.1.31;9;"
        "\n"
        r"=;enp4s0;IPv4;box-2;_ssh._tcp;local;box-2.local;192.168.1.31;22;"
    )
    (dev,) = neigh.merge_devices(arp + mdns)
    assert dev.mac == "2c:cf:67:c5:59:e6"
    assert dev.state == "REACHABLE"
    assert dev.hostname == "box-2"
    assert dev.services == {"workstation", "ssh"}


@pytest.mark.parametrize(
    "mac, local, multicast",
    [
        ("2c:cf:67:c5:59:e6", False, False),
        ("02:40:5c:66:11:47", True, False),
        ("01:00:5e:00:00:01", False, True),
    ],
)
def test_mac_classification(mac, local, multicast):
    assert neigh.is_local_mac(mac) is local
    assert neigh.is_multicast_mac(mac) is multicast


def test_oui_knows_new_raspberry_pi_prefix():
    # 2C:CF:67 is Raspberry Pi Ltd but is absent from older packaged OUI files.
    assert neigh.oui_lookup("2c:cf:67:c5:59:e6") == "Raspberry Pi Ltd"


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("30s", 30),
        ("5m", 300),
        ("2h", 7200),
        ("7d", 7 * 86400),
        ("1w", 7 * 86400),
        ("90", 90),
    ],
)
def test_parse_duration(text, seconds):
    assert neigh.parse_duration(text) == seconds


def test_parse_duration_rejects_garbage():
    with pytest.raises(neigh.argparse.ArgumentTypeError):
        neigh.parse_duration("soon")


@pytest.mark.parametrize(
    "seconds, text",
    [(None, "-"), (0, "0s"), (59, "59s"), (60, "1m"), (3600, "1h"), (90000, "1d")],
)
def test_format_age(seconds, text):
    assert neigh.format_age(seconds) == text


def test_update_known_seeds_then_flags_new():
    known = {}
    seeded = neigh.Device(ip="192.168.1.10", mac="aa:bb:cc:dd:ee:01")
    neigh.update_known(known, [seeded], now=1000, mark_new=False)
    assert seeded.is_new is False
    assert len(known) == 1

    fresh = neigh.Device(ip="192.168.1.31", mac="aa:bb:cc:dd:ee:02")
    neigh.update_known(known, [fresh], now=2000, mark_new=True)
    assert fresh.is_new is True
    assert len(known) == 2


def test_seeded_baseline_is_never_flagged_new():
    known = {}
    dev = neigh.Device(ip="192.168.1.10", mac="aa:bb:cc:dd:ee:01")
    neigh.update_known(known, [dev], now=1000, mark_new=False)
    assert known["aa:bb:cc:dd:ee:01"]["seeded"] is True
    neigh.apply_new_flags([dev], known, now=2000, new_window=86400, first_run=False)
    assert dev.is_new is False


def test_device_found_after_seeding_is_new_until_window_expires():
    known = {}
    seeded = neigh.Device(ip="192.168.1.10", mac="aa:bb:cc:dd:ee:01")
    neigh.update_known(known, [seeded], now=1000, mark_new=False)

    fresh = neigh.Device(ip="192.168.1.31", mac="aa:bb:cc:dd:ee:02")
    neigh.update_known(known, [seeded, fresh], now=2000, mark_new=True)
    neigh.apply_new_flags([seeded, fresh], known, now=2000, new_window=3600, first_run=False)
    assert fresh.is_new is True
    assert seeded.is_new is False

    neigh.apply_new_flags([fresh], known, now=2000 + 3601, new_window=3600, first_run=False)
    assert fresh.is_new is False


def test_update_known_migrates_ip_key_to_mac():
    known = {"ip:192.168.1.50": {"first_seen": 100, "last_seen": 200, "ip": "192.168.1.50"}}
    dev = neigh.Device(ip="192.168.1.50", mac="aa:bb:cc:dd:ee:03")
    neigh.update_known(known, [dev], now=300, mark_new=True)
    assert "ip:192.168.1.50" not in known
    assert known["aa:bb:cc:dd:ee:03"]["first_seen"] == 100
    assert dev.first_seen == 100


def test_device_sort_puts_new_first():
    old = neigh.Device(ip="192.168.1.1", is_new=False)
    new = neigh.Device(ip="192.168.1.31", is_new=True)
    ordered = sorted([old, new], key=neigh.device_sort_key)
    assert ordered[0] is new


def test_render_marks_flags_and_vendor():
    dev = neigh.Device(
        ip="192.168.1.31",
        mac="2c:cf:67:c5:59:e6",
        vendor="Raspberry Pi Ltd",
        hostname="box-2",
        iface="enp4s0",
        state="REACHABLE",
        services={"ssh", "https"},
        flags=["NEW", "RPI"],
        is_new=True,
    )
    out = neigh.render_table([dev], width=200, wide=True, color=False)
    header, row = out.splitlines()[:2]
    assert header.split()[:2] == ["FLAGS", "IP"]
    assert "NEW" in row and "RPI" in row
    assert "192.168.1.31" in row
    assert "Raspberry Pi Ltd" in row
    assert "ssh" in row and "https" in row


def test_parse_ip_neigh_ipv6_and_skips_multicast():
    text = (
        "fe80::1 dev enp4s0 lladdr aa:bb:cc:dd:ee:01 REACHABLE\n"
        "2601:240:d500:1ad7::5 dev enp4s0 lladdr aa:bb:cc:dd:ee:02 STALE\n"
        "ff02::1 dev enp4s0 NOARP\n"
    )
    devices = neigh.parse_ip_neigh(text)
    assert [d.ip for d in devices] == ["fe80::1", "2601:240:d500:1ad7::5"]
    assert devices[0].mac == "aa:bb:cc:dd:ee:01"


def test_merge_dedupes_dual_stack_by_mac():
    v4 = neigh.Device(ip="192.168.1.31", mac="aa:bb:cc:dd:ee:01", iface="enp4s0", state="STALE")
    v6 = neigh.Device(ip="fe80::1", mac="aa:bb:cc:dd:ee:01", iface="enp4s0", state="REACHABLE")
    (dev,) = neigh.merge_devices([v4, v6])
    assert dev.ip == "192.168.1.31"  # IPv4 is the friendlier primary address
    assert set(dev.addresses) == {"192.168.1.31", "fe80::1"}
    assert dev.state == "REACHABLE"  # best state across the device's addresses


def test_merge_dedupes_mdns_records_by_hostname():
    arp = neigh.Device(ip="192.168.1.31", mac="aa:bb:cc:dd:ee:01", state="REACHABLE")
    mdns4 = neigh.Device(ip="192.168.1.31", state="mdns", hostname="box-2", services={"workstation"})
    mdns6 = neigh.Device(ip="fe80::2", state="mdns", hostname="box-2", services={"ssh"})
    (dev,) = neigh.merge_devices([arp, mdns4, mdns6])
    assert dev.hostname == "box-2"
    assert dev.services == {"workstation", "ssh"}
    assert set(dev.addresses) == {"192.168.1.31", "fe80::2"}


def test_update_known_prunes_stale_ip_alias_for_same_mac():
    known = {
        "ip:fe80::1": {
            "first_seen": 100,
            "last_seen": 100,
            "ip": "fe80::1",
            "mac": "aa:bb:cc:dd:ee:01",
        }
    }
    dev = neigh.Device(
        ip="192.168.1.31",
        mac="aa:bb:cc:dd:ee:01",
        addr_states={"192.168.1.31": "REACHABLE", "fe80::1": "REACHABLE"},
    )
    neigh.update_known(known, [dev], now=200, mark_new=True)
    assert "ip:fe80::1" not in known
    assert "aa:bb:cc:dd:ee:01" in known
    assert set(known["aa:bb:cc:dd:ee:01"]["addresses"]) == {"192.168.1.31", "fe80::1"}


def test_render_shows_also_column_for_extra_addresses():
    dev = neigh.Device(
        ip="192.168.1.31",
        mac="aa:bb:cc:dd:ee:01",
        addr_states={"192.168.1.31": "REACHABLE", "fe80::1": "REACHABLE"},
    )
    out = neigh.render_table([dev], width=200, wide=True, color=False)
    header, row = out.splitlines()[:2]
    assert "ALSO" in header.split()
    assert "fe80::1" in row


def test_render_caps_long_temporary_ipv6_tail():
    dev = neigh.Device(
        ip="192.168.1.5",
        mac="aa:bb:cc:dd:ee:04",
        addr_states={
            "192.168.1.5": "REACHABLE",
            "fe80::1": "STALE",
            "2601::1": "STALE",
            "2601::2": "STALE",
            "2601::3": "STALE",
            "2601::4": "STALE",
        },
    )
    out = neigh.render_table([dev], width=200, wide=False, color=False)
    row = out.splitlines()[1]
    assert "+3 more" in row


def test_device_sort_handles_mixed_ip_families():
    v6 = neigh.Device(ip="fe80::1")
    v4 = neigh.Device(ip="192.168.1.1")
    ordered = sorted([v6, v4], key=neigh.device_sort_key)
    assert ordered[0] is v4


def test_default_sort_orders_by_iface_state_new_vendor_mac():
    on_wlan = neigh.Device(
        ip="192.168.1.50", iface="wlan0", state="REACHABLE", vendor="Zeta", mac="aa:bb:cc:dd:ee:05"
    )
    stale_eth = neigh.Device(
        ip="192.168.1.40", iface="eth0", state="STALE", vendor="Alpha", mac="aa:bb:cc:dd:ee:02"
    )
    new_beta = neigh.Device(
        ip="192.168.1.30",
        iface="eth0",
        state="REACHABLE",
        vendor="Beta",
        mac="aa:bb:cc:dd:ee:03",
        is_new=True,
    )
    old_alpha = neigh.Device(
        ip="192.168.1.20", iface="eth0", state="REACHABLE", vendor="Alpha", mac="aa:bb:cc:dd:ee:04"
    )
    new_alpha = neigh.Device(
        ip="192.168.1.10",
        iface="eth0",
        state="REACHABLE",
        vendor="Alpha",
        mac="aa:bb:cc:dd:ee:01",
        is_new=True,
    )
    ordered = sorted(
        [on_wlan, stale_eth, new_beta, old_alpha, new_alpha],
        key=neigh.device_sort_key,
    )
    assert [dev.ip for dev in ordered] == [
        "192.168.1.10",
        "192.168.1.30",
        "192.168.1.20",
        "192.168.1.40",
        "192.168.1.50",
    ]


def test_sort_by_ip_orders_numerically_and_after_ipv4():
    devices = [
        neigh.Device(ip="fe80::1"),
        neigh.Device(ip="192.168.1.31"),
        neigh.Device(ip="192.168.1.5"),
    ]
    ordered = sorted(devices, key=lambda dev: neigh.device_sort_key(dev, ("ip",)))
    assert [dev.ip for dev in ordered] == ["192.168.1.5", "192.168.1.31", "fe80::1"]


def test_sort_by_name_sorts_hostnames_with_missing_last():
    devices = [
        neigh.Device(ip="192.168.1.20", hostname="zebra"),
        neigh.Device(ip="192.168.1.10", hostname="alpha"),
        neigh.Device(ip="192.168.1.5", hostname=""),
    ]
    ordered = sorted(devices, key=lambda dev: neigh.device_sort_key(dev, ("name",)))
    assert [dev.hostname for dev in ordered] == ["alpha", "zebra", ""]


def test_parse_sort_fields_accepts_comma_separated_fields():
    assert neigh.parse_sort_fields("iface,state,new,vendor,mac") == (
        "iface",
        "state",
        "new",
        "vendor",
        "mac",
    )
    assert neigh.parse_sort_fields("name") == ("name",)


def test_parse_sort_fields_rejects_unknown_field():
    with pytest.raises(neigh.argparse.ArgumentTypeError):
        neigh.parse_sort_fields("iface,bogus")


def test_cli_default_sort_excludes_name_and_accepts_ip():
    parser = neigh.build_parser()
    assert parser.parse_args([]).sort == ("iface", "state", "new", "vendor", "mac")
    assert parser.parse_args(["--sort=ip"]).sort == ("ip",)
    assert parser.parse_args(["--sort=name"]).sort == ("name",)


def test_parse_ip_addr_and_default_route():
    addr = (
        "2: enp4s0    inet 192.168.1.185/24 brd 192.168.1.255 scope global dynamic enp4s0\n"
        "3: wlp5s0    inet 10.10.10.194/24 brd 10.10.10.255 scope global dynamic wlp5s0\n"
    )
    assert neigh.parse_ip_addr(addr) == [
        ("enp4s0", "192.168.1.185", 24),
        ("wlp5s0", "10.10.10.194", 24),
    ]
    addr6 = (
        "2: enp4s0    inet6 2601:240:d500:1ad7::1/64 scope global dynamic enp4s0\n"
        "2: enp4s0    inet6 fe80::1234/64 scope link enp4s0\n"
    )
    assert neigh.parse_ip6_addr(addr6) == [
        ("enp4s0", "2601:240:d500:1ad7::1", 64),
        ("enp4s0", "fe80::1234", 64),
    ]
    assert neigh.parse_default_route("default via 192.168.1.1 dev enp4s0 proto dhcp") == (
        "192.168.1.1",
        "enp4s0",
    )
