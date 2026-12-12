"""Tiny server-side SVG chart helpers (no JS chart library needed)."""

from __future__ import annotations

from typing import Sequence


def line_chart(
    series: Sequence[tuple],
    max_value: int | None,
    *,
    lower_is_better: bool = False,
    min_value: int | None = None,
    width: int = 560,
    height: int = 150,
    padding: int = 14,
) -> dict | None:
    """Build coordinates for a points-over-time line chart with a PB line.

    ``series`` is a list of ``(date, points)`` (an optional third id is
    ignored) in chronological order. ``min_value`` lets games such as Bob's 27
    plot negative scores.
    """
    if not series:
        return None

    scores = [int(item[1]) for item in series]
    high = int(max_value) if max_value is not None else max(scores)
    high = max(high, max(scores), 1)
    low = min_value if min_value is not None else min(0, min(scores))
    low = min(low, min(scores))
    if high <= low:
        high = low + 1

    inner_w = width - padding * 2
    inner_h = height - padding * 2
    count = len(series)

    def x_at(i: int) -> float:
        if count == 1:
            return padding + inner_w / 2
        return padding + inner_w * (i / (count - 1))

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
                "date": played_at,
                "label": played_at.strftime("%d %b")
                if hasattr(played_at, "strftime")
                else str(played_at),
            }
        )

    best = min(scores) if lower_is_better else max(scores)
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
        "polyline": polyline,
        "area": area,
        "dots": dots,
        "pb": best,
        "pb_y": pb_y,
        "grid": grid,
        "first": series[0],
        "last": series[-1],
        "count": count,
        "min": low,
        "max": high,
    }
