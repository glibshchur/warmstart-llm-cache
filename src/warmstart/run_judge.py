"""Check the semantic layer against judges who can't see our answer key. No key, no cost.

``--sheets`` writes numbered items: a question, the customer's plan and a reply. Three
kinds are mixed, and nothing on the sheet says which is which:

- hits: a question and the saved reply our semantic layer would give it;
- originals: the question that reply was really written for. A reply that is wrong here too is
  the model's mistake, not the cache's;
- known bad: a close match that our key says is wrong. A judge who passes these can't be trusted.

``make judge`` compares the verdicts with the key, which is in a file of its own.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from warmstart.baseline import RECORDINGS
from warmstart.client import Settings
from warmstart.details import details
from warmstart.key import fingerprint, normalize
from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank
from warmstart.recording import Recording
from warmstart.replay import highest_likely_rate
from warmstart.routed import asks_for_record, routed_request
from warmstart.router import route
from warmstart.run_curve import is_right
from warmstart.semantic import THRESHOLD, Embedder
from warmstart.traffic import Request, make_traffic

FOLDER = Path("results") / "judge"
PAGE = Path(".labels") / "label.html"  # not committed: it can be made again
STREAMS, HITS, KNOWN_BAD = 60, 800, 150
AGAIN_HITS, AGAIN_BAD = 70, 30


def recorded_replies() -> list[tuple[Request, str]]:
    """Each shared question of the paid run once, with the reply it got."""
    settings = Settings()
    recording = Recording(RECORDINGS / "baseline-main.jsonl", settings, prefix_cache=False)
    found = {}
    for request in make_traffic(1000):
        if route(request.ask).personal:
            continue
        reply = recording.replies[routed_request(request.ask).key(settings)][0].text
        if not asks_for_record(reply):
            found.setdefault((normalize(request.ask.text), request.ask.tier), (request, reply))
    return list(found.values())


def candidates() -> tuple[list, list]:
    """(first request, its reply, question now) for every hit, and for every known bad match."""
    saved, bank = recorded_replies(), load_bank()
    asked = {
        (normalize(r.ask.text), r.ask.tier): r
        for seed in range(STREAMS, 0, -1)
        for r in make_traffic(1000, seed=seed)
        if not route(r.ask).personal
    }
    texts = sorted({r.ask.text for r in asked.values()} | {r.ask.text for r, _ in saved})
    vectors = dict(zip(texts, Embedder().many(texts), strict=True))
    turns_on = {text: details(text) for text in texts}
    hits, bad = [], []
    for tier in ("standard", "plus"):
        first = [(r, reply) for r, reply in saved if r.ask.tier == tier]
        matrix = np.array([vectors[r.ask.text] for r, _ in first])
        for now in (r for r in asked.values() if r.ask.tier == tier):
            scores = matrix @ vectors[now.ask.text]
            close = [
                int(i)
                for i in np.argsort(-scores)
                if scores[i] >= THRESHOLD
                and normalize(first[i][0].ask.text) != normalize(now.ask.text)
            ]
            mine = turns_on[now.ask.text]
            same = [i for i in close if mine and turns_on[first[i][0].ask.text] == mine]
            if same:
                hits.append((*first[same[0]], now))
            elif close and not is_right(bank, first[close[0]][0], now):
                bad.append((*first[close[0]], now))
    return hits, bad


def spread(rng: random.Random, pairs: list, count: int) -> list:
    """Take from each kind of question in turn, so one common kind can't fill the sample."""
    kinds = defaultdict(list)
    for pair in rng.sample(pairs, len(pairs)):
        answer = pair[2].answer
        kinds[answer.split("/")[-1].split("-")[0] if "/" in answer else answer].append(pair)
    taken = []
    while len(taken) < count and any(kinds.values()):
        taken += [listed.pop() for listed in kinds.values() if listed]
    return taken[:count]


def write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def make_sheets(judges: int) -> None:
    rng = random.Random(8)
    hits, bad = candidates()
    print(f"{len(hits)} different hits and {len(bad)} known bad matches to choose from")
    chosen = [("hit", *p) for p in rng.sample(hits, HITS)]
    chosen += [("known bad", *p) for p in spread(rng, bad, KNOWN_BAD)]
    originals = {(first.ask.text, first.ask.tier): (first, reply) for _, first, reply, _ in chosen}
    chosen += [("original", first, reply, first) for first, reply in originals.values()]
    rng.shuffle(chosen)
    items, key = [], []
    for n, (kind, first, reply, now) in enumerate(chosen, 1):
        items.append({"id": n, "plan": now.ask.tier, "question": now.ask.text, "reply": reply})
        key.append({"id": n, "kind": kind, "written_for": first.ask.text, "answer": now.answer})
    by_kind = {kind: [k["id"] for k in key if k["kind"] == kind] for kind in ("hit", "known bad")}
    hundred = rng.sample(by_kind["hit"], AGAIN_HITS)
    hundred += rng.sample(by_kind["known bad"], AGAIN_BAD)
    rng.shuffle(hundred)
    FOLDER.mkdir(parents=True, exist_ok=True)
    write(FOLDER / "items.jsonl", items)
    write(FOLDER / "key.jsonl", key)
    (FOLDER / "hundred.json").write_text(json.dumps(hundred) + "\n")
    print(Counter(k["kind"] for k in key), f"{len(items)} items, about {len(items) // judges} each")


def score(verdicts: dict[int, str], key: list[dict]) -> dict:
    """``verdicts`` says good, bad or unsure for each item. Unsure counts against the cache."""
    bad = {n for n, verdict in verdicts.items() if verdict != "good"}
    of = defaultdict(list)
    for k in key:
        if k["id"] in verdicts:
            of[k["kind"]].append(k)
    model_wrong = {k["written_for"] for k in of["original"] if k["id"] in bad}
    failed = [k for k in of["hit"] if k["id"] in bad]
    model = [k for k in failed if k["written_for"] in model_wrong]
    cache = [k for k in failed if k["written_for"] not in model_wrong]
    caught = sum(k["id"] in bad for k in of["known bad"])
    hits = len(of["hit"])
    return {
        "hits judged": hits,
        "different replies among them": len({k["written_for"] for k in of["hit"]}),
        "wrong because of the cache": len(cache),
        "false hit rate": len(cache) / hits if hits else None,
        "false hit rate is below": highest_likely_rate(len(cache), hits) if hits else None,
        "wrong because the model's reply was wrong anyway": len(model),
        "known bad caught": caught,
        "known bad": len(of["known bad"]),
        "originals": len(of["original"]),
        "originals judged wrong": sum(k["id"] in bad for k in of["original"]),
        "unsure": sum(v == "unsure" for v in verdicts.values()),
        "cache mistakes": [k["id"] for k in cache],
        "model mistakes": [k["id"] for k in model],
    }


def agreement(one: dict[int, str], other: dict[int, str], key: list[dict]) -> dict:
    """How far two judges agree. It gives no false hit rate: the 100 items leave out the original
    questions, so a poor reply can't be told from a poor match."""
    both = sorted(one.keys() & other.keys())
    differ = [n for n in both if (one[n] == "good") != (other[n] == "good")]
    planted = [k["id"] for k in key if k["kind"] == "known bad" and k["id"] in both]
    return {
        "judged by both": len(both),
        "agreed": len(both) - len(differ),
        "differ": differ,
        "known bad": len(planted),
        "known bad caught by the first": sum(one[n] != "good" for n in planted),
        "known bad caught by the other": sum(other[n] != "good" for n in planted),
    }


def pairs() -> list[dict]:
    """The second test: both questions side by side with the reply, for every hit and known bad.

    In the first test one judge saw a saved reply with its own question and another saw it with
    ours, and they could disagree about the reply itself. Here one judge sees both. Pairs that
    share a reply stay together, so they are judged the same way.
    """
    items = {item["id"]: item for item in read(FOLDER / "items.jsonl")}
    found = [
        {
            "id": k["id"],
            "plan": items[k["id"]]["plan"],
            "reply": items[k["id"]]["reply"],
            "question_a": k["written_for"],
            "question_b": items[k["id"]]["question"],
        }
        for k in read(FOLDER / "key.jsonl")
        if k["kind"] != "original"
    ]
    return sorted(found, key=lambda p: (fingerprint([p["question_a"], p["plan"]]), p["id"]))


def score_pairs(verdicts: dict[int, str], key: list[dict]) -> dict:
    """``same``, ``worse`` or ``unsure``: does the reply serve question B worse than A?"""
    of = {kind: [k["id"] for k in key if k["kind"] == kind] for kind in ("hit", "known bad")}
    wrong = [n for n in of["hit"] if verdicts[n] != "same"]
    return {
        "hits judged": len(of["hit"]),
        "wrong because of the cache": len(wrong),
        "false hit rate": len(wrong) / len(of["hit"]),
        "false hit rate is below": highest_likely_rate(len(wrong), len(of["hit"])),
        "known bad caught": sum(verdicts[n] != "same" for n in of["known bad"]),
        "known bad": len(of["known bad"]),
        "cache mistakes": wrong,
    }


def make_page() -> Path:
    """A page for labelling by hand. It says nothing about which items are planted."""
    chosen = json.loads((FOLDER / "hundred.json").read_text())
    items = {item["id"]: item for item in read(FOLDER / "items.jsonl")}
    known = load_knowledge()
    lines = [line.strip("#- ").replace("**", "") for line in known.system.splitlines()]
    facts = [x for x in lines if x and (x in known.policies.replace("**", "") or ": $" in x)]
    page = (Path(__file__).parent / "label.html").read_text()
    for name, value in (
        ("/*ITEMS*/[]", [items[n] for n in chosen]),
        ("/*FACTS*/[]", facts),
        ('/*NAME*/""', fingerprint([items[n] for n in chosen])),
    ):
        page = page.replace(name, json.dumps(value).replace("</", "<\\/"))
    PAGE.parent.mkdir(exist_ok=True)
    PAGE.write_text(page)
    return PAGE


def read_labels(line: str) -> list[dict]:
    """The line the page gives at the end: "12g 45b 88u"."""
    words = {"g": "good", "b": "bad", "u": "unsure"}
    found = {int(part[:-1]): words[part[-1]] for part in line.split()}
    if found.keys() != set(json.loads((FOLDER / "hundred.json").read_text())):
        raise ValueError("These aren't answers to all the questions on the page")
    return [{"id": n, "verdict": verdict} for n, verdict in sorted(found.items())]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sheets", action="store_true", help="write the items and the key")
    parser.add_argument("--page", action="store_true", help="make the page for labelling by hand")
    parser.add_argument("--labels", help="the line that page gives at the end")
    parser.add_argument("--judges", type=int, default=6)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    if args.sheets:
        make_sheets(args.judges)
        return
    if args.page:
        print(f"Open {make_page().resolve()}")
        return
    if args.labels:
        write(FOLDER / "by-hand.jsonl", read_labels(args.labels))
    key = read(FOLDER / "key.jsonl")
    verdicts = {r["id"]: r["verdict"] for r in read(FOLDER / "verdicts.jsonl")}
    if verdicts.keys() != {k["id"] for k in key}:
        raise SystemExit("Every item needs exactly one verdict")
    found = {"judge": score(verdicts, key)}
    side_by_side = {r["id"]: r["verdict"] for r in read(FOLDER / "pair-verdicts.jsonl")}
    found["side by side"] = score_pairs(side_by_side, key)
    # The same 100 items, judged again by another model, and by a person if one has done it.
    for name in ("second-judge", "by-hand"):
        if (path := FOLDER / f"{name}.jsonl").exists():
            again = {r["id"]: r["verdict"] for r in read(path)}
            found[name] = agreement(verdicts, again, key)
    print(json.dumps(found, indent=2))
    if args.save:
        path = Path("results") / f"{date.today()}-judge.json"
        path.write_text(json.dumps(found, indent=2) + "\n")
        print(f"Saved to {path}")


if __name__ == "__main__":
    main()
