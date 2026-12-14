import pytest
from lyrics_sync import detect_language

@pytest.mark.parametrize("text,expected", [
    ("Привет, как дела?", "ru"),
    ("Hello, how are you?", "en"),
    ("Hello Привет мир", "ru"),      # кириллицы больше
    ("Привет Hello world today", "en"),
    ("안녕하세요", "ko"),
    ("こんにちは世界", "ja"),
    ("你好世界", "zh"),
    ("12345 !!!", "en"),
    ("", "en"),
])
def test_detect_language(text, expected):
    assert detect_language(text) == expected
