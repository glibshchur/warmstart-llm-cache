"""Shadow mode on the recorded questions: ``make shadow``. No key, no cost. Needs Redis.

Every question gets its fresh reply, and the cache only notes what it would have reused. The same
questions then go through the live cache, to check that shadow mode predicted it exactly.

It leaves a sheet for a person: each case once, with both replies and an empty ``verdict``. Write
"right" or "wrong" in each, then ``make shadow-score`` says whether reuse is ready.
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import date
from pathlib import Path
from uuid import uuid4

from warmstart.baseline import RECORDINGS
from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.fakes import NoCache
from warmstart.key import normalize, versions_of
from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import highest_likely_rate, judge, replay, summarize
from warmstart.routed import RoutedCache
from warmstart.run_layers import clean_up
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.shadow import FileLog, Shadow
from warmstart.traffic import make_traffic

FOLDER = Path(".shadow")  # not committed: with real traffic it holds customers' questions
MOST = 800  # allows 3 mistakes and still shows, with 95% confidence, that under 1% are wrong
LIMIT = 0.01


def sheet(entries: list[dict], most: int = MOST) -> list[dict]:
    """Each case once, in random order. The same mistake fifty times is one piece of evidence."""
    cases = {
        (normalize(e["asked"]), normalize(e["written_for"]), e["tier"], e["needed_record"]): e
        for e in entries
    }
    # A reply that needed a record is the likeliest to be wrong, so none of those is left out.
    first = [e for e in cases.values() if e["needed_record"]]
    rest = [e for e in cases.values() if not e["needed_record"]]
    random.Random(1).shuffle(rest)
    return [e | {"verdict": ""} for e in (first + rest)[: max(most, len(first))]]


def score(lines: list[dict]) -> dict:
    verdicts = [line["verdict"].strip().lower() for line in lines]
    if odd := set(verdicts) - {"right", "wrong", ""}:
        raise ValueError(f'A verdict is "right", "wrong" or empty, not {sorted(odd)}')
    read = sum(v != "" for v in verdicts)
    wrong, personal = verdicts.count("wrong"), sum(line["needed_record"] for line in lines)
    below = highest_likely_rate(wrong, read) if read else 1.0
    return {
        "cases": len(lines),
        "read": read,
        "wrong": wrong,
        "needed a record": personal,
        "wrong rate below": below,
        "ready": read == len(lines) and personal == 0 and below < LIMIT,
    }


def print_score() -> None:
    found = score([json.loads(x) for x in (FOLDER / "sheet.jsonl").read_text().splitlines()])
    print(f"{found['read']} of {found['cases']} cases read, {found['wrong']} wrong.")
    print(f"{found['needed a record']} needed a customer's record. The limit is none.")
    print(f"With 95% confidence, under {found['wrong rate below']:.1%} of cases are wrong.")
    print("READY: reuse can be switched on." if found["ready"] else "NOT READY: keep it in shadow.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    parser.add_argument("--score", action="store_true", help="count the verdicts on the sheet")
    args = parser.parse_args()
    if args.score:
        print_score()
        return
    settings, redis = Settings(), connect()
    redis.ping()
    now, space = versions_of(settings, load_knowledge()), f"run-{uuid4().hex}"
    path = RECORDINGS / "prefix-main-explicit.jsonl"
    recording = Recording(path, settings, prefix_cache="explicit")
    embed, stream = Embedder(), make_traffic(1000)

    def layers(part: str) -> Layers:
        name = f"{space}:{part}"
        first = ExactCache(redis, lambda: now, namespace=name)
        return Layers(first, SemanticCache(redis, lambda: now, embed, namespace=name))

    entries: list[dict] = []
    # A replay sends 1,000 questions at once, not one every 6.5 seconds, so it gets more room.
    shadow = Shadow(layers("shadow"), entries.append, room=len(stream))
    try:
        fresh = replay(stream, shadow, RecordedModel(recording))
        shadow.close()
        live = replay(stream, RoutedCache(layers("live")), RecordedModel(recording))
    finally:
        shadow.close()
        clean_up(redis, space)
    plain = summarize(replay(stream, NoCache(), RecordedModel(recording)))
    now_waits, then_waits = summarize(fresh), summarize(live)

    predicted = {e["id"]: (e["saved_id"], e["layer"]) for e in entries}
    reused = {n: (r.saved_from, r.layer) for n, r in enumerate(live) if r.layer}
    by_key = [
        judge(load_bank(), stream[e["saved_id"]], stream[e["id"]], saw_record=False)
        for e in entries
    ]
    lines = sheet(entries)
    (FOLDER / "log.jsonl").unlink(missing_ok=True)
    log = FileLog(FOLDER / "log.jsonl")
    for entry in entries:
        log(entry)
    write = FileLog(FOLDER / "sheet.new")
    for line in lines:
        write(line)
    (FOLDER / "sheet.new").replace(FOLDER / "sheet.jsonl")

    result = {
        "recording": path.name,
        "questions": shadow.answered,
        "customers given a saved reply": sum(r.layer is not None for r in fresh),
        "allowed to be shared": shadow.shareable,
        "would have been reused": shadow.would_reuse,
        "by layer": then_waits.hits_by_layer,
        "different cases": len(lines),
        "needed a record": shadow.needed_record,
        "wrong by our answer key": sum(v != "right" for v in by_key),
        "skipped": shadow.skipped,
        "failures": shadow.failures,
        "same as the live cache": predicted == reused,
        "p50_ms": {"no shadow": plain.p50_ms, "shadow": now_waits.p50_ms},
        "p95_ms": {"no shadow": plain.p95_ms, "shadow": now_waits.p95_ms},
    }
    for name, value in result.items():
        print(f"{name}: {value}")
    print(f"\nTo compare by hand: {FOLDER / 'sheet.jsonl'}, then `make shadow-score`")
    if args.save:
        target = Path("results") / f"{date.today()}-shadow.json"
        target.write_text(json.dumps(result, indent=2) + "\n")
        print(f"Saved to {target}")


if __name__ == "__main__":
    main()
