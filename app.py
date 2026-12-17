"""Настольное приложение «Караоке» на PySide6."""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from launcher import AUDIO_EXTENSIONS, LYRICS_EXTENSIONS, build_argv

PROJECT_ROOT = Path(__file__).resolve().parent
ASSETS_DIR = PROJECT_ROOT / "assets"
WINDOW_TITLE = "Караоке"

STAGE_LABELS: tuple[str, ...] = ("Аудио", "Текст", "Вокал", "Тайминги", "Фон", "Видео")
STAGE_STATUS: tuple[str, ...] = (
    "Скачиваю аудио…",
    "Ищу текст песни…",
    "Отделяю вокал…",
    "Синхронизирую текст…",
    "Готовлю фоны…",
    "Собираю видео…",
)

_STAGE_RE = re.compile(r"\[(\d)/6\]")
_PERCENT_RE = re.compile(r"frame_index:\s*(\d{1,3})%")
_TQDM_RE = re.compile(r"\d+%\|")
_PROGRESS_TOKENS = ("frame_index:", "chunk:")


def stage_index_from_line(line: str) -> int | None:
    """Номер этапа (0..5) из лог-строки вида ``[3/6] ...`` или ``None``."""
    match = _STAGE_RE.search(line)
    if not match:
        return None
    number = int(match.group(1))
    if 1 <= number <= len(STAGE_LABELS):
        return number - 1
    return None


def render_percent_from_line(line: str) -> int | None:
    """Процент рендера из строки прогресса MoviePy ``frame_index: N%``."""
    match = _PERCENT_RE.search(line)
    if not match:
        return None
    value = int(match.group(1))
    return value if 0 <= value <= 100 else None


def validate_inputs(song: str) -> str | None:
    """Текст ошибки для пустого названия песни, иначе ``None``."""
    if not song or not song.strip():
        return "Введите название песни."
    return None


class LogStream:
    """Поток-перехватчик stdout/stderr: режет текст на строки и проценты рендера."""

    encoding = "utf-8"

    def __init__(self, on_line, on_percent=None):
        self._on_line = on_line
        self._on_percent = on_percent
        self._buffer = ""

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if not text:
            return 0
        self._buffer += text
        while True:
            match = re.search(r"[\r\n]", self._buffer)
            if not match:
                break
            segment = self._buffer[:match.start()]
            self._buffer = self._buffer[match.end():]
            self._handle_segment(segment)
        return len(text)

    def flush(self) -> None:
        if self._buffer:
            segment, self._buffer = self._buffer, ""
            self._handle_segment(segment)

    def _handle_segment(self, segment: str) -> None:
        clean = segment.strip()
        if not clean:
            return
        if any(token in clean for token in _PROGRESS_TOKENS):
            percent = render_percent_from_line(clean)
            if percent is not None and self._on_percent is not None:
                self._on_percent(percent)
            return
        if _TQDM_RE.search(clean):
            return
        clean = re.sub(r"^\d{2}:\d{2}:\d{2}\s+[A-Z]+\s+", "", clean)
        if self._on_line is not None:
            self._on_line(clean)


class OrbWidget(QWidget):
    """Светящаяся сфера-индикатор работы в духе Джарвиса (рисуется QPainter)."""

    _PALETTES = {
        "idle": ("#8B5CF6", "#EC4899", "#F97316"),
        "running": ("#8B5CF6", "#EC4899", "#F97316"),
        "done": ("#059669", "#34D399", "#A7F3D0"),
        "error": ("#BE123C", "#FB7185", "#FDA4AF"),
    }
    _SPEEDS = {"idle": 0.020, "running": 0.062, "done": 0.022, "error": 0.012}

    def __init__(self, parent=None, diameter: int = 116):
        super().__init__(parent)
        self._diameter = diameter
        self._margin = 26
        self.setFixedSize(diameter + self._margin * 2, diameter + self._margin * 2)
        self._state = "idle"
        self._progress = 0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def state(self) -> str:
        return self._state

    @property
    def progress(self) -> int:
        return self._progress

    def set_state(self, state: str) -> None:
        if state in self._PALETTES:
            self._state = state
            self.update()

    def set_progress(self, value: int) -> None:
        self._progress = max(0, min(100, int(value)))
        self.update()

    def reset(self) -> None:
        self._state = "idle"
        self._progress = 0
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + self._SPEEDS[self._state]) % (2 * math.pi)
        self.update()

    def hideEvent(self, event):  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):  # noqa: N802
        if not self._timer.isActive():
            self._timer.start()
        super().showEvent(event)

    @staticmethod
    def _color(hex_value: str, alpha: int = 255) -> QColor:
        color = QColor(hex_value)
        color.setAlpha(alpha)
        return color

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = self._diameter / 2.0
        c1, c2, c3 = self._PALETTES[self._state]
        phase = self._phase
        boost = 1.0 if self._state == "running" else 0.0
        pulse = 0.5 + 0.5 * math.sin(phase * 1.6)

        # Мягкое внешнее свечение.
        glow_radius = radius * (1.70 + 0.05 * pulse + 0.06 * boost)
        glow = QRadialGradient(cx, cy, glow_radius)
        glow.setColorAt(0.0, self._color(c2, int(110 + 35 * boost)))
        glow.setColorAt(0.45, self._color(c1, 52))
        glow.setColorAt(1.0, self._color(c1, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(
            QRectF(cx - glow_radius, cy - glow_radius,
                   glow_radius * 2, glow_radius * 2)
        )

        # Пульсирующие ореолы-кольца.
        for ring_scale, alpha in ((1.24, 70), (1.38, 36)):
            ring_r = radius * ring_scale + math.sin(phase * 2.0) * 2.5
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._color(c2, int(alpha * (0.65 + 0.35 * pulse))), 1.4))
            painter.drawEllipse(
                QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
            )

        # Вращающиеся орбиты с дугами и светящимися точками.
        orbit_r = radius * 1.15
        orbit_rect = QRectF(cx - orbit_r, cy - orbit_r, orbit_r * 2, orbit_r * 2)
        span = math.radians(58)
        for index in range(3):
            start = phase * (1.35 + index * 0.45) + index * (2 * math.pi / 3)
            pen = QPen(self._color(c3 if index == 0 else c2, 195 - index * 45), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            theta_start_deg = -math.degrees(start + span)
            painter.drawArc(orbit_rect, int(theta_start_deg * 16), int(58 * 16))
            end = start + span
            dot_x = cx + orbit_r * math.cos(end)
            dot_y = cy + orbit_r * math.sin(end)
            dot_r = 3.2 if index == 0 else 2.1
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color("#FFFFFF", 220 if index == 0 else 140))
            painter.drawEllipse(
                QRectF(dot_x - dot_r, dot_y - dot_r, dot_r * 2, dot_r * 2)
            )

        # Тело сферы: объёмный градиент со светлым бликом.
        orb_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
        body = QRadialGradient(
            cx - radius * 0.30, cy - radius * 0.34, radius * 1.55,
            cx - radius * 0.30, cy - radius * 0.34,
        )
        body.setColorAt(0.0, QColor(255, 255, 255, 245))
        body.setColorAt(0.16, self._color("#F5D0FE", 235))
        body.setColorAt(0.44, self._color(c2, 255))
        body.setColorAt(0.74, self._color(c1, 255))
        body.setColorAt(0.93, self._color("#1E1B4B", 255))
        body.setColorAt(1.0, self._color("#0B0A16", 255))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(body)
        painter.drawEllipse(orb_rect)

        # Внутренние «плазменные» дуги, обрезанные по сфере.
        painter.save()
        clip = QPainterPath()
        clip.addEllipse(orb_rect)
        painter.setClipPath(clip)
        painter.translate(cx, cy)
        painter.rotate(math.degrees(phase * 0.9))
        inner = radius * 0.66
        for index, color in enumerate((c3, c2)):
            pen = QPen(self._color(color, 72 if index == 0 else 56), radius * 0.17)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(
                QRectF(-inner, -inner * 0.8, inner * 2, inner * 1.6),
                (index * 130) * 16, 125 * 16,
            )
        painter.restore()

        # Кромка и блик.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._color("#FFFFFF", 90), 1.4))
        painter.drawEllipse(orb_rect.adjusted(0.7, 0.7, -0.7, -0.7))
        highlight = QRadialGradient(
            cx - radius * 0.34, cy - radius * 0.42, radius * 0.58
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 145))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(highlight)
        painter.drawEllipse(
            QRectF(cx - radius * 0.72, cy - radius * 0.80,
                   radius * 0.96, radius * 0.64)
        )

        # Кольцо прогресса вокруг сферы.
        if self._state != "idle" or self._progress > 0:
            ring_r = radius + 10
            ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._color("#2E2848", 255), 3.0))
            painter.drawEllipse(ring_rect)
            if self._progress > 0:
                gradient = QConicalGradient(cx, cy, 90)
                gradient.setColorAt(0.0, self._color(c1, 255))
                gradient.setColorAt(0.5, self._color(c2, 255))
                gradient.setColorAt(1.0, self._color(c3, 255))
                pen = QPen(gradient, 3.2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawArc(
                    ring_rect, 90 * 16, -int(round(3.6 * self._progress * 16))
                )


class _NullWriter:
    """Заглушка stdout/stderr для запуска под pythonw без консоли."""

    encoding = "utf-8"

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def _default_execute(argv: list[str]) -> tuple[int, Path | None]:
    from main import execute

    return execute(argv)


def _refresh_style(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


QSS = """
QMainWindow, QWidget#root {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #12101C, stop:1 #1B1630);
}
QWidget { font-family: "Segoe UI"; }
QLabel { color: #F5F3FF; background: transparent; }
QLabel#appTitle { font-size: 27px; font-weight: 700; }
QLabel#appSubtitle { color: #A39BC0; font-size: 13px; }
QLabel[role="field"] { color: #A39BC0; font-size: 12px; font-weight: 600; }
QLabel[role="cardTitle"] { color: #A39BC0; font-size: 12px; font-weight: 700; letter-spacing: 1px; }
QFrame#card { background: #1E1A30; border: 1px solid #2E2848; border-radius: 16px; }
QLineEdit, QComboBox {
    background: #151226; border: 1px solid #2E2848; border-radius: 10px;
    padding: 9px 12px; color: #F5F3FF; font-size: 14px;
    selection-background-color: #8B5CF6; selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus { border: 1px solid #8B5CF6; }
QLineEdit:disabled, QComboBox:disabled { color: #6E6888; }
QLineEdit[readOnly="true"] { color: #C9C3E0; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox QAbstractItemView {
    background: #1E1A30; color: #F5F3FF; border: 1px solid #2E2848;
    selection-background-color: #8B5CF6; outline: none;
}
QPushButton#chip {
    background: #151226; border: 1px solid #2E2848; border-radius: 14px;
    padding: 6px 10px; color: #C9C3E0; font-size: 12px;
}
QPushButton#chip:hover { border-color: #8B5CF6; color: #F5F3FF; }
QPushButton#chip:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
    border: 1px solid transparent; color: #FFFFFF; font-weight: 700;
}
QPushButton#seg {
    background: #151226; border: 1px solid #2E2848; border-radius: 9px;
    padding: 7px 9px; color: #C9C3E0; font-size: 12px;
}
QPushButton#seg:hover { border-color: #8B5CF6; color: #F5F3FF; }
QPushButton#seg:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
    border: 1px solid transparent; color: #FFFFFF; font-weight: 700;
}
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
    border: none; border-radius: 12px; padding: 13px 18px;
    color: #FFFFFF; font-size: 15px; font-weight: 700;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9B6DF8, stop:1 #F45CA6);
}
QPushButton#primary:pressed { background: #7C3AED; }
QPushButton#primary:disabled { background: #3A3358; color: #8B84A8; }
QPushButton#ghost {
    background: transparent; border: 1px solid #3A3358; border-radius: 10px;
    padding: 9px 14px; color: #F5F3FF; font-size: 13px;
}
QPushButton#ghost:hover { border-color: #8B5CF6; }
QPushButton#mini {
    background: #151226; border: 1px solid #2E2848; border-radius: 9px;
    padding: 6px 10px; color: #C9C3E0; font-size: 12px;
}
QPushButton#mini:hover { border-color: #8B5CF6; color: #FFFFFF; }
QToolButton#materialsToggle {
    background: transparent; border: none; color: #A39BC0;
    font-size: 12px; font-weight: 600; padding: 4px 0;
}
QToolButton#materialsToggle:hover { color: #F5F3FF; }
QProgressBar { background: #151226; border: none; border-radius: 4px; }
QProgressBar::chunk {
    border-radius: 4px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
}
QPlainTextEdit#log {
    background: #131020; border: 1px solid #2A2442; border-radius: 10px;
    color: #B9B3D0; font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 11px; padding: 8px;
}
QLabel#stage { color: #7A7396; font-size: 12px; padding: 3px 2px; }
QLabel#stage[state="active"] { color: #F472B6; font-weight: 700; }
QLabel#stage[state="done"] { color: #34D399; }
QLabel#stage[state="error"] { color: #FB7185; font-weight: 700; }
QLabel#error {
    color: #FDA4AF; background: #3A1524; border: 1px solid #7F1D3A;
    border-radius: 10px; padding: 9px 12px; font-size: 12px;
}
QFrame#resultCard { background: #17202B; border: 1px solid #1F6F55; border-radius: 12px; }
QLabel#resultTitle { color: #6EE7B7; font-size: 14px; font-weight: 700; }
QLabel#resultPath { color: #D1FAE5; font-size: 12px; }
QLabel#formHint { color: #7A7396; font-size: 11px; }
QLabel#status { color: #F5F3FF; font-size: 14px; font-weight: 600; }
"""


class KaraokeWindow(QMainWindow):
    """Главное окно приложения."""

    log_line = Signal(str)
    render_progress = Signal(int)
    finished = Signal(int, object)
    failed = Signal(str)

    def __init__(self, execute_fn=None):
        super().__init__()
        self.execute_fn = execute_fn or _default_execute
        self._running = False
        self._stage_states = ["pending"] * len(STAGE_LABELS)
        self._result_path: Path | None = None
        self.lyrics_path: Path | None = None
        self.audio_path: Path | None = None
        self.resolution_buttons: dict[str, QPushButton] = {}

        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumSize(900, 620)
        self.resize(980, 660)
        self.setStyleSheet(QSS)
        icon_path = ASSETS_DIR / "logo.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(28, 24, 28, 24)
        main_layout.setSpacing(18)
        main_layout.addLayout(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(20)
        body.addWidget(self._build_form_card(), 5)
        body.addWidget(self._build_status_card(), 6)
        main_layout.addLayout(body, 1)

        self.log_line.connect(self._on_log_line)
        self.render_progress.connect(self._on_render_progress)
        self.finished.connect(self._on_finished)
        self.failed.connect(self._on_failed)

    # --- построение интерфейса -------------------------------------------------

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(16)
        logo = QLabel()
        logo_path = ASSETS_DIR / "logo.png"
        if logo_path.is_file():
            pixmap = QPixmap(str(logo_path)).scaled(
                58, 58, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            logo.setPixmap(pixmap)
        header.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel("Караоке")
        title.setObjectName("appTitle")
        subtitle = QLabel("Песня → караоке-видео с текстом и фоном")
        subtitle.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        return header

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "field")
        return label

    def _build_form_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        self.form_card = card
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 20, 22, 22)
        layout.setSpacing(10)

        caption = QLabel("СОЗДАТЬ ВИДЕО")
        caption.setProperty("role", "cardTitle")
        layout.addWidget(caption)
        layout.addSpacing(2)

        layout.addWidget(self._field_label("ПЕСНЯ"))
        self.song_edit = QLineEdit()
        self.song_edit.setPlaceholderText("Например: Кино - Группа крови")
        self.song_edit.setClearButtonEnabled(True)
        layout.addWidget(self.song_edit)
        song_hint = QLabel("Укажите «Исполнитель - Название» — так поиск точнее.")
        song_hint.setObjectName("formHint")
        song_hint.setWordWrap(True)
        layout.addWidget(song_hint)

        layout.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(14)
        language_box = QVBoxLayout()
        language_box.setSpacing(6)
        language_box.addWidget(self._field_label("ЯЗЫК"))
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Авто (по тексту)", None)
        self.lang_combo.addItem("Русский (ru)", "ru")
        self.lang_combo.addItem("English (en)", "en")
        language_box.addWidget(self.lang_combo)
        row.addLayout(language_box, 1)

        quality_box = QVBoxLayout()
        quality_box.setSpacing(6)
        quality_box.addWidget(self._field_label("КАЧЕСТВО"))
        quality_row = QHBoxLayout()
        quality_row.setSpacing(8)
        self.resolution_group = QButtonGroup(self)
        self.resolution_group.setExclusive(True)
        for value, caption in (("720p", "720p · быстрее"), ("1080p", "1080p · лучше")):
            button = QPushButton(caption)
            button.setObjectName("seg")
            button.setCheckable(True)
            self.resolution_group.addButton(button)
            if value == "1080p":
                button.setChecked(True)
            self.resolution_buttons[value] = button
            quality_row.addWidget(button)
        quality_box.addLayout(quality_row)
        row.addLayout(quality_box, 1)
        layout.addLayout(row)

        layout.addSpacing(4)
        self.materials_toggle = QToolButton()
        self.materials_toggle.setObjectName("materialsToggle")
        self.materials_toggle.setText("Свои материалы (необязательно)")
        self.materials_toggle.setCheckable(True)
        self.materials_toggle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.materials_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.materials_toggle.toggled.connect(self._toggle_materials)
        layout.addWidget(self.materials_toggle)

        self.materials_panel = QWidget()
        materials_layout = QVBoxLayout(self.materials_panel)
        materials_layout.setContentsMargins(0, 2, 0, 0)
        materials_layout.setSpacing(8)
        lyrics_row, self.lyrics_edit, self.lyrics_button, self.lyrics_clear = (
            self._path_row("Текст (.txt, .lrc)", "не выбран")
        )
        self.lyrics_button.clicked.connect(self._choose_lyrics)
        self.lyrics_clear.clicked.connect(self._clear_lyrics)
        materials_layout.addWidget(lyrics_row)
        audio_row, self.audio_edit, self.audio_button, self.audio_clear = (
            self._path_row("Аудио (.mp3, .wav, .flac, .m4a)", "не выбран")
        )
        self.audio_button.clicked.connect(self._choose_audio)
        self.audio_clear.clicked.connect(self._clear_audio)
        materials_layout.addWidget(audio_row)
        self.materials_panel.setVisible(False)
        layout.addWidget(self.materials_panel)

        hint = QLabel("Первый запуск дольше: Demucs и Whisper скачивают модели.")
        hint.setObjectName("formHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addStretch(1)
        self.start_button = QPushButton("Создать караоке")
        self.start_button.setObjectName("primary")
        self.start_button.setMinimumHeight(48)
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(self._on_start)
        layout.addWidget(self.start_button)
        return card

    def _path_row(self, label_text: str, placeholder: str):
        wrapper = QWidget()
        column = QVBoxLayout(wrapper)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(5)
        column.addWidget(self._field_label(label_text.upper()))
        row = QHBoxLayout()
        row.setSpacing(8)
        edit = QLineEdit()
        edit.setReadOnly(True)
        edit.setPlaceholderText(placeholder)
        choose = QPushButton("Выбрать…")
        choose.setObjectName("mini")
        clear = QPushButton("×")
        clear.setObjectName("mini")
        clear.setFixedWidth(32)
        row.addWidget(edit, 1)
        row.addWidget(choose)
        row.addWidget(clear)
        column.addLayout(row)
        return wrapper, edit, choose, clear

    def _build_status_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 20, 22, 22)
        layout.setSpacing(12)

        caption = QLabel("ХОД РАБОТЫ")
        caption.setProperty("role", "cardTitle")
        layout.addWidget(caption)

        self.orb = OrbWidget(self, diameter=116)
        layout.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignHCenter)
        self.status_label = QLabel("Готово к запуску")
        self.status_label.setObjectName("status")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        stages_grid = QGridLayout()
        stages_grid.setHorizontalSpacing(8)
        stages_grid.setVerticalSpacing(6)
        self.stage_labels: list[QLabel] = []
        for index, name in enumerate(STAGE_LABELS):
            label = QLabel(f"● {index + 1}. {name}")
            label.setObjectName("stage")
            label.setProperty("state", "pending")
            self.stage_labels.append(label)
            stages_grid.addWidget(label, index // 3, index % 3)
        layout.addLayout(stages_grid)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(150)
        self.log_view.setMaximumBlockCount(500)
        layout.addWidget(self.log_view, 1)

        self.error_label = QLabel()
        self.error_label.setObjectName("error")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self.result_card = QFrame()
        self.result_card.setObjectName("resultCard")
        result_layout = QVBoxLayout(self.result_card)
        result_layout.setContentsMargins(14, 12, 14, 14)
        result_layout.setSpacing(8)
        title = QLabel("Готово!")
        title.setObjectName("resultTitle")
        result_layout.addWidget(title)
        self.result_path_label = QLabel()
        self.result_path_label.setObjectName("resultPath")
        self.result_path_label.setWordWrap(True)
        self.result_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        result_layout.addWidget(self.result_path_label)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.open_button = QPushButton("Открыть видео")
        self.open_button.setObjectName("primary")
        self.open_button.setMinimumHeight(38)
        self.open_button.clicked.connect(self._on_open_video)
        self.folder_button = QPushButton("Показать в папке")
        self.folder_button.setObjectName("ghost")
        self.folder_button.clicked.connect(self._on_show_folder)
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.folder_button)
        buttons.addStretch(1)
        result_layout.addLayout(buttons)
        self.result_card.setVisible(False)
        layout.addWidget(self.result_card)
        return card

    # --- действия с полями ------------------------------------------------------

    def _toggle_materials(self, checked: bool) -> None:
        self.materials_panel.setVisible(checked)
        self.materials_toggle.setArrowType(
            Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow
        )

    def _choose_lyrics(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать текст песни", str(PROJECT_ROOT),
            "Текст (" + " ".join(f"*{ext}" for ext in LYRICS_EXTENSIONS) + ")",
        )
        if path:
            self.lyrics_path = Path(path)
            self.lyrics_edit.setText(path)

    def _clear_lyrics(self) -> None:
        self.lyrics_path = None
        self.lyrics_edit.clear()

    def _choose_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать аудио", str(PROJECT_ROOT),
            "Аудио (" + " ".join(f"*{ext}" for ext in AUDIO_EXTENSIONS) + ")",
        )
        if path:
            self.audio_path = Path(path)
            self.audio_edit.setText(path)

    def _clear_audio(self) -> None:
        self.audio_path = None
        self.audio_edit.clear()

    def _collect_argv(self) -> list[str]:
        resolution = next(
            name for name, button in self.resolution_buttons.items()
            if button.isChecked()
        )
        language = self.lang_combo.currentData()
        return build_argv(
            self.song_edit.text().strip(), "pop", language, resolution,
            self.lyrics_path, self.audio_path,
        )

    # --- запуск и фоновый поток -------------------------------------------------

    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.setVisible(True)

    def _hide_error(self) -> None:
        self.error_label.setText("")
        self.error_label.setVisible(False)

    def _set_stage(self, index: int, state: str) -> None:
        self._stage_states[index] = state
        label = self.stage_labels[index]
        label.setProperty("state", state)
        _refresh_style(label)

    def _set_busy(self, busy: bool) -> None:
        self.form_card.setEnabled(not busy)
        self.start_button.setText("Создаётся…" if busy else "Создать караоке")

    def _prepare_run(self) -> None:
        self._hide_error()
        self.result_card.setVisible(False)
        self._result_path = None
        self.log_view.clear()
        self.orb.set_state("running")
        self.orb.set_progress(0)
        self.status_label.setText("Подготовка…")
        for index in range(len(STAGE_LABELS)):
            self._set_stage(index, "pending")

    def _on_start(self) -> None:
        if self._running:
            return
        error = validate_inputs(self.song_edit.text())
        if error:
            self._show_error(error)
            return
        argv = self._collect_argv()
        self._prepare_run()
        self._running = True
        self._set_busy(True)
        threading.Thread(target=self._worker, args=(argv,), daemon=True).start()

    def _worker(self, argv: list[str]) -> None:
        old_out, old_err = sys.stdout, sys.stderr
        stream = LogStream(on_line=self.log_line.emit,
                           on_percent=self.render_progress.emit)
        sys.stdout = stream
        sys.stderr = stream
        try:
            code, path = self.execute_fn(argv)
        except Exception as exc:  # noqa: BLE001 — любую ошибку показываем в окне
            self.log_line.emit(traceback.format_exc().strip())
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        finally:
            stream.flush()
            sys.stdout, sys.stderr = old_out, old_err
        self.finished.emit(int(code), path)

    # --- слоты сигналов ---------------------------------------------------------

    def _on_log_line(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        stripped = line.strip()
        if stripped.startswith("ОШИБКА"):
            self._show_error(stripped)
        index = stage_index_from_line(line)
        if index is not None:
            for earlier in range(index):
                if self._stage_states[earlier] != "done":
                    self._set_stage(earlier, "done")
            self._set_stage(index, "active")
            self.orb.set_state("running")
            self.orb.set_progress(max(self.orb.progress, index * 16))
            self.status_label.setText(
                f"Этап {index + 1} из {len(STAGE_LABELS)} · {STAGE_STATUS[index]}"
            )

    def _on_render_progress(self, percent: int) -> None:
        if not self._running:
            return
        if self._stage_states[-1] == "active":
            value = min(99, 80 + int(percent * 0.19))
            self.orb.set_progress(max(self.orb.progress, value))
            self.status_label.setText(f"Собираю видео… {percent}%")

    def _on_finished(self, code: int, path) -> None:
        self._running = False
        self._set_busy(False)
        if code == 0 and path is not None:
            for index in range(len(STAGE_LABELS)):
                self._set_stage(index, "done")
            self.orb.set_state("done")
            self.orb.set_progress(100)
            self.status_label.setText("Готово!")
            self._result_path = Path(path)
            self.result_path_label.setText(str(path))
            self.result_path_label.setToolTip(str(path))
            self.result_card.setVisible(True)
            self._hide_error()
            return
        for index, state in enumerate(self._stage_states):
            if state == "active":
                self._set_stage(index, "error")
                break
        self.orb.set_state("error")
        self.status_label.setText("Ошибка — подробности в логе")
        if not self.error_label.text().strip():
            self._show_error("Не удалось создать видео. Подробности — в логе.")
        self.result_card.setVisible(False)

    def _on_failed(self, message: str) -> None:
        self._running = False
        self._set_busy(False)
        for index, state in enumerate(self._stage_states):
            if state == "active":
                self._set_stage(index, "error")
                break
        self.orb.set_state("error")
        self.status_label.setText("Ошибка — подробности в логе")
        self._show_error(f"Непредвиденная ошибка: {message}")
        self.result_card.setVisible(False)

    def _on_open_video(self) -> None:
        if self._result_path is not None and self._result_path.is_file():
            os.startfile(str(self._result_path))  # type: ignore[attr-defined]

    def _on_show_folder(self) -> None:
        if self._result_path is not None:
            subprocess.Popen(["explorer", "/select,", str(self._result_path)])


def main(argv: list[str] | None = None) -> int:
    """Запустить окно приложения; вернуть код выхода Qt."""
    if sys.stdout is None:
        sys.stdout = _NullWriter()
    if sys.stderr is None:
        sys.stderr = _NullWriter()
    app = QApplication.instance() or QApplication(
        sys.argv if argv is None else [sys.argv[0], *argv]
    )
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(QSS)
    window = KaraokeWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
