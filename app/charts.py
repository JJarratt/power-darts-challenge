"""Tiny server-side SVG chart helpers (no JS chart library needed)."""

from __future__ import annotations

from typing import Sequence


def line_chart(
    series: Sequence[tuple],
    max_value: int | None,
    *,
    min_value: int | None = None,
    width: int = 560,
    height: int = 150,
    padding: int = 14,
    left_padding: int = 38,
) -> dict | None:
    """Build coordinates for a points-over-time line chart with a PB line.

    ``series`` is a list of ``(date, points)`` (an optional third id is
    ignored) in chronological order. ``min_value`` lets games such as Bob's 27
    plot negative scores.

    The y-axis top is the highest observed score plus 10 points of headroom,
    capped at ``max_value`` (the game's theoretical maximum) when one is given
    but never below the observed maximum. ``left_padding`` reserves the gutter
    the template uses for grid value labels; it is returned as ``left``.
    """
    if not series:
        return None

    scores = [int(item[1]) for item in series]
    observed_max = max(scores)
    high = observed_max + 10
    if max_value is not None:
        high = min(high, int(max_value))
        high = max(high, observed_max)
    high = max(high, 1)
    low = min_value if min_value is not None else min(0, min(scores))
    low = min(low, min(scores))
    if high <= low:
        high = low + 1

    inner_w = width - left_padding - padding
    inner_h = height - padding * 2
    count = len(series)

    def x_at(i: int) -> float:
        if count == 1:
            return left_padding + inner_w / 2
        return left_padding + inner_w * (i / (count - 1))

    def y_at(points: int) -> float:
        ratio = max(0.0, min(1.0, (points - low) / (high - low)))
        return height - padding - inner_h * ratio

    points_out = []
    dots = []
    for i, item in enumerate(series):
        played_at, score = item[0], item[1]
        x = round(x_at(i), 2)
        y = round(y_at(score), 2)
        points_out.append((x, y))
        dots.append(
            {
                "x": x,
                "y": y,
                "points": score,
                "label": played_at.strftime("%d %b")
                if hasattr(played_at, "strftime")
                else str(played_at),
            }
        )

    best = max(scores)
    pb_y = round(y_at(best), 2)
    baseline = round(y_at(low), 2)

    polyline = " ".join(f"{x},{y}" for x, y in points_out)
    area = (
        f"{points_out[0][0]},{baseline} "
        + " ".join(f"{x},{y}" for x, y in points_out)
        + f" {points_out[-1][0]},{baseline}"
    )

    grid = []
    for step in (0, 0.25, 0.5, 0.75, 1.0):
        grid.append(
            {
                "y": round(height - padding - inner_h * step, 2),
                "value": round(low + (high - low) * step),
            }
        )

    return {
        "width": width,
        "height": height,
        "padding": padding,
        "left": left_padding,
        "polyline": polyline,
        "area": area,
        "dots": dots,
        "pb": best,
        "pb_y": pb_y,
        "grid": grid,
        "count": count,
    }
