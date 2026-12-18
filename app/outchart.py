"""The checkout chart: data loading, bands, tokens and route selection.

Pure Python with no Flask or database imports. The JSON ships with the app
and is validated once at import, so malformed routes fail fast rather than
rendering a wrong checkout.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).with_name("outchart.json")

MULTIPLIERS = {"S": 1, "D": 2, "T": 3}
TOKEN_VALUES = {"BULL": 50, "25": 25}

# Reserved key in the per-user outchart_routes JSON. Score keys stay canonical
# route indices, so existing preferences remain valid when ordering changes.
QUICK_SELECT_KEY = "_quick_select"
QUICK_SELECT_DOUBLES = ("D16", "D20", "D18")


@dataclass(frozen=True)
class OutEntry:
    """One out score and its preferred/alternate routes."""

    score: int
    band: str
    bogey: bool
    default: tuple[str, ...] | None
    alternatives: tuple[tuple[str, ...], ...]

    @property
    def routes(self) -> tuple[tuple[str, ...], ...]:
        """Default first, then every stored alternative."""
        if self.default is None:
            return ()
        return (self.default, *self.alternatives)


@dataclass(frozen=True)
class Band:
    """A display band, highest scores first."""

    label: str
    entries: tuple[OutEntry, ...]


@dataclass(frozen=True)
class Outchart:
    entries: dict[int, OutEntry]
    bands: tuple[Band, ...]

    @property
    def bogeys(self) -> tuple[int, ...]:
        return tuple(sorted(score for score, entry in self.entries.items() if entry.bogey))


def token_kind(token: str) -> str:
    """CSS class for a dart token."""
    if token == "BULL":
        return "bull"
    if token == "25":
        return "s25"
    return {"S": "s", "D": "d", "T": "t"}[token[0]]


def token_label(token: str) -> str:
    """Visible pill label: singles show just the number (S20 -> 20)."""
    return token[1:] if token.startswith("S") else token


def token_value(token: str) -> int:
    if token in TOKEN_VALUES:
        return TOKEN_VALUES[token]
    multiplier = MULTIPLIERS.get(token[:1])
    if multiplier is None or not token[1:].isdigit():
        raise ValueError(f"unknown dart token: {token!r}")
    segment = int(token[1:])
    if not 1 <= segment <= 20:
        raise ValueError(f"dart token out of range: {token!r}")
    return multiplier * segment


def route_total(route: tuple[str, ...]) -> int:
    return sum(token_value(token) for token in route)


def band_label(start: int, end: int) -> str:
    if (start, end) == (160, 170):
        return "170–160"
    if start >= 60:
        return f"{start}s"
    return f"{start}–{end}"


def _entry(score: int, raw: dict) -> OutEntry:
    alternatives_raw = raw.get("alternatives") or []
    default = tuple(raw["default"]) if raw.get("default") else None
    alternatives = tuple(tuple(item["route"]) for item in alternatives_raw)
    return OutEntry(
        score=score,
        band=str(raw.get("band") or ""),
        bogey=bool(raw.get("bogey")),
        default=default,
        alternatives=alternatives,
    )


def _validate(entries: dict[int, OutEntry], bogeys: list[int]) -> None:
    if sorted(entries) != list(range(2, 171)):
        raise ValueError("outchart must cover 2-170 exactly")
    if tuple(sorted(bogeys)) != tuple(
        sorted(score for score, entry in entries.items() if entry.bogey)
    ):
        raise ValueError("bogey list disagrees with score entries")
    for score, entry in entries.items():
        if entry.bogey:
            if entry.default is not None or entry.alternatives:
                raise ValueError(f"bogey {score} has a route")
            continue
        if entry.default is None:
            raise ValueError(f"playable score {score} has no default route")
        for route in entry.routes:
            if not route:
                raise ValueError(f"score {score} has an empty route")
            if route_total(route) != score:
                raise ValueError(f"score {score} route does not sum to {score}")


@lru_cache(maxsize=1)
def chart() -> Outchart:
    """Load and validate the chart once per process."""
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    entries = {
        int(score): _entry(int(score), value)
        for score, value in raw["scores"].items()
    }
    _validate(entries, [int(score) for score in raw["meta"]["bogeys"]])

    entries_by_band: dict[str, list[OutEntry]] = {}
    for entry in entries.values():
        entries_by_band.setdefault(entry.band, []).append(entry)

    bands = []
    for start, end in reversed(raw["meta"]["bands"]):
        key = f"{start}-{end}"
        scores = sorted(entries_by_band.get(key, []), key=lambda item: item.score, reverse=True)
        bands.append(Band(label=band_label(start, end), entries=tuple(scores)))

    return Outchart(entries=entries, bands=tuple(bands))


def resolve_route(entry: OutEntry, index: object) -> tuple[str, ...] | None:
    """The selected route, falling back to the chart default."""
    routes = entry.routes
    if not routes:
        return None
    if isinstance(index, bool) or not isinstance(index, int):
        return routes[0]
    if not 0 <= index < len(routes):
        return routes[0]
    return routes[index]


def cycling_order(entry: OutEntry) -> tuple[int, ...]:
    """Canonical indices in tap-to-cycle priority order.

    Stored preferences remain canonical indices into ``entry.routes``; this
    ordering only changes which route is presented next. Priority is the
    default, then routes finishing D16, D20, D18, then all remaining routes.
    """
    routes = entry.routes
    if not routes:
        return ()
    groups: list[list[int]] = [[], [], [], [], []]
    for index, route in enumerate(routes):
        if index == 0:
            groups[0].append(index)
        elif route[-1] == QUICK_SELECT_DOUBLES[0]:
            groups[1].append(index)
        elif route[-1] == QUICK_SELECT_DOUBLES[1]:
            groups[2].append(index)
        elif route[-1] == QUICK_SELECT_DOUBLES[2]:
            groups[3].append(index)
        else:
            groups[4].append(index)
    return tuple(index for group in groups for index in group)


def next_index(entry: OutEntry, index: object) -> int:
    """Advance through the preferred-double cycling priority order."""
    order = cycling_order(entry)
    if len(order) <= 1:
        return 0
    current = resolve_route(entry, index)
    current_index = next(
        (i for i, route in enumerate(entry.routes) if route == current), 0
    )
    position = order.index(current_index)
    return order[(position + 1) % len(order)]


def quick_select_double(preferences: object) -> str | None:
    """The user's selected Quick Select double, if any."""
    if not isinstance(preferences, dict):
        return None
    stored = preferences.get(QUICK_SELECT_KEY)
    if stored in QUICK_SELECT_DOUBLES:
        return stored
    # Legacy boolean flag from the first Quick Select implementation.
    return QUICK_SELECT_DOUBLES[0] if stored is True else None


def is_quick_select_active(preferences: object) -> bool:
    return quick_select_double(preferences) is not None


def clear_quick_select(preferences: dict) -> dict:
    preferences.pop(QUICK_SELECT_KEY, None)
    return preferences


def quick_select_index(entry: OutEntry, double: str) -> int | None:
    """First canonical index finishing on the selected double."""
    if double not in QUICK_SELECT_DOUBLES:
        return None
    for index, route in enumerate(entry.routes):
        if route[-1] == double:
            return index
    return None


def apply_quick_select(preferences: dict, data: Outchart, double: str) -> dict:
    """Return preferences selecting ``double`` wherever a route ends on it.

    Scores with no route ending on the selected double keep their existing
    preference. When the selected route is the chart default, no per-score
    preference needs to be stored.
    """
    updated = {
        key: value for key, value in (preferences or {}).items() if key != QUICK_SELECT_KEY
    }
    if double not in QUICK_SELECT_DOUBLES:
        return updated
    for entry in data.entries.values():
        if entry.bogey:
            continue
        index = quick_select_index(entry, double)
        if index is None:
            continue
        if index == 0:
            updated.pop(str(entry.score), None)
        else:
            updated[str(entry.score)] = index
    updated[QUICK_SELECT_KEY] = double
    return updated
