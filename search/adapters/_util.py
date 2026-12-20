"""Общие мелочи для HTTP-адаптеров источников."""

from __future__ import annotations

from config import LRCLIB_USER_AGENT

USER_AGENT = LRCLIB_USER_AGENT


def json_or_raise(response, label: str):
    """Проверить HTTP-статус и вернуть JSON; иначе RuntimeError."""
    status = getattr(response, "status_code", 200)
    if status != 200:
        raise RuntimeError(f"{label}: HTTP {status}")
    return response.json()
