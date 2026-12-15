"""Checkout-rate summaries for the early count games."""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.games import GAME_BY_SLUG
from app.models import PlaySession, User
from app.stats import (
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
            "target": "D1",
            "hits": 5,
            "opportunities": 6,
            "pct": 83,
        }
        assert targets["opportunity"] == {
            "target": "D16",
            "hits": 0,
            "opportunities": 6,
            "pct": 0,
        }


def test_double_opportunity_hides_when_the_lowest_targets_are_tied(app):
    with app.app_context():
        user = _admin()
        visits = [3] * 20
        visits[0] = 1
        visits[1] = 1
        _add_attempt(user, "double-trouble", visits, sum(visits))
        db.session.commit()

        targets = double_trouble_target_stats(
            user.id, GAME_BY_SLUG["double-trouble"]
        )
        assert targets["best"]["target"] == "D3"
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
def test_checkout_summary_for_games_2_and_3(app, slug):
    with app.app_context():
        user = _admin()
        visits = [2] * 20
        _add_attempt(user, slug, visits, 40)
        db.session.commit()

        stats = game_stats(
            GAME_BY_SLUG[slug],
            load_sessions(user.id, game_slug=slug),
        )
        assert stats["checkout"] == {
            "attempts": 1,
            "hits": 40,
            "opportunities": 60,
            "average": 40.0,
            "pct": 67,
        }
