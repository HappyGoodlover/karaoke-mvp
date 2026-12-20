import logging

import pytest

from ranking import (RankingWeights, pick_best, score_candidate,
                     score_candidates, target_duration)
from search import TrackCandidate
from utils import DownloadError


def make(source="youtube", title="Chop Suey!", artist="System of a Down",
         duration=210.0, url="https://youtu.be/1", download_url="https://youtu.be/1",
         **kwargs):
    return TrackCandidate(
        source=source, title=title, artist=artist, duration_sec=duration,
        url=url, download_url=download_url, **kwargs,
    )


def test_pick_best_prefers_official_studio_over_noisy_versions():
    candidates = [
        make(title="System Of A Down - Chop Suey! (Karaoke Version)",
             artist="Karaoke Band", duration=210.0, url="u1", download_url="u1"),
        make(title="System Of A Down - Chop Suey! (Live at Rock Am Ring)",
             artist="System of a Down", duration=230.0, url="u2", download_url="u2"),
        make(source="deezer", title="Chop Suey!", artist="System of a Down",
             duration=210.0, url="d1", download_url=None, is_official=True,
             album="Toxicity"),
        make(title="System of a Down - Chop Suey! (Official Video)",
             artist="System of a Down", duration=211.0, url="y1",
             download_url="y1", is_official=True),
    ]
    best = pick_best(
        candidates, query_title="Chop Suey!", query_artist="System of a Down"
    )
    assert best.artist == "System of a Down"
    assert "Karaoke" not in best.title and "Live" not in best.title
    assert best.source in ("deezer", "youtube")


def test_noise_keywords_penalized_in_title_and_artist():
    clean = make(title="Chop Suey!", artist="System of a Down", is_official=True)
    live = make(title="Chop Suey! (Live)", artist="System of a Down", is_official=True)
    tribute = make(title="Chop Suey!", artist="System Of A Down Tribute",
                   is_official=True)
    clean_score = score_candidate(
        clean, query_title="Chop Suey!", query_artist="System of a Down",
        target=210.0,
    )
    live_score = score_candidate(
        live, query_title="Chop Suey!", query_artist="System of a Down",
        target=210.0,
    )
    tribute_score = score_candidate(
        tribute, query_title="Chop Suey!", query_artist="System of a Down",
        target=210.0,
    )
    assert clean_score.noise_penalty == 0
    assert live_score.noise_penalty > 0 and live_score.total < clean_score.total
    assert tribute_score.noise_penalty > 0
    assert tribute_score.total < clean_score.total


def test_duration_cut_is_penalized():
    normal = make(duration=210.0, is_official=True)
    cut = make(duration=100.0, is_official=True)
    normal_score = score_candidate(
        normal, query_title="Chop Suey!", query_artist="System of a Down",
        target=210.0,
    )
    cut_score = score_candidate(
        cut, query_title="Chop Suey!", query_artist="System of a Down",
        target=210.0,
    )
    assert cut_score.duration < normal_score.duration
    assert any("обрезка" in note for note in cut_score.notes)


def test_unavailable_candidate_never_wins():
    unavailable = make(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration=210.0, url="d1", download_url=None, is_official=True,
        available=False, album="Toxicity",
    )
    playable = make(
        title="System of a Down - Chop Suey! (Official Video)",
        artist="System of a Down", duration=211.0, is_official=True,
    )
    best = pick_best(
        [unavailable, playable],
        query_title="Chop Suey!", query_artist="System of a Down",
    )
    assert best is playable


def test_prefer_official_changes_score():
    official = make(source="deezer", title="Chop Suey!", artist="System of a Down",
                    duration=210.0, url="d", download_url=None, is_official=True)
    upload = make(title="System of a Down - Chop Suey! (Official Video)",
                  artist="System of a Down", duration=210.0, is_official=False)
    without = {id(c): s.total for c, s in score_candidates(
        [official, upload], query_title="Chop Suey!", query_artist="System of a Down",
    )}
    with_pref = {id(c): s.total for c, s in score_candidates(
        [official, upload], query_title="Chop Suey!", query_artist="System of a Down",
        prefer_official=True,
    )}
    assert with_pref[id(official)] - without[id(official)] == pytest.approx(15.0)
    assert with_pref[id(upload)] == without[id(upload)]


def test_custom_weights_are_configurable():
    right = make(title="System of a Down - Chop Suey!", artist="System of a Down",
                 duration=210.0)
    wrong_artist = make(title="Chop Suey!", artist="Some Cover Band",
                        duration=210.0, is_official=False)
    default_best = pick_best(
        [right, wrong_artist], query_title="Chop Suey!",
        query_artist="System of a Down",
    )
    assert default_best is right
    weights = RankingWeights(title=100, artist=0, duration=0, quality=0,
                             official=0, metadata=0, noise_penalty=0)
    title_only_best = pick_best(
        [right, wrong_artist], query_title="Chop Suey!",
        query_artist="System of a Down", weights=weights,
    )
    assert title_only_best in (right, wrong_artist)


def test_target_duration_prefers_official_median():
    candidates = [
        make(duration=400.0, is_official=False),
        make(duration=200.0, is_official=True),
        make(duration=210.0, is_official=True),
    ]
    assert target_duration(candidates) == 205.0


def test_pick_best_logs_reasons_and_explain(caplog):
    logger = logging.getLogger("karaoke")
    caplog.set_level(logging.INFO, logger="karaoke")
    candidates = [
        make(title="Chop Suey! (Live)", artist="System of a Down", duration=230.0),
        make(title="Chop Suey!", artist="System of a Down", duration=210.0,
             is_official=True),
    ]
    best = pick_best(
        candidates, query_title="Chop Suey!", query_artist="System of a Down",
        logger=logger, explain=True,
    )
    assert best.title == "Chop Suey!"
    assert "Рейтинг кандидатов" in caplog.text
    assert "[rank]" in caplog.text
    assert "Выбран кандидат" in caplog.text
    assert "совпадение названия" in caplog.text


def test_pick_best_empty_raises():
    with pytest.raises(DownloadError):
        pick_best([], query_title="x", query_artist="y")
