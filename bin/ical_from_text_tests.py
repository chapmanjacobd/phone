#!/usr/bin/env pytest

"""Tests for ``ical.from.text``, which turns prose into a single iCalendar file."""

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest

# Thursday, 10 December 2026, 09:00 UTC.
NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
CHICAGO = ZoneInfo("America/Chicago")


@pytest.fixture
def ical(load_script):
    return load_script("ical.from.text")


def test_relative_date_and_noon(ical):
    event = ical.parse_event("Lunch with Bob tomorrow at noon", now=NOW)

    assert event.title == "Lunch with Bob"
    assert event.description == ""
    assert event.all_day is False
    assert event.start == datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 11, 13, 0, tzinfo=UTC)


def test_iso_date_time_and_duration(ical):
    event = ical.parse_event("Standup 2026-12-11 09:30 for 15 minutes", now=NOW)

    assert event.title == "Standup"
    assert event.start == datetime(2026, 12, 11, 9, 30, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 11, 9, 45, tzinfo=UTC)


def test_iso_t_datetime(ical):
    event = ical.parse_event("Release 2026-12-11T14:30", now=NOW)

    assert event.title == "Release"
    assert event.start == datetime(2026, 12, 11, 14, 30, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 11, 15, 30, tzinfo=UTC)


def test_iso_datetime_with_utc_offset_is_converted_to_local(ical):
    summer = datetime(2026, 7, 1, 9, 0, tzinfo=CHICAGO)

    event = ical.parse_event("Concert 2026-07-01T20:00:00Z", now=summer)

    # 20:00Z is 15:00 in Chicago (UTC-5) on that date.
    assert event.start == datetime(2026, 7, 1, 15, 0, tzinfo=CHICAGO)


def test_period_with_this(ical):
    event = ical.parse_event("Standup this morning", now=NOW)

    assert event.title == "Standup"
    assert event.start == datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


def test_month_day_rolls_into_next_year_and_comma_splits_description(ical):
    event = ical.parse_event("Dentist on Jan 5th at 3pm, bring insurance card", now=NOW)

    assert event.title == "Dentist"
    assert event.description == "bring insurance card"
    assert event.start == datetime(2027, 1, 5, 15, 0, tzinfo=UTC)
    assert event.end == datetime(2027, 1, 5, 16, 0, tzinfo=UTC)


def test_numeric_date_and_time_range_share_meridiem(ical):
    event = ical.parse_event("Meeting 12/15 2-4pm", now=NOW)

    assert event.title == "Meeting"
    assert event.start == datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 15, 16, 0, tzinfo=UTC)


def test_range_infers_am_for_earlier_hour(ical):
    event = ical.parse_event("Meeting 2026-12-15 10-2pm", now=NOW)

    assert event.start == datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 15, 14, 0, tzinfo=UTC)


def test_cross_midnight_range_ends_next_day(ical):
    event = ical.parse_event("Party 2026-12-11 10pm-2am", now=NOW)

    assert event.start == datetime(2026, 12, 11, 22, 0, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 12, 2, 0, tzinfo=UTC)


def test_all_day_event(ical):
    event = ical.parse_event("Birthday party Dec 20 all day", now=NOW)

    assert event.title == "Birthday party"
    assert event.all_day is True
    assert event.start.date() == datetime(2026, 12, 20).date()
    assert event.end.date() == datetime(2026, 12, 21).date()


def test_date_without_time_is_all_day(ical):
    event = ical.parse_event("Holiday Dec 20", now=NOW)

    assert event.all_day is True


def test_multiline_block_uses_first_clean_line_as_title(ical):
    text = "Team offsite\n2027-03-14 09:00 for 8 hours\nAgenda: planning"

    event = ical.parse_event(text, now=NOW)

    assert event.title == "Team offsite"
    assert event.description == "Agenda: planning"
    assert event.start == datetime(2027, 3, 14, 9, 0, tzinfo=UTC)
    assert event.end == datetime(2027, 3, 14, 17, 0, tzinfo=UTC)


def test_time_only_uses_today_then_tomorrow(ical):
    today = ical.parse_event("Call mom at 7pm", now=NOW)
    after_seven = ical.parse_event(
        "Call mom at 7pm", now=datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    )

    assert today.start == datetime(2026, 12, 10, 19, 0, tzinfo=UTC)
    assert after_seven.start == datetime(2026, 12, 11, 19, 0, tzinfo=UTC)


def test_bare_hour_prefers_next_future_occurrence(ical):
    # At 11:00 both 08:00 and 20:00 are still ahead; 08:00 is the nearer one,
    # but 08:00 has already passed today, so 20:00 today is next.
    event = ical.parse_event(
        "Party at 8", now=datetime(2026, 12, 10, 11, 0, tzinfo=UTC)
    )

    assert event.title == "Party"
    assert event.start == datetime(2026, 12, 10, 20, 0, tzinfo=UTC)


def test_period_word_disambiguates_bare_hour(ical):
    event = ical.parse_event("Dinner tomorrow at 8 in the evening", now=NOW)

    assert event.title == "Dinner"
    assert event.start == datetime(2026, 12, 11, 20, 0, tzinfo=UTC)


def test_tonight_disambiguates_bare_hour(ical):
    event = ical.parse_event("Dinner at 8 tonight", now=NOW)

    assert event.title == "Dinner"
    assert event.start == datetime(2026, 12, 10, 20, 0, tzinfo=UTC)


def test_explicit_from_to_range(ical):
    event = ical.parse_event("Review from 3pm to 5pm", now=NOW)

    assert event.title == "Review"
    assert event.start == datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 10, 17, 0, tzinfo=UTC)


def test_relative_days_and_noon(ical):
    event = ical.parse_event("Standup in 3 days at noon", now=NOW)

    assert event.title == "Standup"
    assert event.start == datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_next_weekday(ical):
    event = ical.parse_event("Call mom next friday 7pm", now=NOW)

    assert event.title == "Call mom"
    assert event.start == datetime(2026, 12, 11, 19, 0, tzinfo=UTC)


def test_iso_duration_override(ical):
    event = ical.parse_event("Call 2026-12-11 09:30 for 90 minutes", now=NOW)

    assert event.end == datetime(2026, 12, 11, 11, 0, tzinfo=UTC)


def test_no_date_raises(ical):
    with pytest.raises(ValueError, match="no date"):
        ical.parse_event("Buy milk", now=NOW)


def test_empty_title_falls_back(ical):
    event = ical.parse_event("tomorrow 10am-2pm", now=NOW)

    assert event.title == "Untitled event"


def test_timezone_is_preserved_and_rendered_as_utc(ical):
    summer = datetime(2026, 7, 1, 9, 0, tzinfo=CHICAGO)

    event = ical.parse_event("Meeting at 10am", now=summer)
    content = ical.render_ics(event, now=summer)

    assert event.start == datetime(2026, 7, 1, 10, 0, tzinfo=CHICAGO)
    # Chicago is UTC-5 on 1 July, so 10:00 local is 15:00Z.
    assert "DTSTART:20260701T150000Z" in content
    assert "DTSTAMP:20260701T140000Z" in content


def test_render_escapes_text_and_uses_crlf(ical):
    event = ical.Event(
        title="Lunch, with Bob; now",
        start=datetime(2026, 12, 11, 12, 0, tzinfo=UTC),
        end=datetime(2026, 12, 11, 13, 0, tzinfo=UTC),
        description="Line1\nLine2",
    )

    content = ical.render_ics(event, now=NOW)

    assert content.startswith("BEGIN:VCALENDAR\r\n")
    assert content.endswith("END:VCALENDAR\r\n")
    assert "SUMMARY:Lunch\\, with Bob\\; now\r\n" in content
    assert "DESCRIPTION:Line1\\nLine2\r\n" in content
    assert "DTSTAMP:20261210T090000Z\r\n" in content


def test_gcal_url_for_timed_event(ical):
    event = ical.Event(
        title="Lunch with Bob",
        start=datetime(2026, 12, 11, 12, 0, tzinfo=UTC),
        end=datetime(2026, 12, 11, 13, 0, tzinfo=UTC),
        description="Bring notes\nSecond line",
    )

    url = ical.google_calendar_url(event)
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "calendar.google.com"
    assert parsed.path == "/calendar/render"
    assert query["action"] == ["TEMPLATE"]
    assert query["text"] == ["Lunch with Bob"]
    assert query["dates"] == ["20261211T120000Z/20261211T130000Z"]
    assert query["details"] == ["Bring notes\nSecond line"]


def test_gcal_url_for_all_day_event(ical):
    event = ical.Event(
        title="Holiday",
        start=datetime(2026, 12, 20, tzinfo=UTC),
        end=datetime(2026, 12, 21, tzinfo=UTC),
        all_day=True,
    )

    query = parse_qs(urlparse(ical.google_calendar_url(event)).query)

    assert query["dates"] == ["20261220/20261221"]


def test_render_all_day_dates(ical):
    event = ical.Event(
        title="Holiday",
        start=datetime(2026, 12, 20, tzinfo=UTC),
        end=datetime(2026, 12, 21, tzinfo=UTC),
        all_day=True,
    )

    content = ical.render_ics(event, now=NOW)

    assert "DTSTART;VALUE=DATE:20261220\r\n" in content
    assert "DTEND;VALUE=DATE:20261221\r\n" in content
    assert "DTSTAMP:20261210T090000Z" in content


def test_long_lines_are_folded_to_75_octets(ical):
    event = ical.Event(
        title="Talk",
        start=datetime(2026, 12, 11, 12, 0, tzinfo=UTC),
        end=datetime(2026, 12, 11, 13, 0, tzinfo=UTC),
        description="word " * 80,
    )

    raw = ical.render_ics(event, now=NOW).encode()

    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    assert b"\r\n " in raw


def test_folding_never_splits_a_utf8_character(ical):
    event = ical.Event(
        title="Café",
        start=datetime(2026, 12, 11, 12, 0, tzinfo=UTC),
        end=datetime(2026, 12, 11, 13, 0, tzinfo=UTC),
        description="é" * 100,
    )

    raw = ical.render_ics(event, now=NOW).encode()

    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    for line in raw.split(b"\r\n"):
        line.removeprefix(b" ").decode("utf-8")


def test_main_writes_one_file_and_prints_its_path(ical, tmp_path, capsys):
    code = ical.main(
        ["Lunch", "with", "Bob", "tomorrow", "at", "noon"],
        output_dir=tmp_path,
        now=NOW,
    )

    out = capsys.readouterr().out.strip()
    path = Path(out)
    assert code == 0
    assert path.parent == tmp_path
    assert path.name == "lunch-with-bob-20261211-1200.ics"
    assert len(list(tmp_path.iterdir())) == 1
    assert b"BEGIN:VEVENT\r\n" in path.read_bytes()
    assert b"SUMMARY:Lunch with Bob\r\n" in path.read_bytes()


def test_main_reads_stdin(ical, tmp_path, capsys):
    import io

    code = ical.main(
        [], stdin=io.StringIO("Dentist Jan 5\n"), output_dir=tmp_path, now=NOW
    )

    assert code == 0
    assert len(list(tmp_path.iterdir())) == 1
    assert "dentist-20270105.ics" in capsys.readouterr().out


def test_main_gcal_prints_url_and_writes_nothing(ical, tmp_path, capsys):
    code = ical.main(
        ["--gcal", "Lunch", "with", "Bob", "tomorrow", "at", "noon"],
        output_dir=tmp_path,
        now=NOW,
    )

    out = capsys.readouterr().out.strip()
    query = parse_qs(urlparse(out).query)

    assert code == 0
    assert out.startswith("https://calendar.google.com/calendar/render?")
    assert query["text"] == ["Lunch with Bob"]
    assert query["dates"] == ["20261211T120000Z/20261211T130000Z"]
    assert list(tmp_path.iterdir()) == []


def test_main_without_a_date_writes_nothing(ical, tmp_path, capsys):
    code = ical.main(["Buy", "milk"], output_dir=tmp_path, now=NOW)

    assert code == 2
    assert list(tmp_path.iterdir()) == []
    assert "no date" in capsys.readouterr().err.lower()
