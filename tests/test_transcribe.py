from pathlib import Path
from types import SimpleNamespace

import pytest

from lyrics.lrc_writer import build_enhanced_lrc, format_timestamp
from lyrics.transcribe import (TranscriptionResult, segments_from_stable_result,
                               transcribe_audio,
                               transcribe_with_stable_whisper,
                               transcription_text)
from lyrics_sync import AlignmentError, is_alignment_plausible, parse_lrc


def test_format_timestamp():
    assert format_timestamp(0) == "00:00.00"
    assert format_timestamp(44.52) == "00:44.52"
    assert format_timestamp(104.7) == "01:44.70"


def test_build_enhanced_lrc_roundtrip():
    segments = [
        {"start": 1.0, "text": "Привет мир", "words": [
            {"start": 1.0, "word": "Привет"}, {"start": 1.6, "word": "мир"},
        ]},
        {"start": 3.2, "text": "Вторая строка", "words": [
            {"start": 3.2, "word": "Вторая"}, {"start": 3.9, "word": "строка"},
        ]},
    ]
    lrc = build_enhanced_lrc(segments, title="Песня", artist="Артист", language="ru")
    assert "[ti:Песня]" in lrc
    assert "[00:01.00]<00:01.00>Привет <00:01.60>мир" in lrc
    lines = parse_lrc(lrc, 10.0)
    assert [line.text for line in lines] == ["Привет мир", "Вторая строка"]
    assert [(word.start, word.text) for word in lines[0].words] == [
        (1.0, "Привет "), (1.6, "мир"),
    ]
    assert is_alignment_plausible(lines)


def test_segments_from_stable_result_and_text():
    def word(start, end, text):
        return SimpleNamespace(start=start, end=end, word=text)

    result = SimpleNamespace(language="ru", segments=[SimpleNamespace(
        start=1.0, end=2.0, text=" Привет мир ",
        words=[word(1.0, 1.4, " Привет"), word(1.5, 2.0, " мир ")],
    )])
    segments = segments_from_stable_result(result)
    assert segments[0]["text"] == "Привет мир"
    assert segments[0]["words"][0]["start"] == 1.0
    assert transcription_text(segments) == "Привет мир"


def test_transcribe_with_fake_model():
    class FakeModel:
        def transcribe(self, audio, **kwargs):
            assert kwargs["word_timestamps"] is True
            assert kwargs["language"] == "ru"
            return SimpleNamespace(language="ru", segments=[
                SimpleNamespace(start=0.5, end=1.2, text="Привет", words=[
                    SimpleNamespace(start=0.5, end=0.9, word="Привет"),
                ]),
                SimpleNamespace(start=2.0, end=2.8, text="Мир", words=[
                    SimpleNamespace(start=2.0, end=2.4, word="Мир"),
                ]),
            ])

    result = transcribe_with_stable_whisper(
        Path("vocals.wav"), model_name="small", device="cuda", language="ru",
        title="T", artist="A", model=FakeModel(),
    )
    assert isinstance(result, TranscriptionResult)
    assert result.language == "ru"
    assert result.text == "Привет\nМир"
    parsed = parse_lrc(result.lrc, 5.0)
    assert parsed[0].start == 0.5 and parsed[1].start == 2.0


def test_transcribe_audio_wraps_errors():
    class BadModel:
        def transcribe(self, *args, **kwargs):
            raise RuntimeError("cuda error")

    with pytest.raises(AlignmentError) as exc_info:
        transcribe_audio(Path("vocals.wav"), model=BadModel())
    assert "cuda error" in exc_info.value.message
