"""Оркестратор пайплайна караоке: поиск → ранжирование → загрузка →
разделение → текст/тайминги → фоны → рендер."""

from pipeline.orchestrator import KaraokePipeline

__all__ = ["KaraokePipeline"]
