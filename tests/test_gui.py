import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import pytest
from PySide6.QtWidgets import QApplication

from app import KaraokeWindow


@pytest.fixture(scope="session")
def qapp():
    instance = QApplication.instance() or QApplication([])
    yield instance


@pytest.fixture
def window(qapp):
    widget = KaraokeWindow(execute_fn=lambda argv: (1, None))
    widget.show()
    qapp.processEvents()
    yield widget
    widget.close()


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_window_defaults_and_collect_argv(window):
    assert window.windowTitle() == "Караоке"
    assert not window.windowIcon().isNull()
    assert window.genre_buttons["pop"].isChecked()
    assert window.resolution_buttons["1080p"].isChecked()
    assert window.lang_combo.currentData() is None

    window.song_edit.setText("Кино - Группа крови")
    window.genre_buttons["rock"].click()
    window.lang_combo.setCurrentIndex(window.lang_combo.findData("ru"))
    window.resolution_buttons["720p"].click()
    assert window._collect_argv() == [
        "--song", "Кино - Группа крови", "--genre", "rock",
        "--resolution", "720p", "--lang", "ru",
    ]


def test_empty_song_shows_error(qapp, tmp_path):
    calls = []

    def fake(argv):
        calls.append(argv)
        return 0, tmp_path / "o.mp4"

    widget = KaraokeWindow(execute_fn=fake)
    widget.show()
    try:
        widget._on_start()
        qapp.processEvents()
        assert widget.error_label.text() == "Введите название песни."
        assert not widget.error_label.isHidden()
        assert calls == []
    finally:
        widget.close()


def test_log_line_advances_stages(window):
    window._on_log_line("[1/6] Аудио: поиск или скачивание")
    window._on_log_line("[4/6] Синхронизация текста (autolrc)")
    for index in range(3):
        assert window._stage_states[index] == "done"
    assert window._stage_states[3] == "active"
    assert window._stage_states[4] == "pending"
    assert "[4/6]" in window.log_view.toPlainText()


def test_finished_success_shows_result(qapp, tmp_path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x")
    widget = KaraokeWindow(execute_fn=lambda argv: (0, out))
    widget.show()
    try:
        widget.song_edit.setText("Кино - Группа крови")
        widget._on_start()
        assert _wait_for(lambda: not widget._running)
        assert not widget.result_card.isHidden()
        assert str(out) in widget.result_path_label.text()
        assert widget.progress_bar.value() == 100
        assert all(state == "done" for state in widget._stage_states)
        assert widget.start_button.isEnabled()
        assert widget._result_path == out
    finally:
        widget.close()


def test_finished_error_shows_message(qapp):
    widget = KaraokeWindow(execute_fn=lambda argv: (1, None))
    widget.show()
    try:
        widget.song_edit.setText("Песня")
        widget._on_start()
        assert _wait_for(lambda: not widget._running)
        assert not widget.error_label.isHidden()
        assert widget.error_label.text().strip()
        assert widget.result_card.isHidden()
        assert widget.start_button.isEnabled()
    finally:
        widget.close()


def test_unexpected_worker_exception(qapp):
    def boom(argv):
        raise RuntimeError("бум")

    widget = KaraokeWindow(execute_fn=boom)
    widget.show()
    try:
        widget.song_edit.setText("Песня")
        widget._on_start()
        assert _wait_for(lambda: not widget._running)
        assert "бум" in widget.error_label.text()
        assert widget.start_button.isEnabled()
    finally:
        widget.close()


def test_log_error_line_is_shown_in_error_label(window):
    window._on_log_line("ОШИБКА [текст]: не найдено")
    assert "ОШИБКА [текст]" in window.error_label.text()
    assert not window.error_label.isHidden()


def test_preview_rendered(window, qapp):
    window.song_edit.setText("Кино - Группа крови")
    window.genre_buttons["rock"].click()
    window.lang_combo.setCurrentIndex(window.lang_combo.findData("ru"))
    for line in (
        "[1/6] Аудио: поиск или скачивание",
        "[кэш] использую аудио source.mp3",
        "[2/6] Текст песни",
        "[3/6] Отделение вокала (Demucs)",
        "[4/6] Синхронизация текста (autolrc)",
    ):
        window._on_log_line(line)
    qapp.processEvents()
    target = Path(__file__).resolve().parents[1] / "docs" / "app-preview.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    assert window.grab().save(str(target))
    assert target.stat().st_size > 10_000
