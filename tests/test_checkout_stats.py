"""Checkout-rate summaries for the early count games."""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.games import GAME_BY_SLUG
from app.models import PlaySession, User
from app.stats import (
    bobs27_checkout_stats,
    cricket_mpr_stats,
    double_trouble_target_stats,
    game_stats,
    load_sessions,
    special_visit_stats,
)


def _admin() -> User:
    return User.query.filter_by(email="admin@test.local").one()


def _add_attempt(user: User, slug: str, visits: list[int], secondary: int) -> None:
    game = GAME_BY_SLUG[slug]
    db.session.add(
        PlaySession(
            user_id=user.id,
            game_slug=slug,
            mode="challenge",
            played_at=date(2026, 1, 5),
            points=0,
            secondary=secondary,
            visits=visits,
            darts_thrown=game.darts_for_visits(visits),
        )
    )


def test_double_trouble_checkout_and_target_summary(app):
    with app.app_context():
        user = _admin()
        first = [2] * 20
        first[0] = 3
        first[15] = 0
        second = [1] * 20
        second[0] = 2
        second[15] = 0
        _add_attempt(user, "double-trouble", first, sum(first))
        _add_attempt(user, "double-trouble", second, sum(second))
        db.session.commit()

        game = GAME_BY_SLUG["double-trouble"]
        stats = game_stats(game, load_sessions(user.id, game_slug=game.slug))
        assert stats["checkout"] == {
            "attempts": 2,
            "hits": 59,
            "opportunities": 120,
            "average": 29.5,
            "pct": 49,
        }

        targets = double_trouble_target_stats(user.id, game)
        assert targets["best"] == {
            "targets": ["D1"],
            "hits": 5,
            "opportunities": 6,
            "pct": 83,
        }
        assert targets["opportunity"] == {
            "targets": ["D16"],
            "hits": 0,
            "opportunities": 6,
            "pct": 0,
        }


def test_supplied_attempt_shows_three_tied_best_doubles(app):
    with app.app_context():
        user = _admin()
        visits = [1, 1, 0, 0, 0, 2, 1, 1, 0, 1, 0, 2, 0, 1, 0, 0, 0, 0, 2, 0]
        _add_attempt(user, "double-trouble", visits, sum(visits))
        db.session.commit()

        targets = double_trouble_target_stats(
            user.id, GAME_BY_SLUG["double-trouble"]
        )
        assert targets["best"] == {
            "targets": ["D6", "D12", "D19"],
            "hits": 2,
            "opportunities": 3,
            "pct": 67,
        }
        assert targets["opportunity"] is None


@pytest.mark.parametrize("tie_count", [2, 3])
def test_best_and_opportunity_ties_show_up_to_three_targets(app, tie_count):
    with app.app_context():
        user = _admin()
        visits = [1] * 20
        for index in range(tie_count):
            visits[index] = 3
            visits[19 - index] = 0
        _add_attempt(user, "double-trouble", visits, sum(visits))
        db.session.commit()

        targets = double_trouble_target_stats(
            user.id, GAME_BY_SLUG["double-trouble"]
        )
        best_names = [f"D{index + 1}" for index in range(tie_count)]
        worst_names = [f"D{20 - index}" for index in range(tie_count)]
        assert targets["best"]["targets"] == best_names
        assert targets["best"]["pct"] == 100
        assert targets["opportunity"]["targets"] == list(reversed(worst_names))
        assert targets["opportunity"]["pct"] == 0


def test_four_way_ties_hide_best_and_opportunity(app):
    with app.app_context():
        user = _admin()
        visits = [1] * 20
        for index in range(4):
            visits[index] = 3
            visits[19 - index] = 0
        _add_attempt(user, "double-trouble", visits, sum(visits))
        db.session.commit()

        targets = double_trouble_target_stats(
            user.id, GAME_BY_SLUG["double-trouble"]
        )
        assert targets["best"] is None
        assert targets["opportunity"] is None


def test_no_attempts_has_no_double_summary(app):
    with app.app_context():
        assert (
            double_trouble_target_stats(
                _admin().id, GAME_BY_SLUG["double-trouble"]
            )
            is None
        )


@pytest.mark.parametrize("slug", ["sweet-16", "tops-and-tens"])
def test_games_2_and_3_use_darts_thrown_and_average_secondary(app, slug):
    with app.app_context():
        user = _admin()
        visits = [2] * 20
        _add_attempt(user, slug, visits, 40)
        db.session.commit()

        stats = game_stats(
            GAME_BY_SLUG[slug],
            load_sessions(user.id, game_slug=slug),
        )
        assert stats["checkout"] is None
        assert stats["average_secondary"] == 40.0
        assert stats["max_secondary"] == 40
        assert stats["darts_thrown"] == 60


def test_game_4_darts_thrown_counts_two_dart_finishes(app):
    with app.app_context():
        user = _admin()
        visits = [2] + [0] * 19
        _add_attempt(user, "two-dart-combinations", visits, 1)
        db.session.commit()

        stats = game_stats(
            GAME_BY_SLUG["two-dart-combinations"],
            load_sessions(user.id, game_slug="two-dart-combinations"),
        )
        assert stats["checkout"] is None
        assert stats["average_secondary"] == 1.0
        assert stats["darts_thrown"] == 59


def test_bobs27_checkout_is_variant_specific_and_combined(app):
    with app.app_context():
        user = _admin()
        game = GAME_BY_SLUG["bobs-27"]
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="bobs-27",
                mode="bonus",
                variant="classic",
                played_at=date(2026, 1, 5),
                points=0,
                secondary=5,
                visits=[2, 0, 3],
                darts_thrown=9,
            )
        )
        db.session.add(
            PlaySession(
                user_id=user.id,
                game_slug="bobs-27",
                mode="bonus",
                variant="negative",
                played_at=date(2026, 1, 6),
                points=0,
                secondary=40,
                visits=[2] * 20 + [3],
                darts_thrown=63,
            )
        )
        db.session.commit()

        summary = bobs27_checkout_stats(user.id, game)
        assert summary["pct"] == 65
        assert summary["hits"] == 45
        assert summary["opportunities"] == 69
        assert summary["variant_pcts"] == {"classic": 56, "negative": 67}


def test_special_visit_stats_count_171s_and_180s(app):
    with app.app_context():
        user = _admin()
        switch_visits = [[0, 0, 0] for _ in range(20)]
        switch_visits[1] = [5, 5, 5]
        switch_visits[2] = [5, 5, 5]
        switch_visits[3] = [5, 5, 2]
        _add_attempt(user, "switch-hitter", switch_visits, 8)
        treble_visits = [[0, 0, 0] for _ in range(20)]
        treble_visits[4] = [5, 5, 5]
        _add_attempt(user, "trebles-for-show", treble_visits, 3)
        db.session.commit()

        assert special_visit_stats(
            user.id, GAME_BY_SLUG["switch-hitter"]
        ) == {"label": "171s", "value": 2, "suffix": ""}
        assert special_visit_stats(
            user.id, GAME_BY_SLUG["trebles-for-show"]
        ) == {"label": "180s", "value": 1, "suffix": ""}


def test_bully_bully_miss_rate_counts_misses_and_all_darts(app):
    with app.app_context():
        user = _admin()
        visits = [[0, 2, 5] for _ in range(20)]
        _add_attempt(user, "bully-bully", visits, 20)
        db.session.commit()

        assert special_visit_stats(
            user.id, GAME_BY_SLUG["bully-bully"]
        ) == {"label": "Miss rate", "value": 33, "suffix": "%"}


@pytest.mark.parametrize(
    "slug,expected",
    [
        ("switch-hitter", {"label": "171s", "value": 0, "suffix": ""}),
        ("bully-bully", {"label": "Miss rate", "value": 0, "suffix": "%"}),
        ("trebles-for-show", {"label": "180s", "value": 0, "suffix": ""}),
    ],
)
def test_special_visit_stats_return_zero_without_attempts(app, slug, expected):
    with app.app_context():
        assert special_visit_stats(_admin().id, GAME_BY_SLUG[slug]) == expected


def _add_cricket_attempt(user: User, marks: int, rounds: int) -> None:
    db.session.add(
        PlaySession(
            user_id=user.id,
            game_slug="cricket-count-up",
            mode="bonus",
            played_at=date(2026, 1, 5),
            points=marks,
            secondary=0,
            visits=[[0, 0, 0]] * rounds,
            darts_thrown=rounds * 3,
        )
    )


def test_cricket_mpr_weights_marks_by_rounds(app):
    with app.app_context():
        user = _admin()
        for marks in (48, 42, 39):
            _add_cricket_attempt(user, marks, rounds=7)
        db.session.commit()

        assert cricket_mpr_stats(user.id, GAME_BY_SLUG["cricket-count-up"]) == {
            "mpr": 6.1,
            "marks": 129,
            "rounds": 21,
            "attempts": 3,
        }


def test_cricket_mpr_zero_and_partial_rounds(app):
    with app.app_context():
        user = _admin()
        assert cricket_mpr_stats(user.id, GAME_BY_SLUG["cricket-count-up"]) == {
            "mpr": 0.0,
            "marks": 0,
            "rounds": 0,
            "attempts": 0,
        }
        _add_cricket_attempt(user, 9, rounds=3)
        db.session.commit()
        assert cricket_mpr_stats(user.id, GAME_BY_SLUG["cricket-count-up"])["mpr"] == 3.0


def test_cricket_mpr_only_for_cricket(app):
    with app.app_context():
        assert cricket_mpr_stats(_admin().id, GAME_BY_SLUG["bobs-27"]) is None
