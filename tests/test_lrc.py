import pytest
from lyrics_sync import parse_lrc, strip_lrc_tags

def test_plain_lrc():
    lines = parse_lrc("[00:01.00]One\n[00:03.50]Two\n", 5.0)
    assert [(l.start, l.end, l.text) for l in lines] == [(1.0, 3.5, "One"), (3.5, 5.0, "Two")]
    assert lines[0].words == []

def test_enhanced_lrc_words():
    lines = parse_lrc("[00:10.00]<00:10.00>Hello <00:10.80>world\n[00:12.00]Next\n", 14.0)
    assert lines[0].end == 12.0
    assert [(w.start, w.text) for w in lines[0].words] == [(10.0, "Hello "), (10.8, "world")]
    assert lines[0].text == "Hello world"

def test_multiple_timestamps_duplicate_line():
    lines = parse_lrc("[00:01.00][00:05.00]Again\n", 6.0)
    assert [(l.start, l.end, l.text) for l in lines] == [(1.0, 5.0, "Again"), (5.0, 6.0, "Again")]

def test_metadata_empty_and_malformed_are_skipped():
    text = "[ti:Song]\n[ar:Artist]\n[00:01.00]\n[aa:bb]bad\n[00:61.00]bad seconds\n[00:02.00]ok\n"
    lines = parse_lrc(text, 4.0)
    assert [(l.start, l.text) for l in lines] == [(2.0, "ok")]

def test_lines_are_sorted():
    lines = parse_lrc("[00:05.00]b\n[00:01.00]a\n", 7.0)
    assert [l.text for l in lines] == ["a", "b"]

def test_prefix_text_becomes_first_word():
    lines = parse_lrc("[00:01.00]Intro <00:02.00>word\n", 4.0)
    assert [(w.start, w.text) for w in lines[0].words] == [(1.0, "Intro "), (2.0, "word")]

def test_last_line_end_falls_back_to_five_seconds():
    lines = parse_lrc("[00:10.00]late\n", 8.0)
    assert lines[0].end == 15.0

def test_strip_tags():
    assert strip_lrc_tags("[00:01.00]<00:01.00>Hello <00:02.00>world") == "Hello world"
