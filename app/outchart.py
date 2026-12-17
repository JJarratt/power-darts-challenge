"""The checkout chart: data loading, bands, tokens and route selection.

Pure Python with no Flask or database imports. The JSON ships with the app
and is validated once at import, so malformed routes fail fast rather than
rendering a wrong checkout.

``app/outchart.json`` schema (JSON cannot contain comments, so it is documented
here):

* ``meta.bands``: inclusive ``[start, end]`` score ranges in ascending order.
  ``chart()`` reverses them so the UI displays the highest scores first.
* ``meta.bogeys``: scores with no checkout route; must match the score entries
  flagged ``bogey`` exactly.
* ``meta.sources`` / ``meta.default_policy``: provenance notes shown nowhere at
  runtime but useful when updating the data.
* ``scores``: object keyed by score string for every integer 2-170. Playable
  scores contain ``band`` (``"<start>-<end>"`` matching ``meta.bands``),
  ``bogey: false``, ``default`` (a dart-token route) and optional
  ``alternatives`` as ``[{"route": [...]}, ...]``. Bogey entries have
  ``bogey: true`` and must not carry routes.

Route tokens are ``S<1-20>``, ``D<1-20>``, ``T<1-20>``, ``25`` (outer bull) and
``BULL`` (inner bull). Each route's token values must sum to its score.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).with_name("outchart.json")

# Token vocabulary shared by the data files and the server-side validator.
# Singles/doubles/trebles encode their bed in the suffix; bull tokens are the
# two special non-multiplier names.
MULTIPLIERS = {"S": 1, "D": 2, "T": 3}
TOKEN_VALUES = {"BULL": 50, "25": 25}


@dataclass(frozen=True)
class OutEntry:
    """One out score and its preferred/alternate routes.

    ``routes`` exposes the default route first followed by every stored
    alternative; the UI treats the default as index 0 and cycles through the
    rest. Bogeys have no routes at all.
    """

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
    """A display band, highest scores first, with its human label."""

    label: str
    entries: tuple[OutEntry, ...]


@dataclass(frozen=True)
class Outchart:
    """Validated chart data indexed both by score and display band."""

    entries: dict[int, OutEntry]
    bands: tuple[Band, ...]

    @property
    def bogeys(self) -> tuple[int, ...]:
        """Scores in the 2-170 range that cannot be checked out."""
        return tuple(sorted(score for score, entry in self.entries.items() if entry.bogey))


def token_kind(token: str) -> str:
    """CSS class suffix for a dart token (bull and 25 get dedicated classes)."""
    if token == "BULL":
        return "bull"
    if token == "25":
        return "s25"
    return {"S": "s", "D": "d", "T": "t"}[token[0]]


def token_label(token: str) -> str:
    """Visible pill label: singles show just the number (S20 -> 20).

    Doubles/trebles keep their prefix because the multiplier matters for a
    checkout route; the template renders bull tokens as-is.
    """
    return token[1:] if token.startswith("S") else token


def token_value(token: str) -> int:
    """Parse a route token into its point value, rejecting unknown tokens."""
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
    """Sum a checkout route; used to validate data files against their score."""
    return sum(token_value(token) for token in route)


def band_label(start: int, end: int) -> str:
    """Human label for a chart band.

    The top band is shown descending (170 down to 160) to match dart checkout
    convention; 60+ scores are grouped by decade (``"80s"``) and lower scores
    keep an inclusive numeric range.
    """
    if (start, end) == (160, 170):
        return "170–160"
    if start >= 60:
        return f"{start}s"
    return f"{start}–{end}"


def _entry(score: int, raw: dict) -> OutEntry:
    """Convert one raw JSON score object into an immutable ``OutEntry``."""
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
    """Enforce the chart invariants at load time.

    Catching malformed data here (import time) is preferable to silently
    showing a wrong route to a player mid-leg. Checks cover complete 2-170
    coverage, bogey consistency, playable scores having routes, and every
    route being non-empty and summing to its score.
    """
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
    """Load and validate the chart once per process.

    ``lru_cache`` keeps the parsed dataclasses shared across requests; restart
    the process after editing ``outchart.json``. Bands are built from the
    reversed metadata list so entries are grouped by their stored ``band`` key
    and ordered highest score first within each band.
    """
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
    """The selected route, falling back to the chart default.

    ``index`` comes from user preferences JSON and is therefore untrusted:
    booleans (``bool`` is an ``int`` subclass), non-integers and out-of-range
    values all resolve to the default rather than raising.
    """
    routes = entry.routes
    if not routes:
        return None
    if isinstance(index, bool) or not isinstance(index, int):
        return routes[0]
    if not 0 <= index < len(routes):
        return routes[0]
    return routes[index]


def next_index(entry: OutEntry, index: object) -> int:
    """Advance default -> alternatives -> default.

    Finds the currently resolved route by value first, so an invalid/stale
    stored index (or duplicate route) still advances deterministically. A
    single-route entry always stays on index 0.
    """
    count = len(entry.routes)
    if count <= 1:
        return 0
    current = resolve_route(entry, index)
    current_index = next(
        (i for i, route in enumerate(entry.routes) if route == current), 0
    )
    return (current_index + 1) % count
