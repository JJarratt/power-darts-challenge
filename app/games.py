"""Game definitions and the scoring engine.

Everything here is pure Python: no Flask, no database. The web layer and the
tests share these functions, and the browser mirrors the arithmetic for live
feedback only -- the server always recomputes the official score.

The registry is intentionally generic. A future game can declare a different
number of visits, a different number of darts per visit, a starting score,
variants, or a custom scoring strategy without changing the database schema
or the play/history/progress templates.

Data shapes accepted by ``validate_attempt``:

* ``entry="count"`` games store one integer choice per visit (from ``choices``),
  mapped to points/secondary either globally (``points``/``secondary``) or per
  visit index (``points_by_visit``/``secondary_by_visit``).
* ``entry="darts"`` games store one list of per-dart values per visit (from
  ``dart_options``); the list length is always ``darts_per_visit`` (three).
* Attempts are immutable once saved. The server always rescores from raw input
  before persistence; the browser's arithmetic is only live feedback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

# Program shape shared by calendar logic, templates and stats. A cycle is two
# 12-week phases; regular games use 20 visits of three darts (60 darts).
WEEKS = 24
VISITS_PER_SESSION = 20
PHASE_WEEKS = 12


@dataclass(frozen=True)
class Variant:
    """A playable mode of a game (for example Classic / Negative).

    ``key`` is the value persisted in ``PlaySession.variant`` and the first
    variant listed on a game is its default; ``label``/``description`` are
    presentation-only and serialized into the score-pad config.
    """

    key: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class AttemptScore:
    """The official result of one attempt.

    ``points`` is the primary score (game maximum/ranking). ``secondary`` is
    the game-specific auxiliary tally (for example doubles hit, outs made or
    bulls) used for breakdowns and tie-breaking PBs. ``complete`` means the
    attempt satisfies the game's finishing rule; ``ended_reason`` is a short
    machine-readable tag (``complete``, ``bust`` or ``partial``) persisted for
    history/debugging. A classic Bob's 27 bust is complete *and* ended by
    ``bust``, so the two fields are not redundant.
    """

    points: int
    secondary: int
    complete: bool
    ended_reason: str


@dataclass(frozen=True)
class Game:
    """Immutable definition of one score-pad game.

    All behaviour for a game variant/version is described declaratively where
    possible so routes, stats and templates remain generic. ``config()`` is the
    contract with ``app/static/js/play.js``; keep its camelCase keys in sync
    with the client.
    """

    # -- identity ---------------------------------------------------------
    slug: str
    name: str
    order: int
    max_points: int | None
    secondary_label: str
    max_secondary: int
    entry: str  # "count" | "darts"
    tagline: str
    rules: str
    kind: str = "challenge"  # "challenge" | "bonus"
    category: str = ""

    # -- input ------------------------------------------------------------
    # Count-entry games: legal integer choices, display labels, and maps from
    # choice -> primary points / secondary tally. Per-visit variants override
    # the global maps when ``points_by_visit``/``secondary_by_visit`` are set.
    choices: tuple[int, ...] = ()
    choice_labels: Mapping[int, str] = field(default_factory=dict)
    points: Mapping[int, int] = field(default_factory=dict)
    secondary: Mapping[int, int] = field(default_factory=dict)
    # Dart-entry games: each option is {"value": score, "label": long,
    # "short": pad label}; the pad sends one selected value per dart.
    dart_options: tuple[Mapping[str, object], ...] = ()
    # Bonus awarded when every dart in a visit equals ``bonus_dart_value``
    # (for example three T19s = 171, three T20s = 180, three bulls).
    bonus_points: int = 0
    bonus_dart_value: int = 0
    # Optional per-visit target labels (cycling if shorter than ``visits``);
    # used for display and by Double Trouble's per-double hit-rate stats.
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
    # Dispatch key used by score_attempt(): standard (default count/dart
    # rules), bobs27, cricket, or bullseye. ``start_points`` is only used by
    # Bob's 27; per-visit maps are indexed modulo their length. ``score_unit``
    # is the visible suffix ("points" or "marks") in the pad/stats UI.
    scoring: str = "standard"  # "standard" | "bobs27" | "cricket" | "bullseye"
    start_points: int = 0
    points_by_visit: tuple[Mapping[int, int], ...] = ()
    secondary_by_visit: tuple[Mapping[int, int], ...] = ()
    variants: tuple[Variant, ...] = ()
    score_unit: str = "points"

    # -- helpers ---------------------------------------------------------
    @property
    def is_darts(self) -> bool:
        """True for dart-by-dart entries (each visit is a 3-item list)."""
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
        """Bonus games are open practice and are not part of program scoring."""
        return self.kind == "bonus"

    @property
    def has_variants(self) -> bool:
        return bool(self.variants)

    @property
    def default_variant(self) -> str:
        """Key of the first declared variant, or "" for variant-less games."""
        return self.variants[0].key if self.variants else ""

    def target_for_visit(self, index: int) -> str:
        """Human label for a 0-based visit index.

        Targets cycle if fewer labels than visits are supplied; single-target
        games use ``visit_label`` and fall back to the tagline as a last resort.
        """
        if self.visit_targets:
            return self.visit_targets[index % len(self.visit_targets)]
        if self.visit_label:
            return self.visit_label
        return self.tagline

    def points_for_visit(self, index: int, value: int) -> int:
        """Primary points for one choice, honouring per-visit scoring maps."""
        if self.points_by_visit:
            return self.points_by_visit[index % len(self.points_by_visit)].get(value, 0)
        return self.points.get(value, 0)

    def secondary_for_visit(self, index: int, value: int) -> int:
        """Secondary tally for one choice, honouring per-visit maps."""
        if self.secondary_by_visit:
            return self.secondary_by_visit[index % len(self.secondary_by_visit)].get(
                value, 0
            )
        return self.secondary.get(value, 0)

    def config(self) -> dict:
        """JSON-friendly payload consumed by the score pad.

        Keys are intentionally camelCase to match the browser JS. Maps with
        integer keys become JSON object keys (strings); per-visit arrays are
        only synthesized when the definition actually varies by visit because
        the pad otherwise falls back to the global ``points``/``secondary``
        maps. Open-ended games need only one target entry since the pad grows
        rounds dynamically from it.
        """
        # The pad falls back to ``points``/``secondary`` when a game has no
        # per-visit maps, so only synthesise the larger per-visit arrays when
        # the definition actually varies by visit. Open-ended games only need
        # one target entry; the pad falls back to it as rounds grow.
        points_by_visit = (
            [
                {str(k): v for k, v in mapping.items()}
                for mapping in self.points_by_visit
            ]
            if self.points_by_visit and not self.open_ended
            else []
        )
        secondary_by_visit = (
            [
                {str(k): v for k, v in mapping.items()}
                for mapping in self.secondary_by_visit
            ]
            if self.secondary_by_visit and not self.open_ended
            else []
        )
        target_count = 1 if self.open_ended else self.visits
        return {
            "name": self.name,
            "entry": self.entry,
            "maxPoints": self.max_points,
            "secondaryLabel": self.secondary_label,
            "scoreUnit": self.score_unit,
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
            "pad": self.pad,
            "openEnded": self.open_ended,
            "visitNoun": self.visit_noun,
            "targets": [self.target_for_visit(i) for i in range(target_count)],
            "startPoints": self.start_points,
            "scoring": self.scoring,
            "variants": [
                {"key": v.key, "label": v.label, "description": v.description}
                for v in self.variants
            ],
        }


# ---------------------------------------------------------------------------
# The twelve weekly challenge games
# ---------------------------------------------------------------------------
# Games 1-9 use count entry: one choice per visit selected on the pad mapped
# through ``choices``/``points``/``secondary``. Games 10-12 use dart entry with
# one three-dart list per visit and score via ``dart_options`` plus the
# all-bonus-darts bonus. ``max_points`` is the perfect score shown in progress
# rings and used to scale challenge charts; ``max_secondary`` is display only.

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
    # Visits correspond one-to-one with visit_targets; choice 0-3 is the number
    # of doubles hit, worth 5 points and 1 secondary hit each.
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
    # Single-target checkout game: each choice is how many of the visit's
    # three darts finished 32 (0-3), five points per out.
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
    # Same 0-3 outcomes as Sweet 16, but restricted in the rules to three
    # specific double beds; the pad only needs the count of successful outs.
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
    entry="count",
    category="Checkouts",
    tagline="Three darts at each finish from 41 to 60.",
    # A two-dart finish ends the visit after two darts, so darts_by_value makes
    # the darts-thrown aggregate reflect what was actually thrown. Both a
    # two- and three-dart out score 15 points and count as one out.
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
    # Choice 3 scores 25 (three finishes = 15 plus the 10-point all-double-12s
    # bonus), so it cannot be derived as choice * 5 like the simpler games.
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
    entry="count",
    category="Checkouts",
    tagline="Finish 100 on a double, as often as you can.",
    # Two-dart finishes (choice 2) earn 20 points including the bonus; three-
    # dart finishes earn 10. Only two-dart finishes use two darts thrown.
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
    entry="count",
    category="Checkouts",
    tagline="Twenty visits to finish 64 in three darts.",
    # Same scoring shape as Tons Up: out in 2 = 20 points, out in 3 = 10.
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
    entry="count",
    category="Checkouts",
    tagline="Finish 82 in two or three darts.",
    # Same scoring shape as Tons Up: out in 2 = 20 points, out in 3 = 10.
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
    entry="count",
    category="Checkouts",
    tagline="Twenty visits to finish 120.",
    # Choice 1 is a standard Shanghai finish (10 pts), choice 2 is three double
    # tops including the 10-point bonus (20 pts); both count as one out.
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
    # Dart options score 0 miss / 2 single 19 / 5 treble 19 per dart; three
    # trebles in one visit add bonus_points=10 (a 171) on top of 3*5.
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
    # 2 points outer bull (25), 5 points inner bull; three bulls earn the
    # 10-point bonus and secondary counts only inner-bull darts.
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
    # 2 points single 20, 5 points treble 20; three trebles add the 15-point
    # 180 bonus for a 30-point visit.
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

# Registry order is the weekly program order and the order shown on cards.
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
    # Bob's 27: 21 visits, one per double D1-D20 plus the bull. ``value`` is
    # the target's point value; choice 0 means all three darts missed (subtract
    # value), choice n>0 adds value * n. Secondary only counts hits in the 20
    # double rounds (the bull round gets a zero map) so checkout percentages
    # exclude bull hits.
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
        variants=(
            Variant("classic", "Classic", "Game over at zero or below."),
            Variant("negative", "Negative", "Play all 21 rounds, even below zero."),
        ),
    )


BOBS_27 = _bobs27_definition()


def _cricket_count_up_definition() -> Game:
    # Darts are stored as multiplier codes: 0 miss, 1 single, 2 double, 3
    # treble. The bull has no treble, so only 1 (25) and 2 (50) are valid there.
    # Scoring is in marks: single 1, double 2, treble 3 (bull: B=1, D=2).
    # Each round targets one number; points_by_visit provides the allowed code
    # set per round (the last entry omits treble for the bull).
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
    # config payload; the client and scorer both grow beyond it. There is no
    # max score: difficulty is around how many scoring rounds are strung
    # together, and the max_points=None tells charts/stats not to cap. The 200
    # value is a generous initial pad window, not a gameplay limit.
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

# Bonus games are standalone practice modes; they never count towards the
# weekly program or 24-week cycle score. ALL_GAMES powers all-time stats/UI.
BONUS_GAMES: tuple[Game, ...] = (BOBS_27, CRICKET_COUNT_UP, BULLSEYE_COUNT_UP)
ALL_GAMES: tuple[Game, ...] = GAMES + BONUS_GAMES
GAME_BY_SLUG: dict[str, Game] = {g.slug: g for g in ALL_GAMES}

# The weekly program is a 24-entry sequence of game slugs. Change this list to
# change the program; cycles snapshot it so past weeks never move.
PROGRAM_SEQUENCE: tuple[str, ...] = tuple(g.slug for g in GAMES) * 2

# Sum of all 12 challenge-game perfect scores; used as the all-time progress
# denominator. Games with max_points=None (open-ended bonuses) are excluded
# because they are not in GAMES anyway.
TOTAL_MAX_POINTS: int = sum(g.max_points or 0 for g in GAMES)  # 4900


def phase_for_week(week: int) -> int:
    """Weeks 1-12 are phase 1; weeks 13-24 are phase 2."""
    if not 1 <= week <= WEEKS:
        raise ValueError(f"week must be between 1 and {WEEKS}")
    return 1 if week <= PHASE_WEEKS else 2


# A cycle replays PROGRAM_SEQUENCE twice, so its perfect score is double the
# all-time game total (9,800).
PROGRAM_MAX_POINTS: int = sum(
    GAME_BY_SLUG[slug].max_points or 0 for slug in PROGRAM_SEQUENCE
)  # 9800


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _as_int(value: object, field_name: str) -> int:
    """Strict integer coercion for attempt input.

    JSON clients normally send ints, but form tests/legacy payloads may send
    numeric strings. Reject booleans (``bool`` subclasses ``int``), floats
    and blanks so ``True`` cannot silently become 1 and ``2.5`` cannot truncate.
    """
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
        # Every dart visit is a fixed-length list; missing/extra darts would
        # change the scoring/denominator semantics, so reject early.
        if not isinstance(raw, (list, tuple)) or len(raw) != game.darts_per_visit:
            raise ValueError(
                f"each visit needs exactly {game.darts_per_visit} darts"
            )
        if game.scoring == "cricket" and game.points_by_visit:
            # Cricket's allowed dart codes change per round (bull has no treble),
            # and the per-round maps are also the scoring maps.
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
    """Validate a variant key, defaulting blank input to the first variant."""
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
    """Score whole attempt from raw visit inputs.

    Validation and scoring happen in one server-side pass so stored attempts
    can never contain inputs the scorer would reject. Fixed-length games reject
    extra visits up front; open-ended games (Bullseye Count Up) end naturally
    on a busting round and are checked by their specialist scorer. Returns an
    ``AttemptScore`` and raises ``ValueError`` for invalid/incomplete attempts
    when ``require_complete`` is true (the API turns that into HTTP 400).
    """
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
        # Count-entry standard games: sum the pre-declared choice maps per visit.
        for index, value in enumerate(normalized):
            points += game.points_for_visit(index, int(value))  # type: ignore[arg-type]
            secondary += game.secondary_for_visit(index, int(value))  # type: ignore[arg-type]

    # Fixed-length count games need every visit; dart games are checked below
    # using the same ``visits`` count (60 darts = 20 visits for game 10-12,
    # except open-ended games which use their own scorer).
    complete = len(normalized) == game.visits
    if require_complete and not complete:
        raise ValueError(f"an attempt needs {game.visits} visits")

    # Dart games add the option point values plus a visit bonus when every
    # dart equals the bonus value; secondary counts bonus-value hits.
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
        complete=complete,
        ended_reason="complete" if complete else "partial",
    )


def _score_cricket(
    game: Game,
    visits: Sequence[object],
    require_complete: bool,
) -> AttemptScore:
    """Score Cricket Count Up marks; only darts in the active round count."""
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
        complete=complete,
        ended_reason="complete" if complete else "partial",
    )


def _score_bobs27(
    game: Game,
    visits: Sequence[object],
    variant: str,
    require_complete: bool,
) -> AttemptScore:
    """Score Bob's 27 with distinct Classic (bust at <=0) and Negative rules.

    Each visit's signed points already encode hits/misses for that target.
    Classic stops immediately when the running total reaches zero or below,
    even mid-attempt, and extra submitted visits after the bust are rejected
    (the pad truncates the attempt). Negative always plays all 21 rounds and
    can finish below zero. Both variants require either a bust or all 21 rounds
    when ``require_complete`` is true; a Classic bust on round 21 is complete
    with ``ended_reason="bust"`` rather than "complete".
    """
    total = game.start_points
    secondary = 0
    busted = False
    ended = "partial"
    for index, raw in enumerate(visits):
        value = int(raw)  # type: ignore[arg-type]
        total += game.points_for_visit(index, value)
        secondary += game.secondary_for_visit(index, value)
        # Classic busts at zero or below; Negative ignores the floor and plays
        # whatever rounds are present (normally all 21).
        if variant != "negative" and total <= 0:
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
        # Shorter attempts are valid only when they ended in a Classic bust;
        # Negative cannot finish early because every round is played.
        complete = busted

    if require_complete and not complete:
        if variant != "negative":
            raise ValueError("a classic attempt must bust or play all 21 rounds")
        raise ValueError(f"an attempt needs {game.visits} rounds")

    return AttemptScore(
        points=total,
        secondary=secondary,
        complete=complete,
        ended_reason=ended,
    )


def _score_bullseye(
    game: Game,
    visits: Sequence[object],
    require_complete: bool,
) -> AttemptScore:
    """Open-ended bull practice: play on until a round misses every dart.

    Every dart scores its face value (25/50). The first all-miss round ends the
    attempt and must be the final submitted visit; extra visits after it are
    rejected. ``secondary`` counts inner bulls (50s), not outer bulls, matching
    the game's "Bulls" stat label.
    """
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
        complete=complete,
        ended_reason="bust" if complete else "partial",
    )


def validate_attempt(
    game: Game, visits: Sequence[object], variant: str | None = None
) -> tuple[list[int | list[int]], AttemptScore]:
    """Normalize and score a complete attempt, raising ValueError if invalid.

    Returns ``(normalized_visits, score)``: the cleaned JSON-ready visit list
    stored on the session (numeric strings become ints) and the official
    score. Normalisation runs again after scoring because ``score_attempt``
    validates but does not retain its intermediate list; attempts are small so
    the simplicity is preferable to duplicating normalisation state.
    """
    score = score_attempt(game, visits, variant, require_complete=True)
    normalized = [
        normalize_visit(game, v, index) for index, v in enumerate(visits)
    ]
    return normalized, score
