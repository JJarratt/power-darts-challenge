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


@dataclass(frozen=True)
class OutEntry:
    """One out score and its preferred/alternate routes."""

    score: int
    band: str
    bogey: bool
    default: tuple[str, ...] | None
    alternatives: tuple[tuple[str, ...], ...]
    labels: tuple[str, ...]
    safety: dict | None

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
    labels = tuple(str(item.get("label") or "") for item in alternatives_raw)
    return OutEntry(
        score=score,
        band=str(raw.get("band") or ""),
        bogey=bool(raw.get("bogey")),
        default=default,
        alternatives=alternatives,
        labels=labels,
        safety=raw.get("safety"),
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


def next_index(entry: OutEntry, index: object) -> int:
    """Advance default -> alternatives -> default."""
    count = len(entry.routes)
    if count <= 1:
        return 0
    current = resolve_route(entry, index)
    current_index = next(
        (i for i, route in enumerate(entry.routes) if route == current), 0
    )
    return (current_index + 1) % count
