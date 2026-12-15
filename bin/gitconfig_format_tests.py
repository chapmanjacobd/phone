#!/usr/bin/env pytest

"""Tests for ``gitconfig.format``."""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

SECTION = st.from_regex(r"[A-Za-z][A-Za-z0-9-]{0,8}", fullmatch=True)
SUBSECTION = st.from_regex(r"[A-Za-z0-9 ._-]{0,10}", fullmatch=True)
KEY = st.from_regex(r"[A-Za-z][A-Za-z0-9-]{0,8}", fullmatch=True)
PLAIN_TEXT = st.text(
    alphabet=st.characters(categories=("L", "N", "P", "S", "Zs")), max_size=12
)
HEADER = st.one_of(
    SECTION.map(lambda name: f"[{name}]"),
    st.builds(lambda name, sub: f'[{name} "{sub}"]', SECTION, SUBSECTION),
    st.builds(lambda name, sub: f"[{name}.{sub}]", SECTION, SUBSECTION),
)
LINE = st.one_of(
    HEADER,
    st.builds(lambda key, value: f"{key}={value}", KEY, PLAIN_TEXT),
    KEY,
    st.just("# comment"),
    st.just(""),
)
CONFIG_TEXT = st.lists(LINE, max_size=8).map("\n".join)


@pytest.fixture
def gitconfig(load_script):
    return load_script("gitconfig.format")


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("[core]", "[core]"),
        ("[Core]", "[core]"),
        ("[CORE]", "[core]"),
        ('[remote "origin"]', '[remote "origin"]'),
        ('[Remote "Origin"]', '[remote "Origin"]'),
        ("[remote.origin]", '[remote "origin"]'),
        ("[Remote.Origin]", '[remote "Origin"]'),
        ("[core] # note", "[core] # note"),
        ("[core] ; note", "[core] ; note"),
    ],
)
def test_normalize_header(gitconfig, header, expected):
    assert gitconfig.normalize_header(header) == expected


@pytest.mark.parametrize(
    "header",
    [
        "core",
        "[core",
        "core]",
        "[core] trailing",
        "[core] no comment marker",
    ],
)
def test_normalize_header_rejects_invalid_headers(gitconfig, header):
    with pytest.raises(ValueError):
        gitconfig.normalize_header(header)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("[core]\nkey=value\n", "[core]\n\tkey = value\n"),
        ("[Core]\nKey = value\n", "[core]\n\tkey = value\n"),
        ("[core]\n  flag  \n", "[core]\n\tflag\n"),
        (
            "# keep  spaces\n[core]\nkey = value # inline\n",
            "# keep  spaces\n[core]\n\tkey = value # inline\n",
        ),
        ("\n\n[core]\n\n\nkey=v\n\n\n", "[core]\n\n\tkey = v\n"),
        ("[core]   \nkey = value   \n", "[core]\n\tkey = value\n"),
        (
            "[remote.origin]\nURL=example.com\n",
            '[remote "origin"]\n\turl = example.com\n',
        ),
        ("[core]\nkey =\n", "[core]\n\tkey =\n"),
    ],
)
def test_format_text(gitconfig, source, expected):
    assert gitconfig.format_text(source) == expected


def test_format_text_is_idempotent(gitconfig):
    source = "[Core]\n  Key=value   \n\n\nbare\n[remote.origin]\nurl = https://x\n"

    once = gitconfig.format_text(source)

    assert gitconfig.format_text(once) == once


@given(CONFIG_TEXT)
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_format_text_round_trip(gitconfig, source):
    once = gitconfig.format_text(source)

    assert gitconfig.format_text(once) == once


def test_semantic_dump_uses_git_config(gitconfig, tmp_path):
    path = tmp_path / "config"
    path.write_text("[core]\nrepositoryformatversion = 0\nbare = false\n")

    dump = gitconfig.semantic_dump(path)

    assert b"core.repositoryformatversion\n0\x00" in dump
    assert b"core.bare\nfalse\x00" in dump


def test_main_check_leaves_already_formatted_file_alone(gitconfig, tmp_path, capsys):
    path = tmp_path / "config"
    path.write_text("[core]\n\tkey = value\n")

    assert gitconfig.main(["--check", str(path)]) == 0
    assert capsys.readouterr().out == ""
    assert path.read_text() == "[core]\n\tkey = value\n"


def test_main_formats_representation_without_changing_semantics(
    gitconfig, tmp_path, capsys
):
    path = tmp_path / "config"
    path.write_text("[Core]\nKey=Value\n")
    before = gitconfig.semantic_dump(path)

    assert gitconfig.main([str(path)]) == 0

    assert path.read_text() == "[core]\n\tkey = Value\n"
    assert gitconfig.semantic_dump(path) == before
    assert f"formatted {path}" in capsys.readouterr().out


def test_main_check_reports_pending_representation_change(gitconfig, tmp_path, capsys):
    path = tmp_path / "config"
    path.write_text("[Core]\nKey=Value\n")
    before = gitconfig.semantic_dump(path)

    assert gitconfig.main(["--check", str(path)]) == 1

    assert path.read_text() == "[Core]\nKey=Value\n"
    assert gitconfig.semantic_dump(path) == before
    diff = capsys.readouterr().out
    assert "-[Core]" in diff
    assert "+[core]" in diff


def test_main_refuses_to_change_meaning(gitconfig, tmp_path, capsys):
    path = tmp_path / "config"
    path.write_text("[Remote.Origin]\nurl = https://example.com\n")

    assert gitconfig.main(["--check", str(path)]) == 2

    assert path.read_text() == "[Remote.Origin]\nurl = https://example.com\n"
    assert "REFUSING to format" in capsys.readouterr().err
