"""Characterization tests for the stats snapshot.

These pin the numbers every page displays before the aggregator is
rewritten on SQL, so the rewrite can be proven equivalent.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import inspect

from app.cycles import monday_of
from app.extensions import db
from app.games import PROGRAM_SEQUENCE
from app.models import ChallengeCycle, PlaySession, User
from app.stats import build_snapshot, dart_set_breakdown, dart_set_options, load_sessions


def _attempt(
    user,
    *,
    cycle_id=None,
    week=None,
    slug,
    mode,
    points,
    secondary,
    visits,
    played,
    variant="",
    dart_set="",
):
    db.session.add(
        PlaySession(
            user_id=user.id,
            cycle_id=cycle_id,
            week_index=week,
            game_slug=slug,
            mode=mode,
            variant=variant,
            played_at=played,
            points=points,
            secondary=secondary,
            visits=visits,
            darts_thrown=len(visits) * 3,
            dart_set_name=dart_set,
        )
    )


def _seed(app) -> User:
    today = date.today()
    with app.app_context():
        user = User(email="stats@test.local", username="stats")
        user.set_password("stats-password")
        old_cycle = ChallengeCycle(
            user=user,
            number=1,
            start_date=monday_of(today) - timedelta(weeks=30),
            end_date=monday_of(today) - timedelta(weeks=7),
            program_sequence=list(PROGRAM_SEQUENCE),
        )
        current = ChallengeCycle(
            user=user,
            number=2,
            start_date=monday_of(today) - timedelta(weeks=1),
            program_sequence=list(PROGRAM_SEQUENCE),
        )
        db.session.add_all([user, old_cycle, current])
        db.session.flush()

        # Current cycle, week 1 (Double Trouble).
        _attempt(
            user, cycle_id=current.id, week=1, slug="double-trouble",
            mode="challenge", points=300, secondary=60, visits=[3] * 20,
            played=today, dart_set="Target 22g",
        )
        _attempt(
            user, cycle_id=current.id, week=1, slug="double-trouble",
            mode="challenge", points=100, secondary=20, visits=[1] * 20,
            played=today - timedelta(days=3), dart_set="Target 22g",
        )
        # Current cycle, week 2 (Sweet 16) with an equal-points tie.
        _attempt(
            user, cycle_id=current.id, week=2, slug="sweet-16",
            mode="challenge", points=200, secondary=40, visits=[2] * 20,
            played=today, dart_set="Bunting 18g",
        )
        _attempt(
            user, cycle_id=current.id, week=2, slug="sweet-16",
            mode="challenge", points=200, secondary=50, visits=[2] * 20,
            played=today,
        )
        # Old cycle.
        _attempt(
            user, cycle_id=old_cycle.id, week=1, slug="double-trouble",
            mode="challenge", points=400, secondary=60, visits=[3] * 20,
            played=today - timedelta(days=30), dart_set="Target 22g",
        )
        # Bonus games, including a Cricket tie won on hits.
        _attempt(
            user, slug="bobs-27", mode="bonus", variant="classic",
            points=500, secondary=20, visits=[3] * 21,
            played=today - timedelta(days=2), dart_set="Bunting 18g",
        )
        _attempt(
            user, slug="bobs-27", mode="bonus", variant="negative",
            points=100, secondary=10, visits=[1] * 21,
            played=today - timedelta(days=4),
        )
        _attempt(
            user, slug="cricket-count-up", mode="bonus",
            points=30, secondary=12, visits=[[1, 1, 1]] * 7,
            played=today - timedelta(days=5),
        )
        _attempt(
            user, slug="cricket-count-up", mode="bonus",
            points=30, secondary=18, visits=[[2, 1, 0]] * 7,
            played=today, dart_set="Target 22g",
        )
        _attempt(
            user, slug="bullseye-count-up", mode="bonus",
            points=125, secondary=2, visits=[[50, 25, 0], [0, 0, 0]],
            played=today - timedelta(days=1), dart_set="Target 22g",
        )
        db.session.commit()
        return user


def test_snapshot_game_stats_match_orm_reference(app):
    """Differential check: SQL-fact aggregation equals plain ORM iteration."""
    user = _seed(app)
    today = date.today()
    with app.app_context():
        user = db.session.merge(user)
        rows = (
            PlaySession.query.filter_by(user_id=user.id)
            .order_by(PlaySession.played_at.asc(), PlaySession.id.asc())
            .all()
        )
        snapshot = build_snapshot(user, today=today, include_series=True)

        for entry in snapshot["all_games"]:
            game = entry["game"]
            gs = [s for s in rows if s.game_slug == game.slug]
            best = None
            if gs:
                best = max(gs, key=lambda s: (s.points, s.secondary, -s.id))
            ordered = sorted(gs, key=lambda s: (s.played_at, s.id))
            assert entry["attempts"] == len(gs), game.slug
            assert entry["darts_thrown"] == sum(s.darts_thrown for s in gs)
            assert entry["best_points"] == (best.points if best else 0)
            assert entry["best_secondary"] == (best.secondary if best else 0)
            assert entry["average"] == (
                round(sum(s.points for s in gs) / len(gs), 1) if gs else 0
            )
            assert entry["series"] == [
                (s.played_at, s.points, s.id) for s in ordered
            ]


def test_save_stamps_darts_thrown(app, admin_client):
    response = admin_client.post(
        "/api/sessions", json={"week": 1, "visits": [3] * 20}
    )
    assert response.status_code == 200
    with app.app_context():
        assert PlaySession.query.one().darts_thrown == 60


def test_load_sessions_filters_narrow_queries(app):
    user = _seed(app)
    with app.app_context():
        user = db.session.merge(user)
        all_facts = load_sessions(user.id)
        assert len(all_facts) == 10

        bonus = load_sessions(user.id, mode="bonus")
        assert len(bonus) == 5
        assert {f.mode for f in bonus} == {"bonus"}

        cricket = load_sessions(user.id, game_slug="cricket-count-up")
        assert len(cricket) == 2
        assert {f.game_slug for f in cricket} == {"cricket-count-up"}

        cycle_id = next(f.cycle_id for f in all_facts if f.cycle_id)
        in_cycle = load_sessions(user.id, cycle_id=cycle_id)
        assert {f.cycle_id for f in in_cycle} == {cycle_id}

        week_one = load_sessions(user.id, cycle_id=cycle_id, week_index=1)
        assert week_one
        assert {f.week_index for f in week_one} == {1}


def test_snapshot_numbers_are_pinned(app):
    user = _seed(app)
    today = date.today()
    with app.app_context():
        user = db.session.merge(user)
        snapshot = build_snapshot(user, today=today)
        sessions = load_sessions(user.id)

        games = {entry["game"].slug: entry for entry in snapshot["games"]}
        double = games["double-trouble"]
        assert double["attempts"] == 3
        assert double["best_points"] == 400
        assert double["best_secondary"] == 60
        assert double["average"] == 266.7
        assert double["darts_thrown"] == 180
        assert double["last_played"] == today

        sweet = games["sweet-16"]
        # Equal points: the higher secondary total wins the best attempt.
        assert sweet["attempts"] == 2
        assert sweet["best_points"] == 200
        assert sweet["best_secondary"] == 50
        assert sweet["average"] == 200.0
        assert sweet["darts_thrown"] == 120

        bonus = {entry["game"].slug: entry for entry in snapshot["bonus_games"]}
        bob = bonus["bobs-27"]
        assert bob["attempts"] == 2
        assert bob["variant_stats"]["classic"]["best_points"] == 500
        assert bob["variant_stats"]["classic"]["darts_thrown"] == 63
        assert bob["variant_stats"]["negative"]["best_points"] == 100
        assert bob["variant_stats"]["negative"]["darts_thrown"] == 63
        cricket = bonus["cricket-count-up"]
        assert cricket["attempts"] == 2
        assert cricket["best_points"] == 30
        assert cricket["best_secondary"] == 18
        assert cricket["average"] == 30.0
        assert bonus["bullseye-count-up"]["best_points"] == 125

        assert snapshot["program_score"] == 500
        assert snapshot["weeks_played"] == 2
        assert snapshot["cycle_game_best_total"] == 500
        assert snapshot["game_best_total"] == 600
        assert snapshot["sessions_count"] == 10
        assert snapshot["darts_thrown"] == 474
        assert snapshot["cycle_darts_thrown"] == 240
        assert snapshot["streak"] == 6

        # Current weeks: week 1 best 300, week 2 tie resolved to 50 hits.
        assert snapshot["weeks"][0]["best_points"] == 300
        assert snapshot["weeks"][1]["best_points"] == 200
        assert snapshot["weeks"][1]["best_secondary"] == 50

        # Newest first, capped at 8.
        assert len(snapshot["recent"]) == 8

        # Cycle comparison across both cycles.
        comparison = {row["game"].slug: row for row in snapshot["cycle_comparison"]}
        double_cells = {
            cell["cycle"].number: cell["best"].points if cell["best"] else None
            for cell in comparison["double-trouble"]["cells"]
        }
        assert double_cells == {1: 400, 2: 300}
        assert comparison["double-trouble"]["best"].points == 400

        assert dart_set_options(sessions, []) == [
            "Bunting 18g",
            "Target 22g",
        ]
        breakdown = {
            row["name"]: (row["attempts"], row["darts"])
            for row in dart_set_breakdown(sessions)
        }
        assert breakdown[""] == (3, 144)
        assert breakdown["Bunting 18g"] == (2, 123)
        assert breakdown["Target 22g"] == (5, 207)


def test_baseline_schema_declares_query_indexes(app):
    with app.app_context():
        indexes = {
            row["name"]: tuple(row["column_names"])
            for row in inspect(db.engine).get_indexes("play_sessions")
        }
        assert indexes["ix_play_sessions_user_mode_played"] == (
            "user_id",
            "mode",
            "played_at",
        )
        assert indexes["ix_play_sessions_user_game_variant"] == (
            "user_id",
            "game_slug",
            "variant",
        )


def test_baseline_schema_omits_removed_play_session_columns(app):
    with app.app_context():
        columns = {
            column["name"]
            for column in inspect(db.engine).get_columns("play_sessions")
        }
        assert not {
            "metrics",
            "setup",
            "rules_version",
            "updated_at",
        } & columns
