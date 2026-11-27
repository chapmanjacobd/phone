#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for the Tasker config tracker."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

_SCRIPT = Path(__file__).parents[1] / "tasker.py"
_LOADER = importlib.machinery.SourceFileLoader("tasker_config", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("tasker_config", _LOADER)
assert _SPEC is not None
tc = importlib.util.module_from_spec(_SPEC)
sys.modules["tasker_config"] = tc
_LOADER.exec_module(tc)


def test_doctests() -> None:
    import doctest

    failures, _ = doctest.testmod(tc)
    assert failures == 0


def test_default_secrets_path_is_next_to_backup() -> None:
    assert tc.default_secrets_path() == _SCRIPT.with_name("secrets.json")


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


def test_render_can_allow_missing_tokens() -> None:
    assert tc.render("{{BT_MAC_9}}", {}, allow_missing=True) == "{{BT_MAC_9}}"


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
