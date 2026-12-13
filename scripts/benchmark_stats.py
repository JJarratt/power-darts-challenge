"""Benchmark stats preparation at realistic history sizes.

Usage:
    python scripts/benchmark_stats.py --sizes 1000,10000,50000

Creates a throwaway database, bulk-inserts attempts across all games, and
times the light-fact load versus loading full ORM rows (which decodes every
attempt's visits JSON), then the snapshot with and without chart series.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.config import Config  # noqa: E402
from app.cycles import ensure_cycle  # noqa: E402
from app.extensions import db  # noqa: E402
from app.games import ALL_GAMES, PROGRAM_SEQUENCE  # noqa: E402
from app.models import ChallengeCycle, PlaySession, User  # noqa: E402
from app.stats import (  # noqa: E402
    build_snapshot,
    game_stats,
    load_sessions,
    week_summary,
)


def _visits_for(game) -> list:
    if game.entry == "darts":
        return [[1, 1, 1] for _ in range(game.visits)]
    choice = max(game.points, key=game.points.get) if game.points else 0
    return [choice] * game.visits


def _build_database(path: Path, size: int) -> None:
    class BenchConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = False
        SECRET_KEY = "benchmark-secret-key-0123456789abcdef"
        ADMIN_EMAIL = "bench@example.com"
        ADMIN_PASSWORD = "bench-password"
        ADMIN_USERNAME = "bench"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{path}"

    app = create_app(BenchConfig)
    with app.app_context():
        user = User.query.one()
        cycle = ensure_cycle(user)
        cycle.program_sequence = list(PROGRAM_SEQUENCE)
        db.session.commit()

        rows = []
        today = date.today()
        for index in range(size):
            game = ALL_GAMES[index % len(ALL_GAMES)]
            visits = _visits_for(game)
            is_challenge = not game.is_bonus
            rows.append(
                {
                    "user_id": user.id,
                    "cycle_id": cycle.id if is_challenge else None,
                    "week_index": (index % 24) + 1 if is_challenge else None,
                    "game_slug": game.slug,
                    "mode": "challenge" if is_challenge else "bonus",
                    "variant": game.default_variant,
                    "played_at": today - timedelta(days=index % 365),
                    "points": 100,
                    "secondary": 10,
                    "visits": visits,
                    "darts_thrown": game.darts_for_visits(visits),
                    "dart_set_name": "" if index % 3 else "Target 22g",
                }
            )
            if len(rows) == 1000:
                db.session.bulk_insert_mappings(PlaySession, rows)
                db.session.commit()
                rows = []
        if rows:
            db.session.bulk_insert_mappings(PlaySession, rows)
            db.session.commit()


def _timed(label: str, func, repeats: int = 3) -> tuple[str, float]:
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        func()
        samples.append((time.perf_counter() - started) * 1000)
    return label, round(statistics.median(samples), 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1000,10000")
    args = parser.parse_args()

    for size in [int(value) for value in args.sizes.split(",")]:
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "bench.db"
            _build_database(database, size)

            class BenchConfig(Config):
                TESTING = True
                WTF_CSRF_ENABLED = False
                SECRET_KEY = "benchmark-secret-key-0123456789abcdef"
                ADMIN_EMAIL = "bench@example.com"
                ADMIN_PASSWORD = "bench-password"
                ADMIN_USERNAME = "bench"
                SQLALCHEMY_DATABASE_URI = f"sqlite:///{database}"

            app = create_app(BenchConfig)
            with app.app_context():
                user = User.query.one()
                cycle = ensure_cycle(user)
                game = ALL_GAMES[0]

                def play_prep():
                    summary = week_summary(
                        cycle,
                        1,
                        load_sessions(
                            user.id, cycle_id=cycle.id, week_index=1
                        ),
                    )
                    return game_stats(
                        summary["game"],
                        load_sessions(
                            user.id, game_slug=summary["game"].slug
                        ),
                    )

                def games_prep():
                    bonus = load_sessions(user.id, mode="bonus")
                    return [game_stats(item, bonus) for item in ALL_GAMES if item.is_bonus]

                results = [
                    _timed(
                        "full ORM load (decodes visits)",
                        lambda: PlaySession.query.filter_by(user_id=user.id).all(),
                    ),
                    _timed("light fact load", lambda: load_sessions(user.id)),
                    _timed("play page prep (one game)", play_prep),
                    _timed("bonus games prep", games_prep),
                    _timed(
                        "home snapshot",
                        lambda: build_snapshot(
                            user, cycle, include_comparison=False
                        ),
                    ),
                    _timed(
                        "program snapshot",
                        lambda: build_snapshot(user, cycle),
                    ),
                    _timed(
                        "progress snapshot (series)",
                        lambda: build_snapshot(user, cycle, include_series=True),
                    ),
                ]
                print(f"\n=== {size:,} attempts ===")
                for label, milliseconds in results:
                    print(f"{label:<38} {milliseconds:>8.1f} ms")


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
