"""Portable SVG, including exact values, units and region-year labels."""
from html import escape


def svg(rows):
    ok = [r for r in rows if r.get("status") == "completed"]
    charts = {}
    if not ok:
        return charts
    for n, route in enumerate(dict.fromkeys(r["route"] for r in ok), 1):
        group = [r for r in ok if r["route"] == route]
        charts[f"route_{n}.svg"] = bars(group, route, False)
    if len({(r["product"], r["unit"]) for r in ok}) == 1:
        charts["comparison.svg"] = bars(ok, "LCOP by scenario", True)
    return charts


def bars(rows, title, grouped):
    h = 135 + len(rows) * 47
    colors = ["#166d88", "#b75829", "#416ab6", "#5c8a48", "#866696"]
    routes = list(dict.fromkeys(r["route"] for r in rows))
    minimum = min(0, min(r["result"]["lcop"] for r in rows))
    maximum = max(0, max(r["result"]["lcop"] for r in rows))

    def text(x, y, label, size=14, color="#24354d"):
        return (
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}">{escape(str(label))}</text>'
        )

    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 {h}" width="1080" height="{h}" font-family="Arial, sans-serif">',
        '<rect width="100%" height="100%" fill="white"/>',
        text(24, 34, title, 21),
        text(
            24,
            60,
            f'Pre-tax LCOP · {rows[0]["unit"]} {rows[0]["product"]} · fixed base investment & labor',
            14,
        ),
    ]
    for i, row in enumerate(rows):
        s = row["scenario"]
        y = 82 + 47 * i
        label = f'{s["region"]} · {s["year"]}'
        body.append(text(24, y + 19, label))
        if grouped:
            body.append(text(185, y + 19, row["route"][:33], 13))
        x = 436 if grouped else 220
        value = row["result"]["lcop"]
        scale = (968 - x) / (maximum - minimum or 1)
        x = x + scale * (min(0, value) - minimum)
        w = scale * abs(value)
        color = colors[routes.index(row["route"]) % len(colors)]
        body.extend(
            [
                f'<rect x="{x}" y="{y}" width="{w:.3f}" height="28" rx="3" fill="{color}"/>',
                text(x + w + 10, y + 19, f"{value:.5f}", 14),
            ]
        )
    body.append(
        text(
            24,
            h - 18,
            "Partial localization · see resolution.json for retained inputs, currency conversion and estimates.",
            12,
        )
    )
    return "".join(body) + "</svg>"
