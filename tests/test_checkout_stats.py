"""Checkout-rate summaries for the early count games."""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.games import GAME_BY_SLUG
from app.models import PlaySession, User
from app.stats import (
    bobs27_checkout_stats,
    double_trouble_target_stats,
    game_stats,
    load_sessions,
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
