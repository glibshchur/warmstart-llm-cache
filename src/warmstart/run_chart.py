"""Draw the precision curve for the README from its results file: ``make chart``. No key."""

from __future__ import annotations

import json
from pathlib import Path

from warmstart.semantic import THRESHOLD

CHART = Path("docs") / "images" / "precision-curve.svg"
WIDTH, HEIGHT, LEFT, RIGHT, TOP, BOTTOM = 860, 400, 60, 210, 70, 60
LINES = (("with the details check", "#257de0"), ("similarity alone", "#f47230"))
NAMES = {"with the details check": "Score and details check", "similarity alone": "Score alone"}


def draw(found: dict) -> str:
    thresholds = [p["threshold"] for p in found["similarity alone"]]
    low, high = min(thresholds), max(thresholds)

    def x(threshold: float) -> float:
        return LEFT + (threshold - low) / (high - low) * (WIDTH - LEFT - RIGHT)

    def y(part: float) -> float:
        return HEIGHT - BOTTOM - part * (HEIGHT - TOP - BOTTOM)

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        'font-family="system-ui,-apple-system,Segoe UI,sans-serif" font-size="13" fill="#666">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>',
        '<text x="20" y="28" font-size="17" font-weight="600" fill="#191919">'
        "Matches by meaning that got the right reply</text>",
        '<text x="20" y="49">Questions the threshold was not tuned on, five runs of 1,000</text>',
    ]
    for part in (0, 0.25, 0.5, 0.75, 1):
        color = "#c2c2c2" if part == 0 else "#e7e7e7"
        out.append(
            f'<path d="M{LEFT} {y(part):.1f}H{WIDTH - RIGHT}" stroke="{color}"/>'
            f'<text x="{LEFT - 8}" y="{y(part) + 4:.1f}" text-anchor="end">{part:.0%}</text>'
        )
    for tick in (0.6, 0.7, 0.8, 0.9, 0.98):
        if low <= tick <= high:
            out.append(
                f'<text x="{x(tick):.1f}" y="{HEIGHT - BOTTOM + 20}" text-anchor="middle">'
                f"{tick:.2f}</text>"
            )
    middle = (LEFT + WIDTH - RIGHT) / 2
    out.append(
        f'<text x="{middle}" y="{HEIGHT - 14}" text-anchor="middle">'
        "Similarity score needed to reuse a reply (stricter to the right)</text>"
        f'<path d="M{x(THRESHOLD):.1f} {TOP}V{HEIGHT - BOTTOM}" stroke="#666" '
        'stroke-width="1.5" stroke-dasharray="6 4"/>'
        f'<text x="{x(THRESHOLD) - 7:.1f}" y="{HEIGHT - BOTTOM - 10}" text-anchor="end">'
        f"Used: {THRESHOLD}</text>"
    )
    for name, color in LINES:
        points = sorted((x(p["threshold"]), y(p["precision"])) for p in found[name])
        path = "L".join(f"{a:.1f} {b:.1f}" for a, b in points)
        used = next(p for p in found[name] if p["threshold"] == THRESHOLD)
        a, b = points[-1]
        out.append(
            f'<path d="M{path}" fill="none" stroke="{color}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{x(THRESHOLD):.1f}" cy="{y(used["precision"]):.1f}" r="5" '
            f'fill="{color}" stroke="#fff" stroke-width="2"/>'
            f'<text x="{a + 12:.1f}" y="{b + 1:.1f}" font-weight="600" fill="#191919">'
            f"{NAMES[name]}</text>"
            f'<text x="{a + 12:.1f}" y="{b + 19:.1f}">{used["precision"]:.0%} right at '
            f"{THRESHOLD}</text>"
        )
    return "\n".join([*out, "</svg>\n"])


def main() -> None:
    newest = sorted(Path("results").glob("*-curve-test.json"))[-1]
    CHART.parent.mkdir(parents=True, exist_ok=True)
    CHART.write_text(draw(json.loads(newest.read_text())))
    print(f"Drew {CHART} from {newest}")


if __name__ == "__main__":
    main()
