"""Game definitions and the scoring engine.

Everything here is pure Python: no Flask, no database. The web layer and the
tests share these functions, and the browser mirrors the arithmetic for live
feedback only -- the server always recomputes the official score.

The registry is intentionally generic. A future game can declare a different
number of visits, a different number of darts per visit, a starting score,
variants, extra result metrics, or a custom scoring strategy without changing
the database schema or the play/history/progress templates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

WEEKS = 24
VISITS_PER_SESSION = 20
PHASE_WEEKS = 12


@dataclass(frozen=True)
class Variant:
    """A playable mode of a game (for example Classic / Negative)."""

    key: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class Metric:
    """An extra, named result tracked alongside the primary result."""

    key: str
    label: str
    max_value: int | None = None


@dataclass(frozen=True)
class AttemptScore:
    """The official result of one attempt."""

    points: int
    secondary: int
    metrics: Mapping[str, int]
    complete: bool
    ended_reason: str


@dataclass(frozen=True)
class Game:
    # -- identity ---------------------------------------------------------
    slug: str
    name: str
    order: int
    max_points: int | None
    secondary_label: str
    max_secondary: int
    entry: str  # "count" | "finish" | "darts"
    tagline: str
    rules: str
    kind: str = "challenge"  # "challenge" | "bonus"
    category: str = ""

    # -- input ------------------------------------------------------------
    choices: tuple[int, ...] = ()
    choice_labels: Mapping[int, str] = field(default_factory=dict)
    points: Mapping[int, int] = field(default_factory=dict)
    secondary: Mapping[int, int] = field(default_factory=dict)
    dart_options: tuple[Mapping[str, object], ...] = ()
    bonus_points: int = 0
    bonus_dart_value: int = 0
    visit_targets: tuple[str, ...] = ()
    visit_label: str = ""
    visit_noun: str = "Visit"
    visits: int = VISITS_PER_SESSION
    darts_per_visit: int = 3
    # Optional score-pad layout: "" is the default pad, "cricket" draws a
    # single D / number / T row for the current target.
    pad: str = ""
    # Open-ended games keep playing until a busting round, so the score pad
    # appends rounds instead of filling a fixed total. ``visits`` is then only
    # the safety cap, not a rule the player sees.
    open_ended: bool = False
    # Some routines finish early within a visit (for example "Out in 2").
    # Values not listed here count as a full visit.
    darts_by_value: Mapping[int, int] = field(default_factory=dict)

    # -- scoring ----------------------------------------------------------
    scoring: str = "standard"  # "standard" | "bobs27" | "cricket" | "bullseye"
    start_points: int = 0
    points_by_visit: tuple[Mapping[int, int], ...] = ()
    secondary_by_visit: tuple[Mapping[int, int], ...] = ()
    finish_mode: str = "fixed"  # "fixed" | "bust"
    variants: tuple[Variant, ...] = ()
    lower_is_better: bool = False
    score_unit: str = "points"
    extra_metrics: tuple[Metric, ...] = ()

    # -- helpers ---------------------------------------------------------
    @property
    def is_darts(self) -> bool:
        return self.entry == "darts"

    def darts_for_visit(self, raw: object) -> int:
        """Darts actually thrown for one stored visit.

        Dart-entry games store one result per dart, so the length of that list
        is the count. Other games store one result per visit; most use every
        dart, but checkout choices such as "Out in 2" finish early.
        """
        if self.is_darts:
            return len(raw)  # type: ignore[arg-type]
        return self.darts_by_value.get(int(raw), self.darts_per_visit)

    def darts_for_visits(self, visits: Sequence[object] | None) -> int:
        """Total darts actually thrown across stored visits."""
        return sum(self.darts_for_visit(raw) for raw in (visits or []))

    @property
    def is_bonus(self) -> bool:
        return self.kind == "bonus"

    @property
    def has_variants(self) -> bool:
        return bool(self.variants)

    @property
    def default_variant(self) -> str:
        return self.variants[0].key if self.variants else ""

    def target_for_visit(self, index: int) -> str:
        """Human label for a 0-based visit index."""
        if self.visit_targets:
            return self.visit_targets[index % len(self.visit_targets)]
        if self.visit_label:
            return self.visit_label
        return self.tagline

    def choice_label(self, value: int, index: int | None = None) -> str:
        label = self.choice_labels.get(value)
        if label:
            return label
        return str(value)

    def points_for_visit(self, index: int, value: int) -> int:
        if self.points_by_visit:
            return self.points_by_visit[index % len(self.points_by_visit)].get(value, 0)
        return self.points.get(value, 0)

    def secondary_for_visit(self, index: int, value: int) -> int:
        if self.secondary_by_visit:
            return self.secondary_by_visit[index % len(self.secondary_by_visit)].get(
                value, 0
            )
        return self.secondary.get(value, 0)

    def config(self) -> dict:
        """JSON-friendly payload consumed by the score pad."""
        points_by_visit = [
            {str(k): v for k, v in (self.points_by_visit[i].items() if self.points_by_visit else self.points.items())}
            for i in range(self.visits)
        ]
        secondary_by_visit = [
            {
                str(k): v
                for k, v in (
                    self.secondary_by_visit[i].items()
                    if self.secondary_by_visit
                    else self.secondary.items()
                )
            }
            for i in range(self.visits)
        ]
        return {
            "slug": self.slug,
            "name": self.name,
            "kind": self.kind,
            "category": self.category,
            "entry": self.entry,
            "maxPoints": self.max_points,
            "secondaryLabel": self.secondary_label,
            "maxSecondary": self.max_secondary,
            "scoreUnit": self.score_unit,
            "lowerIsBetter": self.lower_is_better,
            "choices": list(self.choices),
            "choiceLabels": {str(k): v for k, v in self.choice_labels.items()},
            "points": {str(k): v for k, v in self.points.items()},
            "secondary": {str(k): v for k, v in self.secondary.items()},
            "pointsByVisit": points_by_visit,
            "secondaryByVisit": secondary_by_visit,
            "dartOptions": [dict(o) for o in self.dart_options],
            "bonusPoints": self.bonus_points,
            "bonusDartValue": self.bonus_dart_value,
            "visits": self.visits,
            "dartsPerVisit": self.darts_per_visit,
            "pad": self.pad,
            "openEnded": self.open_ended,
            "visitNoun": self.visit_noun,
            "targets": [self.target_for_visit(i) for i in range(self.visits)],
            "startPoints": self.start_points,
            "scoring": self.scoring,
            "finishMode": self.finish_mode,
            "variants": [
                {"key": v.key, "label": v.label, "description": v.description}
                for v in self.variants
            ],
        }


# ---------------------------------------------------------------------------
# The twelve weekly challenge games
# ---------------------------------------------------------------------------

DOUBLE_TROUBLE = Game(
    slug="double-trouble",
    name="Double Trouble",
    order=1,
    max_points=300,
    secondary_label="Doubles",
    max_secondary=60,
    entry="count",
    category="Doubles",
    tagline="Three darts at every double, D1 through D20.",
    rules=(
        "Throw three darts at each double in turn: three at double one, three at "
        "double two, and so on through to double top. Score five points for every "
        "double hit. 15 points are available every three darts, 300 overall."
    ),
    choices=(0, 1, 2, 3),
    choice_labels={0: "Miss", 1: "1 double", 2: "2 doubles", 3: "3 doubles"},
    points={0: 0, 1: 5, 2: 10, 3: 15},
    secondary={0: 0, 1: 1, 2: 2, 3: 3},
    visit_targets=tuple(f"D{i}" for i in range(1, 21)),
)

SWEET_16 = Game(
    slug="sweet-16",
    name="Sweet 16",
    order=2,
    max_points=300,
    secondary_label="Outs",
    max_secondary=60,
    entry="count",
    category="Checkouts",
    tagline="Twenty visits to finish 32 on a double.",
    visit_label="32",
    rules=(
        "You have 20 visits to the oche needing 32, which you have to finish in "
        "three darts with any combination, finishing on a double. Score five "
        "points every time you finish 32. 15 points available every three darts, "
        "300 overall."
    ),
    choices=(0, 1, 2, 3),
    choice_labels={0: "Miss", 1: "1 out", 2: "2 outs", 3: "3 outs"},
    points={0: 0, 1: 5, 2: 10, 3: 15},
    secondary={0: 0, 1: 1, 2: 2, 3: 3},
)

TOPS_AND_TENS = Game(
    slug="tops-and-tens",
    name="Tops and Tens",
    order=3,
    max_points=300,
    secondary_label="Outs",
    max_secondary=60,
    entry="count",
    category="Checkouts",
    tagline="Finish 40 using only D20, D10 or D5.",
    visit_label="40",
    rules=(
        "Twenty visits to finish 40 in three darts or fewer, only on double top, "
        "double ten or double five. Score five points every time you finish 40. "
        "15 points available every three darts, 300 overall."
    ),
    choices=(0, 1, 2, 3),
    choice_labels={0: "Miss", 1: "1 out", 2: "2 outs", 3: "3 outs"},
    points={0: 0, 1: 5, 2: 10, 3: 15},
    secondary={0: 0, 1: 1, 2: 2, 3: 3},
)

TWO_DART_COMBINATIONS = Game(
    slug="two-dart-combinations",
    name="Two-Dart Combinations",
    order=4,
    max_points=300,
    secondary_label="Outs",
    max_secondary=20,
    entry="finish",
    category="Checkouts",
    tagline="Three darts at each finish from 41 to 60.",
    rules=(
        "You have just three darts at each finish from 41 to 60, which you must "
        "finish on a double with any combination you wish. Receive 15 points for "
        "every finish you complete. 300 points over the 20 visits."
    ),
    choices=(0, 2, 3),
    choice_labels={0: "Miss", 2: "Out in 2", 3: "Out in 3"},
    points={0: 0, 2: 15, 3: 15},
    secondary={0: 0, 2: 1, 3: 1},
    darts_by_value={0: 3, 2: 2, 3: 3},
    visit_targets=tuple(str(n) for n in range(41, 61)),
)

AROUND_THE_COMPASS = Game(
    slug="around-the-compass",
    name="Around The Compass",
    order=5,
    max_points=500,
    secondary_label="Outs",
    max_secondary=60,
    entry="count",
    category="Checkouts",
    tagline="Twenty visits to finish 24, always on a double.",
    visit_label="24",
    rules=(
        "You have 20 visits to finish 24 using any combination but always "
        "finishing on a double. Receive five points every time you complete the "
        "finish, plus a 10 point bonus for three double twelves (double 12 first "
        "dart, then two more). 25 points available every three darts, 500 overall."
    ),
    choices=(0, 1, 2, 3),
    choice_labels={0: "Miss", 1: "1 out", 2: "2 outs", 3: "3 outs"},
    points={0: 0, 1: 5, 2: 10, 3: 25},
    secondary={0: 0, 1: 1, 2: 2, 3: 3},
)

TONS_UP = Game(
    slug="tons-up",
    name="Tons Up",
    order=6,
    max_points=400,
    secondary_label="Outs",
    max_secondary=20,
    entry="finish",
    category="Checkouts",
    tagline="Finish 100 on a double, as often as you can.",
    visit_label="100",
    rules=(
        "Twenty visits: your task is to finish 100 on a double using any "
        "combination, as many times as possible. Receive 10 points every time you "
        "complete the finish, and a 10 point bonus if you finish in just two darts "
        "(for example treble 20 and double top). 20 points available every three "
        "darts, 400 overall."
    ),
    choices=(0, 2, 3),
    choice_labels={0: "Miss", 2: "Out in 2", 3: "Out in 3"},
    points={0: 0, 2: 20, 3: 10},
    secondary={0: 0, 2: 1, 3: 1},
    darts_by_value={0: 3, 2: 2, 3: 3},
)

ROUTE_64 = Game(
    slug="route-64",
    name="Route 64",
    order=7,
    max_points=400,
    secondary_label="Outs",
    max_secondary=20,
    entry="finish",
    category="Checkouts",
    tagline="Twenty visits to finish 64 in three darts.",
    visit_label="64",
    rules=(
        "You have 20 visits to the oche needing 64, which you have to finish in "
        "three darts using any combination you wish. Receive 10 points for every "
        "finish you complete and a 10 point bonus for a first-two-dart finish. "
        "20 points available every three darts, 400 overall."
    ),
    choices=(0, 2, 3),
    choice_labels={0: "Miss", 2: "Out in 2", 3: "Out in 3"},
    points={0: 0, 2: 20, 3: 10},
    secondary={0: 0, 2: 1, 3: 1},
    darts_by_value={0: 3, 2: 2, 3: 3},
)

EIGHTY_THREW = Game(
    slug="eighty-threw",
    name="Eighty-Threw",
    order=8,
    max_points=400,
    secondary_label="Outs",
    max_secondary=20,
    entry="finish",
    category="Checkouts",
    tagline="Finish 82 in two or three darts.",
    visit_label="82",
    rules=(
        "You have 20 visits to the oche needing 82, one of the most popular "
        "combinations, which you have to finish in two or three darts using any "
        "method you wish. Receive 10 points for every finish you complete and a "
        "10 point bonus for two darters. 20 points available every three darts, "
        "400 overall."
    ),
    choices=(0, 2, 3),
    choice_labels={0: "Miss", 2: "Out in 2", 3: "Out in 3"},
    points={0: 0, 2: 20, 3: 10},
    secondary={0: 0, 2: 1, 3: 1},
    darts_by_value={0: 3, 2: 2, 3: 3},
)

SHANGHAI_NIGHTS = Game(
    slug="shanghai-nights",
    name="Shanghai Nights",
    order=9,
    max_points=400,
    secondary_label="Outs",
    max_secondary=20,
    entry="finish",
    category="Checkouts",
    tagline="Twenty visits to finish 120.",
    visit_label="120",
    rules=(
        "You have 20 visits and your task is to finish 120 as many times as "
        "possible. Receive 10 points every time you take out the combination, with "
        "a 10 point bonus for three double tops. 20 points available every three "
        "darts, 400 overall."
    ),
    choices=(0, 1, 2),
    choice_labels={0: "Miss", 1: "Shanghai", 2: "3x double tops"},
    points={0: 0, 1: 10, 2: 20},
    secondary={0: 0, 1: 1, 2: 1},
)

SWITCH_HITTER = Game(
    slug="switch-hitter",
    name="Switch Hitter",
    order=10,
    max_points=500,
    secondary_label="Trebles",
    max_secondary=60,
    entry="darts",
    category="Trebles",
    tagline="Sixty darts at treble 19.",
    visit_label="T19",
    rules=(
        "You have 60 darts at treble 19. Receive five points per treble 19, two "
        "points for a single 19, and a 10 point bonus for a 171 (three treble 19s). "
        "No points for a dart outside the treble or single 19 beds. 25 points "
        "available every three darts, 500 overall."
    ),
    dart_options=(
        {"value": 0, "label": "Miss", "short": "Miss"},
        {"value": 2, "label": "Single 19", "short": "S19"},
        {"value": 5, "label": "Treble 19", "short": "T19"},
    ),
    bonus_points=10,
    bonus_dart_value=5,
)

BULLY_BULLY = Game(
    slug="bully-bully",
    name="Bully Bully",
    order=11,
    max_points=500,
    secondary_label="Bullseyes",
    max_secondary=60,
    entry="darts",
    category="Bull",
    tagline="Sixty darts at the bullseye.",
    visit_label="Bull",
    rules=(
        "Throw 60 darts at the bullseye. Earn five points for every bull and two "
        "for every 25, with a 10 point bonus for three bulls. 25 points available "
        "every three darts, 500 overall."
    ),
    dart_options=(
        {"value": 0, "label": "Miss", "short": "Miss"},
        {"value": 2, "label": "25", "short": "25"},
        {"value": 5, "label": "Bullseye", "short": "Bull"},
    ),
    bonus_points=10,
    bonus_dart_value=5,
)

TREBLES_FOR_SHOW = Game(
    slug="trebles-for-show",
    name="Trebles For Show",
    order=12,
    max_points=600,
    secondary_label="Trebles",
    max_secondary=60,
    entry="darts",
    category="Trebles",
    tagline="Sixty darts at treble 20.",
    visit_label="T20",
    rules=(
        "You have 60 darts at treble 20. Receive five points per treble 20, two "
        "points for a single 20, and a 15 point bonus for a 180 (three treble 20s). "
        "No points for a dart outside the treble or single 20 beds. 30 points "
        "available every three darts, 600 overall."
    ),
    dart_options=(
        {"value": 0, "label": "Miss", "short": "Miss"},
        {"value": 2, "label": "Single 20", "short": "S20"},
        {"value": 5, "label": "Treble 20", "short": "T20"},
    ),
    bonus_points=15,
    bonus_dart_value=5,
)

GAMES: tuple[Game, ...] = (
    DOUBLE_TROUBLE,
    SWEET_16,
    TOPS_AND_TENS,
    TWO_DART_COMBINATIONS,
    AROUND_THE_COMPASS,
    TONS_UP,
    ROUTE_64,
    EIGHTY_THREW,
    SHANGHAI_NIGHTS,
    SWITCH_HITTER,
    BULLY_BULLY,
    TREBLES_FOR_SHOW,
)


def _bobs27_definition() -> Game:
    values = [2 * n for n in range(1, 21)] + [50]
    targets = tuple(f"D{n}" for n in range(1, 21)) + ("Bull",)
    points_by_visit = tuple(
        {0: -value, 1: value, 2: value * 2, 3: value * 3} for value in values
    )
    secondary_by_visit = tuple(
        {0: 0, 1: 1, 2: 2, 3: 3} for _ in range(20)
    ) + ({0: 0, 1: 0, 2: 0, 3: 0},)
    return Game(
        slug="bobs-27",
        name="Bob's 27",
        order=101,
        max_points=1437,
        secondary_label="Doubles",
        max_secondary=60,
        entry="count",
        kind="bonus",
        category="Doubles",
        tagline="Doubles practice from D1 to the bull.",
        rules=(
            "Start on 27 points. Throw three darts at each double from D1 to D20, "
            "then three at the bullseye. Every hit adds the value of the target "
            "(bullseye 50); if all three darts miss, subtract that value. Classic "
            "ends when your score reaches zero or below; Negative lets you play all "
            "21 rounds and finish in the red. A perfect game scores 1,437."
        ),
        choices=(0, 1, 2, 3),
        choice_labels={0: "Miss", 1: "1 hit", 2: "2 hits", 3: "3 hits"},
        points_by_visit=points_by_visit,
        secondary_by_visit=secondary_by_visit,
        visit_targets=targets,
        visit_noun="Round",
        visits=21,
        start_points=27,
        scoring="bobs27",
        finish_mode="bust",
        variants=(
            Variant("classic", "Classic", "Game over at zero or below."),
            Variant("negative", "Negative", "Play all 21 rounds, even below zero."),
        ),
        extra_metrics=(),
    )


BOBS_27 = _bobs27_definition()


def _cricket_count_up_definition() -> Game:
    # Darts are stored as multiplier codes: 0 miss, 1 single, 2 double, 3
    # treble. The bull has no treble, so only 1 (25) and 2 (50) are valid there.
    # Scoring is in marks: single 1, double 2, treble 3 (bull: B=1, D=2).
    points_by_visit = tuple(
        {0: 0, 1: 1, 2: 2, 3: 3} for _ in range(6)
    ) + ({0: 0, 1: 1, 2: 2},)
    return Game(
        slug="cricket-count-up",
        name="Cricket Count Up",
        order=102,
        max_points=60,
        secondary_label="Hits",
        max_secondary=21,
        entry="darts",
        kind="bonus",
        category="Scoring",
        score_unit="marks",
        tagline="Three darts at each cricket number, from 20 down to the bull.",
        rules=(
            "Seven rounds of three darts, one target per round: 20, 19, 18, 17, "
            "16, 15 and finally the bull. Only darts in the round's target score "
            "marks: a single is one mark, a double two marks and a treble three. "
            "The outer bull (B) is one mark and the inner bull (D) is two marks. "
            "Darts outside the active target score no marks and carry no penalty. "
            "A perfect game is 60 marks: nine in each of the first six rounds, "
            "six on the bull."
        ),
        dart_options=(
            {"value": 0, "label": "Miss", "short": "Miss"},
            {"value": 1, "label": "Single", "short": "S"},
            {"value": 2, "label": "Double", "short": "D"},
            {"value": 3, "label": "Treble", "short": "T"},
        ),
        points_by_visit=points_by_visit,
        visit_targets=("20", "19", "18", "17", "16", "15", "Bull"),
        visit_noun="Round",
        visits=7,
        scoring="cricket",
        pad="cricket",
    )


CRICKET_COUNT_UP = _cricket_count_up_definition()


def _bullseye_count_up_definition() -> Game:
    # Darts score face value: 0 miss, 25 outer bull, 50 bullseye. The attempt
    # keeps going while a round contains at least one scoring dart and ends on
    # the first round where all three miss. ``visits`` only sizes the initial
    # config payload; the client and scorer both grow beyond it.
    return Game(
        slug="bullseye-count-up",
        name="Bullseye Count Up",
        order=103,
        max_points=None,
        secondary_label="Bulls",
        max_secondary=0,
        entry="darts",
        kind="bonus",
        category="Bulls",
        tagline="Three darts at the bull, keep going while you hit.",
        rules=(
            "Throw three darts at the bullseye each round. The outer bull scores "
            "25 and the inner bull scores 50. As long as at least one dart in a "
            "round scores, the game continues with another round; a round where "
            "all three darts miss ends the attempt. Your score is the total of "
            "every dart, and the game has no upper limit."
        ),
        dart_options=(
            {"value": 0, "label": "Miss", "short": "Miss"},
            {"value": 25, "label": "25", "short": "25"},
            {"value": 50, "label": "Bull", "short": "50"},
        ),
        visit_label="Bull",
        visit_noun="Round",
        visits=200,
        scoring="bullseye",
        open_ended=True,
    )


BULLSEYE_COUNT_UP = _bullseye_count_up_definition()

BONUS_GAMES: tuple[Game, ...] = (BOBS_27, CRICKET_COUNT_UP, BULLSEYE_COUNT_UP)
ALL_GAMES: tuple[Game, ...] = GAMES + BONUS_GAMES
GAME_BY_SLUG: dict[str, Game] = {g.slug: g for g in ALL_GAMES}

# The weekly program is a 24-entry sequence of game slugs. Change this list to
# change the program; cycles snapshot it so past weeks never move.
PROGRAM_SEQUENCE: tuple[str, ...] = tuple(g.slug for g in GAMES) * 2

TOTAL_MAX_POINTS: int = sum(g.max_points or 0 for g in GAMES)  # 4900


def game_for_week(week: int) -> Game:
    """Weeks 1-12 are games 1-12; weeks 13-24 repeat the same twelve in order."""
    if not 1 <= week <= WEEKS:
        raise ValueError(f"week must be between 1 and {WEEKS}")
    return GAME_BY_SLUG[PROGRAM_SEQUENCE[week - 1]]


def game_for_week_in_sequence(week: int, sequence: Sequence[str] | None = None) -> Game:
    """Week lookup against a cycle's snapshotted sequence."""
    if not 1 <= week <= len(sequence or PROGRAM_SEQUENCE):
        raise ValueError(f"week must be between 1 and {len(sequence or PROGRAM_SEQUENCE)}")
    slugs = sequence or PROGRAM_SEQUENCE
    slug = slugs[week - 1]
    game = GAME_BY_SLUG.get(slug)
    if game is None:
        raise ValueError(f"unknown game in program sequence: {slug}")
    return game


def phase_for_week(week: int) -> int:
    """Weeks 1-12 are phase 1; weeks 13-24 are phase 2."""
    if not 1 <= week <= WEEKS:
        raise ValueError(f"week must be between 1 and {WEEKS}")
    return 1 if week <= PHASE_WEEKS else 2


def cycle_meta(week: int) -> tuple[int, int]:
    """Backwards-compatible alias returning (phase, game order)."""
    game = game_for_week(week)
    return phase_for_week(week), game.order


def week_pairs(sequence: Sequence[str] | None = None) -> list[tuple[int, Game]]:
    slugs = sequence or PROGRAM_SEQUENCE
    return [
        (w, GAME_BY_SLUG[slug]) for w, slug in enumerate(slugs, start=1)
    ]


PROGRAM_MAX_POINTS: int = sum(game.max_points or 0 for _, game in week_pairs())  # 9800


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _as_int(value: object, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a number")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            raise ValueError(f"{field_name} is required")
        if value.lstrip("+-").isdigit():
            return int(value)
    raise ValueError(f"{field_name} must be a whole number")


def normalize_visit(game: Game, raw: object, index: int = 0) -> int | list[int]:
    """Validate and coerce one visit's raw input.

    Dart games return a list of per-dart values; every other game returns an
    integer choice. ``index`` selects the visit so games whose targets change
    (Cricket Count Up) can validate against that round's allowed values.
    """
    if game.is_darts:
        if not isinstance(raw, (list, tuple)) or len(raw) != game.darts_per_visit:
            raise ValueError(
                f"each visit needs exactly {game.darts_per_visit} darts"
            )
        if game.scoring == "cricket" and game.points_by_visit:
            allowed = set(game.points_by_visit[index % len(game.points_by_visit)])
        else:
            allowed = {int(o["value"]) for o in game.dart_options}
        darts = [_as_int(v, "dart") for v in raw]
        for dart in darts:
            if dart not in allowed:
                raise ValueError(f"{dart} is not a valid dart value")
        return darts

    value = _as_int(raw, "visit")
    if value not in game.choices:
        raise ValueError(f"{value} is not a valid result for {game.name}")
    return value


def _normalize_variant(game: Game, variant: str | None) -> str:
    if not game.variants:
        if variant and variant.strip():
            raise ValueError(f"{game.name} does not have variants")
        return ""
    key = (variant or game.default_variant or "").strip()
    valid = {v.key for v in game.variants}
    if key not in valid:
        raise ValueError(f"{key or 'that'} is not a valid variant for {game.name}")
    return key


def score_attempt(
    game: Game,
    visits: Sequence[object],
    variant: str | None = None,
    *,
    require_complete: bool = True,
) -> AttemptScore:
    """Score whole attempt from raw visit inputs."""
    if not game.open_ended and len(visits) > game.visits:
        raise ValueError(f"an attempt has at most {game.visits} visits")
    normalized: list[int | list[int]] = [
        normalize_visit(game, v, index) for index, v in enumerate(visits)
    ]
    variant_key = _normalize_variant(game, variant)

    if game.scoring == "bobs27":
        return _score_bobs27(game, normalized, variant_key, require_complete)
    if game.scoring == "cricket":
        return _score_cricket(game, normalized, require_complete)
    if game.scoring == "bullseye":
        return _score_bullseye(game, normalized, require_complete)

    points = 0
    secondary = 0
    if not game.is_darts:
        for index, value in enumerate(normalized):
            points += game.points_for_visit(index, int(value))  # type: ignore[arg-type]
            secondary += game.secondary_for_visit(index, int(value))  # type: ignore[arg-type]

    complete = len(normalized) == game.visits
    if require_complete and not complete:
        raise ValueError(f"an attempt needs {game.visits} visits")

    # Dart games add a bonus for a visit made entirely of the bonus value.
    if game.is_darts:
        points = 0
        secondary = 0
        for raw in normalized:
            darts = raw  # type: ignore[assignment]
            points += sum(darts)
            if game.bonus_points and all(d == game.bonus_dart_value for d in darts):
                points += game.bonus_points
            secondary += sum(1 for d in darts if d == game.bonus_dart_value)

    return AttemptScore(
        points=points,
        secondary=secondary,
        metrics={},
        complete=complete,
        ended_reason="complete" if complete else "partial",
    )


def _score_cricket(
    game: Game,
    visits: Sequence[object],
    require_complete: bool,
) -> AttemptScore:
    points = 0
    secondary = 0
    for index, raw in enumerate(visits):
        darts = raw  # type: ignore[assignment]
        for dart in darts:
            points += game.points_for_visit(index, int(dart))
            if int(dart) > 0:
                secondary += 1

    complete = len(visits) == game.visits
    if require_complete and not complete:
        raise ValueError(f"an attempt needs {game.visits} rounds")

    return AttemptScore(
        points=points,
        secondary=secondary,
        metrics={},
        complete=complete,
        ended_reason="complete" if complete else "partial",
    )


def _score_bobs27(
    game: Game,
    visits: Sequence[object],
    variant: str,
    require_complete: bool,
) -> AttemptScore:
    total = game.start_points
    secondary = 0
    busted = False
    ended = "partial"
    for index, raw in enumerate(visits):
        value = int(raw)  # type: ignore[arg-type]
        total += game.points_for_visit(index, value)
        secondary += game.secondary_for_visit(index, value)
        if game.finish_mode == "bust" and variant != "negative" and total <= 0:
            busted = True
            ended = "bust"
            if index < len(visits) - 1:
                raise ValueError("this game ended before the extra visits")
            break

    if len(visits) == game.visits:
        # A classic round-21 bust still finished every round, but the attempt
        # ended by busting, so preserve that reason instead of "complete".
        ended = "bust" if busted else "complete"
        complete = True
    else:
        complete = busted

    if require_complete and not complete:
        if game.finish_mode == "bust" and variant != "negative":
            raise ValueError("a classic attempt must bust or play all 21 rounds")
        raise ValueError(f"an attempt needs {game.visits} rounds")

    return AttemptScore(
        points=total,
        secondary=secondary,
        metrics={},
        complete=complete,
        ended_reason=ended,
    )


def _score_bullseye(
    game: Game,
    visits: Sequence[object],
    require_complete: bool,
) -> AttemptScore:
    """Open-ended bull practice: play on until a round misses every dart."""
    points = 0
    secondary = 0
    bust_index: int | None = None
    for index, raw in enumerate(visits):
        darts = raw  # type: ignore[assignment]
        points += sum(darts)
        secondary += sum(1 for dart in darts if dart == 50)
        if not any(dart > 0 for dart in darts):
            bust_index = index
            break

    if bust_index is not None and bust_index != len(visits) - 1:
        raise ValueError("this game ended before the extra rounds")
    complete = bust_index is not None and bust_index == len(visits) - 1
    if require_complete and not complete:
        raise ValueError("the attempt ends when a round misses every dart")

    return AttemptScore(
        points=points,
        secondary=secondary,
        metrics={},
        complete=complete,
        ended_reason="bust" if complete else "partial",
    )


def validate_attempt(
    game: Game, visits: Sequence[object], variant: str | None = None
) -> tuple[list[int | list[int]], AttemptScore]:
    """Normalize and score a complete attempt, raising ValueError if invalid."""
    score = score_attempt(game, visits, variant, require_complete=True)
    normalized = [
        normalize_visit(game, v, index) for index, v in enumerate(visits)
    ]
    return normalized, score


def score_visit(game: Game, raw: object, index: int = 0) -> tuple[int, int]:
    """Return (points, secondary) for one visit using the game's own rules."""
    value = normalize_visit(game, raw, index)
    if game.scoring == "cricket":
        darts = value  # type: ignore[assignment]
        return (
            sum(game.points_for_visit(index, dart) for dart in darts),
            sum(1 for dart in darts if dart > 0),
        )
    if game.scoring == "bullseye":
        darts = value  # type: ignore[assignment]
        return sum(darts), sum(1 for dart in darts if dart == 50)
    if game.is_darts:
        darts = value  # type: ignore[assignment]
        points = sum(darts)
        if game.bonus_points and all(d == game.bonus_dart_value for d in darts):
            points += game.bonus_points
        secondary = sum(1 for d in darts if d == game.bonus_dart_value)
        return points, secondary
    return game.points_for_visit(index, int(value)), game.secondary_for_visit(index, int(value))  # type: ignore[arg-type]


def score_visits(
    game: Game, visits: Sequence[object], *, require_complete: bool = True
) -> tuple[int, int]:
    """Score a whole attempt. Returns (total points, total secondary)."""
    result = score_attempt(game, visits, require_complete=require_complete)
    return result.points, result.secondary


def max_score_for(game: Game) -> tuple[int | None, int | None]:
    """Theoretical maximum points/secondary, or ``(None, None)`` if unbounded."""
    if game.open_ended:
        return None, None
    if game.scoring == "cricket":
        best_per_visit = sum(
            max(mapping.values()) for mapping in game.points_by_visit
        )
        return best_per_visit * game.darts_per_visit, game.max_secondary
    if game.scoring == "bobs27":
        best = 3
        visits = [best] * game.visits
        result = score_attempt(game, visits, variant="negative", require_complete=True)
        return result.points, game.max_secondary
    if game.is_darts:
        best = max(int(o["value"]) for o in game.dart_options)
        per_visit = best * 3 + game.bonus_points
        return per_visit * game.visits, 3 * game.visits
    best_choice = max(game.points, key=lambda k: game.points[k])
    max_secondary = max(game.secondary.values())
    return (
        game.points[best_choice] * game.visits,
        max_secondary * game.visits,
    )


def iter_week_games() -> Iterable[tuple[int, Game]]:
    for week in range(1, WEEKS + 1):
        yield week, game_for_week(week)


def result_fields(game: Game, session) -> list[tuple[str, str]]:
    """Human-readable result cells for tables (label, value)."""
    count = session.secondary or 0
    label = game.secondary_label
    if count == 1 and label.lower().endswith("s"):
        label = label[:-1]
    return [(label, f"{count} {label.lower()}")]
