"""Turns numbers into chart geometry (percentages). The drawing is partials/charts.html and pantry.css: columns and bars
are plain HTML and lines are stretched SVG, so text keeps its size on a phone."""
from .money import decimals


def scale(values: list[int], unit: int) -> dict:
    """A round axis around the values, always with zero in it. `unit` = one whole of the currency, in its smallest unit."""
    hi, lo = max([0, *values]), min([0, *values])
    span = max(hi - lo, unit)
    step = 10 ** (len(str(int(span / 4))) - 1)
    step = max(unit, next(step * m for m in (1, 2, 2.5, 5, 10) if span / (step * m) <= 4.5))
    top, bottom = int(-(-hi // step) * step), int(lo // step * step)
    top = top or (int(step) if not bottom else 0)
    ticks, t = [], bottom
    while t <= top + 1e-9:
        ticks.append({"value": int(t), "y": (t - bottom) * 100 / (top - bottom)})
        t += step
    return {"lo": bottom, "hi": top, "ticks": ticks, "zero": -bottom * 100 / (top - bottom)}


def _pct(sc: dict, v: float) -> float:
    return (v - sc["lo"]) * 100 / (sc["hi"] - sc["lo"])


def columns(me, rows: list[dict], names: list[str], stacked: bool = False, legend: bool = True, colors: tuple = ("a", "b", "c")) -> dict:
    """rows: {label, values, url?, long?, note?}. Next to each other, or on top of each other. Nothing goes below zero."""
    unit = 10 ** decimals(me.currency)
    sc = scale([max(0, sum(max(0, v) for v in r["values"])) if stacked else max(0, *r["values"]) for r in rows], unit)
    out = []
    for r in rows:
        bars = [{"c": colors[i], "h": round(_pct(sc, max(0, v)), 2)} for i, v in enumerate(r["values"])]
        out.append({**r, "bars": bars, "tip": list(zip(names, r["values"], colors))})
    return {"scale": sc, "cols": out, "stacked": stacked, "legend": list(zip(names, colors)) if legend and len(names) > 1 else [], "names": names}


def lines(me, labels: list[str], series: list[dict], ticks: list[tuple[int, str]], n: int | None = None, band: tuple[list, list] | None = None, money: bool = True) -> dict:
    """series: {name, values, c, dash?, area?}; shorter ones just stop. ticks: (index, text) along the bottom."""
    n = n or len(labels)
    every = [v for s in series for v in s["values"]] + (band[0] + band[1] if band else [])
    sc = scale(every, 10 ** decimals(me.currency) if money else 10)
    x = lambda i: round(i * 100 / max(1, n - 1), 3)
    path = lambda vs: "M" + "L".join(f"{x(i)} {100 - _pct(sc, v):.2f}" for i, v in enumerate(vs))
    out = []
    for s in series:
        if not s["values"]:
            continue
        d = path(s["values"])
        end = len(s["values"]) - 1
        out.append({**s, "d": d, "x": x(end), "y": round(_pct(sc, s["values"][end]), 2), "end": s["values"][end],
                    "fill": f"{d}L{x(end)} {100 - sc['zero']:.2f}L0 {100 - sc['zero']:.2f}Z" if s.get("area") else None})
    points = [{"x": x(i), "label": labels[i], "tip": [(s["name"], s["values"][i], s["c"]) for s in series if i < len(s["values"])]} for i in range(n)]
    return {"scale": sc, "lines": out, "points": points, "w": 100 / max(1, n - 1), "ticks": [{"x": x(i), "text": t} for i, t in ticks], "money": money,
            "legend": [(s["name"], s["c"], s.get("dash")) for s in series if s["values"]] if len([s for s in series if s["values"]]) > 1 else [],
            "band": f"{path(band[1])}L" + "L".join(f"{x(i)} {100 - _pct(sc, band[0][i]):.2f}" for i in range(len(band[0]) - 1, -1, -1)) + "Z" if band else None}
