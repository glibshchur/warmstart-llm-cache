"""Turns the figures of a run into one page. Every sentence follows from the figures."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path
from string import Template

WRONG_LIMIT = 0.01
DISCOUNT_LIMIT = 0.95
STATES = {
    "ok": ("✓", "OK"),
    "unsure": ("?", "Good so far, not proven"),
    "bad": ("!", "Needs attention"),
}


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    value: str
    detail: str
    sure: bool = True  # False: nothing is wrong, but too little was checked to rely on it

    @property
    def state(self) -> str:
        return "bad" if not self.ok else "ok" if self.sure else "unsure"


def share(part: float) -> str:
    return f"{part:.0%}" if part == 0 or part >= 0.1 else f"{part:.1%}"


def checks(d: dict) -> list[Check]:
    rate = d["wrong"] / d["reused"] if d["reused"] else 0.0
    sources = sum(r["wrong"] > 0 for r in d["replies"])
    wrong = f"{share(rate)} of reused replies went to a question they didn't answer. "
    if d["wrong"]:
        came_from = "1 saved reply" if sources == 1 else f"{sources} saved replies"
        wrong += f"They came from {came_from}, shown first in the list below. "
    could_be = d["wrong, could be"]
    sure = could_be is not None and could_be < WRONG_LIMIT
    limit = f"Must be under {WRONG_LIMIT:.0%}."
    if rate < WRONG_LIMIT and not sure:
        limit += " This test is too small to be sure of that"
        limit += f": the true rate could be up to {share(could_be)}." if could_be else "."
    leaks = "One customer's details went to another. " if d["leaks"] else ""
    return [
        Check(
            "Wrong replies",
            rate < WRONG_LIMIT,
            f"{d['wrong']} of {d['reused']}",
            f"{wrong}{limit}",
            sure,
        ),
        Check(
            "Private details shared",
            d["leaks"] == 0,
            str(d["leaks"]),
            f"{leaks}Counts replies that showed one customer's details to another. Must be zero.",
        ),
        Check(
            "Provider discount",
            d["discounted"] >= DISCOUNT_LIMIT,
            share(d["discounted"]),
            "New replies that got the discount. Without this check, losing it would only show up "
            f"on the bill. Must be at least {DISCOUNT_LIMIT:.0%}.",
        ),
    ]


def headline(d: dict) -> str:
    """Claims only the saving the page says is safe to use."""
    wrong, leaks, _ = checks(d)
    reuse = wrong.ok and wrong.sure and leaks.ok
    before, now = d["usd without"], d["usd now" if reuse else "usd discount only"]
    if now >= before:
        return "The assistant's bill doesn't fall"
    alone = "" if reuse else " with the discount alone"
    return f"The assistant's bill falls by {1 - now / before:.0%}{alone}"


def lead(d: dict) -> str:
    before, discount, now = d["usd without"], d["usd discount only"], d["usd now"]
    return (
        f"At {d['a month']:,} questions a month, we estimate a bill of ${before:,.0f} at full "
        f"price. A discount from the AI provider takes off ${before - discount:,.0f}. Reusing "
        f"saved replies takes off ${discount - now:,.0f} more, and answered "
        f"{share(d['reused'] / d['questions'])} of the questions in this test."
    )


def verdict(found: list[Check]) -> str:
    """What the reader should do. The discount is about money; the other two reach customers."""
    wrong, leaks, discount = (c.ok for c in found)
    unsure = wrong and not found[0].sure
    if wrong and leaks and discount and not unsure:
        return "All three checks pass. Nothing to do except read the replies below."
    steps = []
    if not leaks:
        steps.append("Stop reusing replies now: private details reached the wrong customer.")
    elif not wrong:
        steps.append(
            "Don't reuse replies for real customers until the wrong ones are fixed. "
            "The discount is safe to keep."
            if discount
            else "Don't reuse replies for real customers until the wrong ones are fixed."
        )
    elif unsure:
        steps.append(
            "Don't send saved replies to customers yet. No problem was found, but the test is too "
            "small to be sure. Next, test on real questions without showing customers the result."
            + (" The discount is safe to keep." if discount else "")
        )
    if not discount:
        steps.append("Ask the team that runs the assistant why the discount is being missed.")
    return " ".join(steps)


def check_card(c: Check) -> str:
    mark, word = STATES[c.state]
    return (
        f'<li class="card {c.state}"><h3>{escape(c.name)}</h3>'
        f'<p class="status"><span class="mark" aria-hidden="true">{mark}</span>{word}</p>'
        f'<p class="value">{escape(c.value)}</p><p>{escape(c.detail)}</p></li>'
    )


def cost_bars(d: dict) -> str:
    bars = [
        ("Full price", d["usd without"]),
        ("With the provider's discount", d["usd discount only"]),
        ("With the discount and saved replies", d["usd now"]),
    ]
    most = max(usd for _, usd in bars)
    return "".join(
        f'<div class="bar"><span>{name}</span><div class="track">'
        f'<i style="width:{usd / most * 100:.1f}%"></i><b>${usd:,.0f}</b></div></div>'
        for name, usd in bars
    )


def top_of_axis(blocks: list[dict]) -> int:
    most = max((b["same words"] + b["same meaning"] for b in blocks), default=0)
    return max(20, -(-most // 20) * 20)


def columns(d: dict) -> str:
    top, out = top_of_axis(d["blocks"]), []
    for n, b in enumerate(d["blocks"]):
        words, meaning = b["same words"], b["same meaning"]
        name = f"Questions {n * 100 + 1:,} to {(n + 1) * 100:,}"
        parts = "".join(
            f'<i class="{kind}" style="height:{count / top * 100:.1f}%"></i>'
            for kind, count in (("meaning", meaning), ("words", words))
            if count
        )
        total = f"<b>{words + meaning}</b>" if n in (0, len(d["blocks"]) - 1) else ""
        out.append(
            f'<div class="col" tabindex="0" role="img" aria-label="{name}: {words + meaning} '
            f'reused, {words} same words, {meaning} same meaning"><div class="stack">{total}'
            f'{parts}</div><span class="tick">{(n + 1) * 100:,}</span>'
            f'<span class="tip" aria-hidden="true"><strong>{name}</strong>'
            f'<span><em class="words"></em>Same words <b>{words}</b></span>'
            f'<span><em class="meaning"></em>Same meaning <b>{meaning}</b></span></span></div>'
        )
    return "".join(out)


def grid(d: dict) -> str:
    top = top_of_axis(d["blocks"])
    return "".join(
        f'<span style="bottom:{at / top * 100:.0f}%">{at}</span>' for at in (0, top // 2, top)
    )


def block_rows(d: dict) -> str:
    return "".join(
        f"<tr><th scope='row'>{n * 100 + 1:,} to {(n + 1) * 100:,}</th><td>{b['same words']}</td>"
        f"<td>{b['same meaning']}</td><td>{b['same words'] + b['same meaning']}</td></tr>"
        for n, b in enumerate(d["blocks"])
    )


def times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def wrong_tag(r: dict) -> str:
    if r["wrong"] < r["times"]:
        return f"Wrong {r['wrong']} of the {r['times']} times it was reused"
    if r["times"] == 1:
        return "Reused once, and wrong"
    return f"Wrong all {r['times']} times it was reused"


def reply_item(r: dict) -> str:
    why = ""
    if r["wrong"]:
        tags = [f'<span class="tag bad">! {wrong_tag(r)}</span>']
        if r["personal"]:
            why = (
                '<p class="why">Why it counts as wrong: customers who ask this want to know about '
                "their own order or account, and a shared reply can only give general directions. "
                "The fix is to spot such questions and always write those customers a new "
                "reply.</p>"
            )
    else:
        tags = [f'<span class="tag">Reused {times(r["times"])}</span>']
    if r["plus"]:
        tags.append('<span class="tag">Plus members only</span>')
    return (
        f'<li><p class="tags">{"".join(tags)}</p><p class="asked">“{escape(r["question"])}”</p>'
        f'<p class="reply">{escape(r["reply"])}</p>{why}</li>'
    )


def seconds(ms: float) -> str:
    return "under 0.01 s" if ms < 10 else f"{ms / 1000:.2f} s"


def wait(d: dict) -> str:
    change = d["ms now"] / d["ms without"] - 1
    if abs(change) < 0.03:
        compared = "About the same as"
    else:
        size = "Slightly" if abs(change) < 0.1 else "Clearly"
        compared = f"{size} {'longer' if change > 0 else 'shorter'} than"
    text = f"{compared} the {seconds(d['ms without'])} it took without any saving."
    if d["ms saved"] is not None:
        text += f" A saved reply takes {seconds(d['ms saved'])}. "
        if d["ms new"] > d["ms without"]:
            text += f"A new one takes {seconds(d['ms new'])}, because using the discount adds time."
        else:
            text += f"A new one takes {seconds(d['ms new'])}."
    return text


def render(d: dict) -> str:
    found = checks(d)
    worst = max((c.state for c in found), key=list(STATES).index)
    template = Template((Path(__file__).parent / "dashboard.html").read_text())
    return template.substitute(
        headline=headline(d),
        lead=escape(lead(d)),
        month=f"{d['a month']:,}",
        questions=f"{d['questions']:,}",
        verdict=escape(verdict(found)),
        verdict_class=worst,
        verdict_mark=STATES[worst][0],
        checks="".join(check_card(c) for c in found),
        cost=cost_bars(d),
        reused=share(d["reused"] / d["questions"]),
        reused_count=f"{d['reused']:,}",
        columns=columns(d),
        grid=grid(d),
        block_rows=block_rows(d),
        wait=seconds(d["ms now"]),
        wait_compared=wait(d),
        replies="".join(reply_item(r) for r in d["replies"]),
    )
