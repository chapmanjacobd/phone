#!/usr/bin/env pytest
"""Tests for the shared review-ignore matcher."""

import pytest

import git_review_ignore as review_ignore


@pytest.mark.parametrize(
    ("path", "patterns", "expected"),
    [
        ("README.md", ("*.md",), True),
        ("plans/design.md", ("*.md", "!plans/*"), False),
        ("docs/plans/design.md", ("*.md", "!*/plans/*"), False),
        ("docs/design.md", ("*.md", "!plans/*", "!*/plans/*"), True),
        ("docs/myplans/design.md", ("*.md", "!plans/*", "!*/plans/*"), True),
        ("Plans/Design.MD", ("*.md", "!plans/*"), False),
        (
            "plans/design.md",
            ("*.md", "!plans/*", "plans/*"),
            True,
        ),
    ],
)
def test_negated_patterns_reinclude_matching_paths(
    path: str, patterns: tuple[str, ...], expected: bool
) -> None:
    """A later negated pattern overrides an earlier ignore match."""
    assert review_ignore.is_ignored(path, patterns) is expected
