"""Golden tests for the scoring engine and the 24 week mapping."""

from __future__ import annotations

import pytest

from app.games import (
    ALL_GAMES,
    BONUS_GAMES,
    GAMES,
    GAME_BY_SLUG,
    PROGRAM_MAX_POINTS,
    PROGRAM_SEQUENCE,
    TOTAL_MAX_POINTS,
    VISITS_PER_SESSION,
    WEEKS,
    normalize_visit,
    phase_for_week,
    score_attempt,
)


def score_visits(game, visits, *, require_complete=True):
    result = score_attempt(game, visits, require_complete=require_complete)
    return result.points, result.secondary


def score_visit(game, raw, index=0):
    value = normalize_visit(game, raw, index)
    if game.scoring == "cricket":
        return (
            sum(game.points_for_visit(index, dart) for dart in value),
            sum(1 for dart in value if dart > 0),
        )
    if game.scoring == "bullseye":
        return sum(value), sum(1 for dart in value if dart == 50)
    if game.is_darts:
        points = sum(value)
        if game.bonus_points and all(dart == game.bonus_dart_value for dart in value):
            points += game.bonus_points
        return points, sum(1 for dart in value if dart == game.bonus_dart_value)
    return (
        game.points_for_visit(index, int(value)),
        game.secondary_for_visit(index, int(value)),
    )


def max_score_for(game):
    if game.open_ended:
        return None, None
    if game.scoring == "cricket":
        best_per_visit = sum(
            max(mapping.values()) for mapping in game.points_by_visit
        )
        return best_per_visit * game.darts_per_visit, game.max_secondary
    if game.scoring == "bobs27":
        result = score_attempt(
            game, [3] * game.visits, variant="negative", require_complete=True
        )
        return result.points, game.max_secondary
    if game.is_darts:
        best = max(int(o["value"]) for o in game.dart_options)
        per_visit = best * 3 + game.bonus_points
        return per_visit * game.visits, 3 * game.visits
    best_choice = max(game.points, key=lambda key: game.points[key])
    return (
        game.points[best_choice] * game.visits,
        max(game.secondary.values()) * game.visits,
    )


EXPECTED_MAX = {
    "double-trouble": 300,
    "sweet-16": 300,
    "tops-and-tens": 300,
    "two-dart-combinations": 300,
    "around-the-compass": 500,
    "tons-up": 400,
    "route-64": 400,
    "eighty-threw": 400,
    "shanghai-nights": 400,
    "switch-hitter": 500,
    "bully-bully": 500,
    "trebles-for-show": 600,
}


def test_twelve_unique_games_in_order():
    assert len(GAMES) == 12
    assert [g.order for g in GAMES] == list(range(1, 13))
    assert len({g.slug for g in GAMES}) == 12
    assert [g.slug for g in GAMES] == list(EXPECTED_MAX)


def test_maxima_and_total():
    assert {g.slug: g.max_points for g in GAMES} == EXPECTED_MAX
    assert TOTAL_MAX_POINTS == 4900
    assert PROGRAM_MAX_POINTS == 2 * TOTAL_MAX_POINTS
    for game in GAMES:
        assert game.max_points == max_score_for(game)[0]


def test_every_game_reaches_its_advertised_max():
    for game in GAMES:
        if game.is_darts:
            best = max(int(o["value"]) for o in game.dart_options)
            visits = [[best, best, best] for _ in range(VISITS_PER_SESSION)]
        else:
            best_choice = max(game.points, key=lambda k: game.points[k])
            visits = [best_choice] * VISITS_PER_SESSION
        points, secondary = score_visits(game, visits)
        assert points == game.max_points, game.slug
        assert secondary == game.max_secondary, game.slug


def test_week_mapping_repeats_after_twelve():
    assert WEEKS == 24
    assert len(PROGRAM_SEQUENCE) == WEEKS
    for week in range(1, 13):
        expected = GAMES[week - 1].slug
        assert PROGRAM_SEQUENCE[week - 1] == expected
        assert PROGRAM_SEQUENCE[week + 12 - 1] == expected
    assert GAME_BY_SLUG[PROGRAM_SEQUENCE[12]].name == "Double Trouble"
    assert GAME_BY_SLUG[PROGRAM_SEQUENCE[23]].name == "Trebles For Show"


@pytest.mark.parametrize(
    "slug,visits,expected",
    [
        ("double-trouble", [0] * 20, 0),
        ("double-trouble", [3] * 20, 300),
        ("sweet-16", [1] * 20, 100),
        ("tops-and-tens", [2] * 20, 200),
        ("two-dart-combinations", [0] * 20, 0),
        ("two-dart-combinations", [2] * 20, 300),
        ("two-dart-combinations", [3] * 20, 300),
        ("around-the-compass", [1] * 20, 100),
        ("around-the-compass", [2] * 20, 200),
        ("around-the-compass", [3] * 20, 500),
        ("tons-up", [3] * 20, 200),
        ("tons-up", [2] * 20, 400),
        ("route-64", [2] * 20, 400),
        ("eighty-threw", [3] * 20, 200),
        ("shanghai-nights", [1] * 20, 200),
        ("shanghai-nights", [2] * 20, 400),
        ("switch-hitter", [[0, 0, 0]] * 20, 0),
        ("switch-hitter", [[2, 2, 2]] * 20, 120),
        ("switch-hitter", [[5, 5, 5]] * 20, 500),
        ("bully-bully", [[2, 2, 2]] * 20, 120),
        ("bully-bully", [[5, 5, 5]] * 20, 500),
        ("trebles-for-show", [[2, 2, 2]] * 20, 120),
        ("trebles-for-show", [[5, 5, 5]] * 20, 600),
    ],
)
def test_golden_visit_totals(slug, visits, expected):
    game = GAME_BY_SLUG[slug]
    points, _secondary = score_visits(game, visits)
    assert points == expected


def test_darts_bonus_and_secondary():
    game = GAME_BY_SLUG["trebles-for-show"]
    points, secondary = score_visits(game, [[5, 5, 5]] * VISITS_PER_SESSION)
    assert points == 20 * (15 + 15)
    assert secondary == 60

    game = GAME_BY_SLUG["switch-hitter"]
    points, secondary = score_visits(game, [[5, 0, 2]] * VISITS_PER_SESSION)
    assert points == 20 * 7
    assert secondary == 20


def test_secondary_totals():
    doubles = GAME_BY_SLUG["double-trouble"]
    assert score_visits(doubles, [3] * 20)[1] == 60
    finishes = GAME_BY_SLUG["tons-up"]
    assert score_visits(finishes, [2] * 20)[1] == 20
    assert score_visits(finishes, [3] * 20)[1] == 20


def test_normalize_and_validation():
    doubles = GAME_BY_SLUG["double-trouble"]
    assert normalize_visit(doubles, "2") == 2
    with pytest.raises(ValueError):
        normalize_visit(doubles, 4)
    with pytest.raises(ValueError):
        normalize_visit(doubles, "abc")

    darts = GAME_BY_SLUG["bully-bully"]
    assert normalize_visit(darts, [5, 2, 0]) == [5, 2, 0]
    with pytest.raises(ValueError):
        normalize_visit(darts, [5, 2])
    with pytest.raises(ValueError):
        normalize_visit(darts, [5, 2, 3])

    with pytest.raises(ValueError):
        score_visits(doubles, [3] * 19)
    with pytest.raises(ValueError):
        score_visits(doubles, [3] * 21)


def test_visit_labels_are_short():
    expected = {
        "sweet-16": "32",
        "tops-and-tens": "40",
        "around-the-compass": "24",
        "tons-up": "100",
        "route-64": "64",
        "eighty-threw": "82",
        "shanghai-nights": "120",
        "switch-hitter": "T19",
        "bully-bully": "Bull",
        "trebles-for-show": "T20",
    }
    for slug, label in expected.items():
        game = GAME_BY_SLUG[slug]
        assert game.target_for_visit(0) == label
        assert game.target_for_visit(VISITS_PER_SESSION - 1) == label
    assert GAME_BY_SLUG["double-trouble"].target_for_visit(19) == "D20"
    assert GAME_BY_SLUG["two-dart-combinations"].target_for_visit(0) == "41"


def test_zero_choice_is_miss():
    for game in GAMES:
        if game.is_darts:
            assert game.dart_options[0]["label"] == "Miss"
        else:
            assert game.choice_labels[0] == "Miss"


def test_registry_contract_for_every_game():
    assert len({game.slug for game in ALL_GAMES}) == len(ALL_GAMES)
    assert len(PROGRAM_SEQUENCE) == WEEKS
    assert all(slug in GAME_BY_SLUG for slug in PROGRAM_SEQUENCE)
    for game in ALL_GAMES:
        assert game.visits > 0
        assert game.darts_per_visit > 0
        assert game.entry in {"count", "finish", "darts"}
        assert game.scoring in {"standard", "bobs27", "cricket", "bullseye"}
        assert game.secondary_label
        if game.entry == "darts":
            assert game.dart_options
            assert any(option["value"] == 0 for option in game.dart_options)
        else:
            assert game.choices
            assert 0 in game.choices
        if game.max_points is not None:
            assert max_score_for(game)[0] == game.max_points
        if game.variants:
            assert game.default_variant in {v.key for v in game.variants}


def test_bonus_games_are_registered():
    assert [game.slug for game in BONUS_GAMES] == [
        "bobs-27",
        "cricket-count-up",
        "bullseye-count-up",
    ]
    for slug in ("bobs-27", "cricket-count-up", "bullseye-count-up"):
        assert GAME_BY_SLUG[slug].is_bonus
        assert GAME_BY_SLUG[slug].slug not in PROGRAM_SEQUENCE


def test_score_visit_uses_special_game_secondary_rules():
    cricket = GAME_BY_SLUG["cricket-count-up"]
    assert score_visit(cricket, [1, 2, 0], index=0) == (3, 2)
    assert score_visit(cricket, [2, 0, 0], index=6) == (2, 1)

    bullseye = GAME_BY_SLUG["bullseye-count-up"]
    assert score_visit(bullseye, [50, 50, 25]) == (125, 2)
    assert max_score_for(bullseye) == (None, None)


def test_bullseye_count_up_scoring():
    game = GAME_BY_SLUG["bullseye-count-up"]
    assert game.open_ended
    assert game.scoring == "bullseye"
    assert game.category == "Bulls"
    assert [option["value"] for option in game.dart_options] == [0, 25, 50]

    # An immediate bust scores nothing.
    assert score_visits(game, [[0, 0, 0]]) == (0, 0)
    # A single 25 keeps the game alive, then the busting round ends it.
    assert score_visits(game, [[25, 0, 0], [0, 0, 0]]) == (25, 0)
    # Bulls score 50 and count as the secondary stat.
    assert score_visits(game, [[50, 25, 0], [50, 50, 0], [0, 0, 0]]) == (175, 3)

    # Darts thrown counts every dart, including the busting round.
    assert game.darts_for_visits([[50, 0, 0], [0, 0, 0]]) == 6

    with pytest.raises(ValueError):
        score_visits(game, [[25, 0, 0]])  # never busted
    with pytest.raises(ValueError):
        score_visits(game, [[0, 0, 0], [25, 0, 0]])  # rounds after the bust
    with pytest.raises(ValueError):
        score_visits(game, [[10, 0, 0], [0, 0, 0]])  # invalid dart value
    with pytest.raises(ValueError):
        score_visits(game, [[25, 0], [0, 0, 0]])  # wrong dart count


def test_cricket_count_up_scoring():
    game = GAME_BY_SLUG["cricket-count-up"]
    assert game.visits == 7
    assert [game.target_for_visit(i) for i in range(7)] == [
        "20", "19", "18", "17", "16", "15", "Bull"
    ]
    assert game.pad == "cricket"
    assert game.score_unit == "marks"
    assert max_score_for(game) == (60, 21)

    # Perfect rounds: trebles on 20-15 (9 marks each), double bulls (2 each).
    assert score_visits(game, [[3, 3, 3]] * 6 + [[2, 2, 2]]) == (60, 21)
    # Every dart a single is one mark, outer bulls included.
    assert score_visits(game, [[1, 1, 1]] * 7) == (21, 21)
    assert score_visits(game, [[0, 0, 0]] * 7) == (0, 0)
    assert score_visits(game, [[0, 0, 0]] * 6 + [[1, 1, 1]]) == (3, 3)
    # A mixed round, and darts thrown counts every dart.
    assert score_visits(game, [[2, 1, 0]] + [[0, 0, 0]] * 6) == (3, 2)
    assert game.darts_for_visits([[0, 0, 0]] * 7) == 21

    with pytest.raises(ValueError):
        score_visits(game, [[0, 0, 0]] * 6)
    with pytest.raises(ValueError):
        score_visits(game, [[0, 0]] * 7)
    with pytest.raises(ValueError):
        score_visits(game, [[4, 0, 0]] + [[0, 0, 0]] * 6)
    # There is no treble bull.
    with pytest.raises(ValueError):
        score_visits(game, [[0, 0, 0]] * 6 + [[3, 0, 0]])


def test_phase_mapping():
    assert phase_for_week(1) == 1
    assert phase_for_week(12) == 1
    assert phase_for_week(13) == 2
    assert phase_for_week(24) == 2


def test_bobs_27_numbers():
    game = GAME_BY_SLUG["bobs-27"]
    assert game.visits == 21
    assert game.start_points == 27
    assert game.max_points == 1437

    perfect = score_attempt(game, [3] * 21, "classic")
    assert perfect.points == 1437
    assert perfect.secondary == 60
    assert perfect.ended_reason == "complete"

    all_miss = score_attempt(game, [0] * 21, "negative")
    assert all_miss.points == 27 - sum(2 * n for n in range(1, 21)) - 50
    assert all_miss.ended_reason == "complete"


def test_bobs_27_classic_bust_keeps_partial_rounds():
    game = GAME_BY_SLUG["bobs-27"]
    result = score_attempt(game, [0, 0, 0, 0, 0], "classic")
    assert result.points == -3
    assert result.complete is True
    assert result.ended_reason == "bust"

    with pytest.raises(ValueError):
        score_attempt(game, [0, 0, 0, 0, 3], "classic")


def test_bobs_27_negative_requires_all_rounds():
    game = GAME_BY_SLUG["bobs-27"]
    with pytest.raises(ValueError):
        score_attempt(game, [3] * 20, "negative")
    with pytest.raises(ValueError):
        score_attempt(game, [3] * 21, "not-a-variant")

