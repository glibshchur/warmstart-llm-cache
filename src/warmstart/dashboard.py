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


def one_in(rate: float) -> str:
    """ "1 in 220" is easier to picture than 0.45%."""
    n = 1 / rate
    return f"1 in {round(n, -1 if n >= 100 else 0):,.0f}"


def wrong_replies(d: dict) -> Check:
    """Judged on the bigger test, because 1,000 questions reuse too few replies to tell."""
    big, sources = d["bigger test"], sum(r["wrong"] > 0 for r in d["replies"])
    here = d["wrong"] / d["reused"] if d["reused"] else 0.0
    rate = big["wrong"] / big["reused"] if big["reused"] else 0.0
    ok = here < WRONG_LIMIT and rate < WRONG_LIMIT
    sure = big["wrong, could be"] is not None and big["wrong, could be"] < WRONG_LIMIT
    wrong, reused, where = big["wrong"], big["reused"], ""
    if here >= WRONG_LIMIT:
        wrong, reused = d["wrong"], d["reused"]
        came_from = "1 saved reply" if sources == 1 else f"{sources} saved replies"
        where = f"They came from {came_from}, shown first in the list below. "
    if wrong:
        said = f"About {one_in(wrong / reused)} saved replies didn't fit the question. {where}"
    else:
        said = "Every saved reply fit the question. "
    said += f"Our limit is {one_in(WRONG_LIMIT)}"
    if ok and sure:
        said += ", and we checked enough to be confident we're under it"
    elif ok:
        said += ", but we checked too few to be confident we're under it"
    return Check("Wrong replies", ok, f"{wrong:,} of {reused:,}", f"{said}.", sure)


def checks(d: dict) -> list[Check]:
    leaked = d["leaks"] + d["bigger test"]["leaks"]
    leaks = "One customer's details went to another. " if leaked else ""
    return [
        wrong_replies(d),
        Check(
            "Private details shared",
            leaked == 0,
            str(leaked),
            f"{leaks}Counts replies that showed one customer's details to another. Must be zero.",
        ),
        Check(
            "Provider discount",
            d["discounted"] >= DISCOUNT_LIMIT,
            share(d["discounted"]),
            f"Share of new replies that got the discount. Must be at least {DISCOUNT_LIMIT:.0%}. "
            "If it drops, customers notice nothing, but the bill goes up.",
        ),
    ]


def headline(d: dict) -> str:
    """Claims only the discount. No test here can say that reuse is safe with real customers."""
    before, now = d["usd without"], d["usd discount only"]
    if now >= before:
        return "The assistant's bill doesn't fall"
    return f"The assistant's bill falls by {1 - now / before:.0%} with the discount alone"


def lead(d: dict) -> str:
    before, discount, now = d["usd without"], d["usd discount only"], d["usd now"]
    return (
        f"At {d['a month']:,} questions a month, we estimate a bill of ${before:,.0f} at full "
        f"price. A discount from the AI provider brings it to ${discount:,.0f}. Reusing saved "
        f"replies as well would bring it to ${now:,.0f}. They answered "
        f"{share(d['reused'] / d['questions'])} of the questions in this test."
    )


def verdict(found: list[Check]) -> str:
    """What the reader should do. The discount is about money; the other two reach customers."""
    wrong, leaks, discount = (c.ok for c in found)
    unsure = wrong and not found[0].sure
    if wrong and leaks and discount and not unsure:
        return (
            "All three checks pass, but only on made-up questions. Keep the discount. Don't send "
            "saved replies to customers yet: first compare them with new replies on real "
            "questions, behind the scenes."
        )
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
            "Don't send saved replies to customers yet. The test is too small to be sure they are "
            "safe." + (" The discount is safe to keep." if discount else "")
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
    text = (
        f"{compared} the {seconds(d['ms without'])} it took without the discount or saved replies."
    )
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
        checked=f"{d['bigger test']['questions']:,}",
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
        listed=(
            "The ones that went to the wrong question come first, then the most reused."
            if any(r["wrong"] for r in d["replies"])
            else "None of them went to the wrong question, so the most reused come first."
        ),
        replies="".join(reply_item(r) for r in d["replies"]),
    )
