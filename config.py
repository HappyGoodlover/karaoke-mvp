"""Настройки проекта: пути, жанровые стили, резолюции и параметры запуска."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent

CACHE_SCHEMA = 1
RENDERER_VERSION = "1"
AUTOLRC_VERSION = "0.3.2"
LRCLIB_USER_AGENT = "KaraokeMVP/0.1 (local app)"

GENRES: tuple[str, ...] = ("pop", "dance", "rock", "metal", "rap", "ballad", "chill")

RESOLUTIONS: dict[str, tuple[int, int]] = {
    "1080p": (1920, 1080),
    "720p": (1280, 720),
}


@dataclass(frozen=True)
class GenreStyle:
    """Визуальный стиль жанра: поисковые запросы фона, палитра и акцент."""

    queries: tuple[str, str, str]
    palette: tuple[str, str, str]
    accent: str


GENRE_STYLES: dict[str, GenreStyle] = {
    "pop": GenreStyle(
        ("colorful concert confetti", "sunset bokeh", "bright stage lights"),
        ("#FF6B6B", "#FFD166", "#06D6A0"), "#FFD166"),
    "dance": GenreStyle(
        ("neon party lights", "club laser show", "festival crowd night"),
        ("#F72585", "#4CC9F0", "#7209B7"), "#F72585"),
    "rock": GenreStyle(
        ("dark concert stage smoke", "electric guitar closeup", "moody spotlight"),
        ("#E63946", "#2B2D42", "#F4A261"), "#E63946"),
    "metal": GenreStyle(
        ("industrial dark texture", "fire sparks black", "abandoned factory"),
        ("#C1121F", "#495057", "#0B090A"), "#C1121F"),
    "rap": GenreStyle(
        ("urban night neon city", "graffiti wall dark", "rain street lights"),
        ("#9D4EDD", "#AACC00", "#3A86FF"), "#AACC00"),
    "ballad": GenreStyle(
        ("soft pastel clouds", "calm lake dawn", "minimal soft light"),
        ("#CDB4DB", "#FFC8DD", "#BDE0FE"), "#FFAFCC"),
    "chill": GenreStyle(
        ("misty forest", "ocean horizon minimal", "cozy window rain"),
        ("#A3B18A", "#F1E9DB", "#8ECAE6"), "#8ECAE6"),
}


@dataclass
class Settings:
    """Параметры одного запуска (заполняются в main.py из аргументов CLI)."""

    song: str
    artist: str | None = None
    genre: str = "pop"
    lang: str | None = None
    lyrics_path: Path | None = None
    audio_path: Path | None = None
    output_dir: Path = PROJECT_ROOT / "output"
    output_path: Path | None = None
    resolution: str = "1080p"
    whisper_model: str = "small"
    demucs_model: str | None = None
    device: str = "auto"
    unsplash_key: str | None = None
    cookies_from_browser: str | None = None
    force: bool = False
    force_stage: str | None = None
    verbose: bool = False
    cache_dir: Path = PROJECT_ROOT / "cache"
    fps: int = 30
    sources: tuple[str, ...] = ("youtube",)
    prefer_official: bool = False
    rank_explain: bool = False
    fallback_transcribe: bool = True

    @property
    def size(self) -> tuple[int, int]:
        """Размер кадра для выбранного разрешения."""
        try:
            return RESOLUTIONS[self.resolution]
        except KeyError:
            available = ", ".join(RESOLUTIONS)
            raise ValueError(
                f"неизвестное разрешение {self.resolution!r}; доступно: {available}"
            ) from None


def load_env() -> None:
    """Подхватить переменные из .env в корне проекта (если файл есть)."""
    load_dotenv(PROJECT_ROOT / ".env")
