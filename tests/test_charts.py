"""Chart axis scaling: top follows the observed PB, not the game maximum."""

from __future__ import annotations

from datetime import date

from app.charts import line_chart

DAY = date(2026, 1, 5)


def _values(chart) -> list[int]:
    return [line["value"] for line in chart["grid"]]


def test_axis_top_is_pb_plus_10():
    chart = line_chart([(DAY, 35), (DAY, 50)], 300)
    assert _values(chart) == [0, 15, 30, 45, 60]
    assert chart["pb"] == 50
    # PB line sits below the top gridline, with headroom above it.
    assert chart["padding"] < chart["pb_y"] < chart["grid"][-2]["y"] + 1


def test_axis_top_capped_at_theoretical_max():
    chart = line_chart([(DAY, 210), (DAY, 400)], 400)
    assert _values(chart)[-1] == 400


def test_axis_keeps_negative_minimum():
    chart = line_chart([(DAY, -35), (DAY, 120), (DAY, 64)], 1437)
    assert _values(chart)[0] == -35
    assert _values(chart)[-1] == 130


def test_axis_without_theoretical_max():
    chart = line_chart([(DAY, 125)], None)
    assert _values(chart)[-1] == 135


def test_axis_all_zero_scores():
    chart = line_chart([(DAY, 0)], 300)
    assert _values(chart) == [0, 2, 5, 8, 10]  # round() ties-to-even, as before


def test_empty_series_has_no_chart():
    assert line_chart([], 300) is None
