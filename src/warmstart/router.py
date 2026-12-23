"""Decide, before any cache is touched, whether a question is about one customer.

Such a question goes to the model with that customer's record, and its reply is never saved.
Every other question goes without the record, so its reply holds nobody's details.

The two mistakes are not equal. Calling a general question personal costs one model call.
Calling a personal question general risks an unhelpful reply. So anything unsure is personal.
People ask about their own things in endless ways, and these rules won't know them all. What
they miss, the model can still catch: see ``routed.py``.

Rules, not a model: they run in microseconds, on every question, and each decision has a reason
that can be read.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass
from functools import cache

from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank
from warmstart.store import Customer, load_store
from warmstart.traffic import Ask


@dataclass(frozen=True)
class Route:
    personal: bool
    reason: str


# What the store holds about one customer, in the words customers use for it.
THING = (
    r"(?:orders?|purchases?|deliver(?:y|ies)|packages?|parcels?|shipments?|box|stuff|items?|"
    r"refunds?|money|returns?|exchanges?|replacements?|payments?|charges?|account|address|email|"
    r"membership|card)"
)
OWN = r"(?:my|our|this|that|these|those|the|mine)"

IDENTIFIER = re.compile(r"\S+@\S+|\b[a-z]{2,3}-?\d{4,}\b|\d{5,}|\d{3}[-. ]\d{3,4}|\bmy name is\b")

PERSONAL = {
    "asks for past orders": (
        r"\bhistory\b"
        r"|\b(?:past|previous|last|recent|earlier) (?:orders?|purchases?)\b"
        r"|\bwhat (?:\w+ )?(?:have|did|had) i (?:\w+ )?(?:order|buy|bought|get|purchase|pa(?:y|id))"
        r"|\blast thing i\b|\bdid i (?:already |ever |even )?(?:order|buy|pay|get|choose|pick)"
    ),
    "asks where something is": (
        rf"\bwhere(?:s| is| are|'s)? (?:\w+ )?{OWN} (?:\w+ )?{THING}\b"
        rf"|\b(?:status|track|tracking|locate|whereabouts)\b.*\b{THING}\b"
        rf"|\b{THING}\b.*\b(?:status|whereabouts)\b|\btrack (?:it|this|them)\b"
        r"|\beta\b|\bout for delivery\b"
        r"|\b(?:any|no) (?:news|updates?|word|sign|progress)\b"
    ),
    "asks if or when something happened": (
        rf"\bwhen (?:will|is|does|should|can|do|are)\b.*\b(?:my|mine|it|they|i)\b.*"
        r"\b(?:arriv\w*|com(?:e|ing)|here|ship\w*|get|expect|land|back|deliver\w*|receive)\b"
        r"|\b(?:has|have|is|are|was|were|did|will)(?:nt|n't)? (?:you \w+ )?"
        rf"{OWN} (?:\w+ )?{THING}\b"
        r"|\b(?:yet|still waiting|still (?:not|no|hasn'?t|haven'?t|nothing))\b"
        r"|\bdid you (?:guys )?(?:get|receive|send|ship|process|charge)\b"
        r"|\bhave you (?:guys )?(?:got|received|sent|shipped|processed|charged|refunded)\b"
        r"|\bwhats happening|what's happening|\bwhats going on|what's going on"
    ),
    "talks about something that already happened to them": (
        r"\bdid\b(?! not)|\bwas i\b|\bwere you\b|\bhave i\b"
        r"|\b(?:ago|yesterday|last (?:week|month|night))\b"
        r"|\byou (?:guys )?(?:were|refunded|sent|texted|emailed|called|charged|billed|gave|took|"
        r"promised|told|said|owe)\b"
        r"|\b(?:i|we) (?:already |just )?(?:sent|posted|mailed|dropped|filed|paid|asked|emailed|"
        r"called|got less)\b"
        r"|\b(?:is|are) (?:it|that|this|they|he|she) (?:\w+ )?"
        r"(?:coming|lost|booked|here|ready|on its)"
        r"|\bnothing\b|\bnobody\b|\bholdup\b|\bhasn'?t moved\b"
    ),
    "asks us to look them up": (
        r"\b(?:can|could) you (?:see|check|tell me (?:if|when|where) (?:my|it|i)|look (?:it )?up)\b"
        r"|\b(?:left|balance|remaining) on my\b|\bowed\b|\bpending\b|\btwice\b|\bstatus\b"
        r"|\bwhere(?:'?s| is| are) (?:it|they|my)\b"
        rf"|\bwhen\b.*\b(?:my|the) (?:\w+ )?{THING}\b"
        r"|\bwhen am i\b"
    ),
    "asks what we hold on them": (
        r"\b(?:what|which|whats|what's)\b.*\b(?:address|email|phone|number|card|name|plan|tier)\b.*"
        r"\b(?:have|on file|my account|under|saved|use|registered)\b"
        r"|\bam i (?:\w+ )?(?:a |an |on |in |still |already )*(?:plus|standard|member|signed|"
        r"registered|subscribed|eligible)\b"
        r"|\b(?:on file|you have for me)\b"
    ),
}

# Things anyone can be told how to do, whoever's order it is.
HOW_TO = re.compile(
    r"\b(?:how (?:do|can|could|would|should|to|long|much|many)|can i|could i|may i|cancel\w*|"
    r"chang\w+|modif\w+|edit\w*|updat\w+|correct\w*|remov\w+|delet\w+|clos\w+|open\w*|add\w*|"
    r"report\w*|notif\w+|submit\w*|return\w*|exchang\w+|swap\w*|reset\w*|recover\w*|request\w*|"
    r"download\w*|invoice|bill|receipt|pay\w*|checkout|check ?out|register\w*|creat\w+|send\w*|"
    r"policy|policies|cost\w*|fees?|if i|what if|what happens|what do i do|now what|"
    r"broken|damaged|missing|incomplete|wrong|incorrect|faulty|defective)\b"
)
# An account or a card is left out: "someone hacked my account" has the same reply for everyone.
MINE = re.compile(
    r"\b(?:my|mine|our)\b.*\b(?:orders?|purchases?|deliver(?:y|ies)|packages?|parcels?|shipments?|"
    r"refunds?|money|returns?|exchanges?|replacements?|payments?|items?)\b"
    r"|\bi (?:just )?(?:ordered|bought|purchased)\b"
)

WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
# Words the rules turn on. A misspelling of one of these has to be read correctly.
KEY_WORDS = (
    "order orders purchase history status track tracking package parcel shipment delivery refund "
    "return replacement exchange account address arrive where when still email payment previous"
).split()
GLUED = re.compile(rf"\b(my|the|your)({'|'.join(KEY_WORDS)})\b")  # "myorder", "theorder"


@cache
def known_words() -> frozenset[str]:
    """English words this store's customers use, from its own text and the tuning questions."""
    asked = Counter(
        word
        for q in load_bank().questions
        if q.split == "tune"
        for word in set(WORD.findall(q.text.casefold().replace("’", "'")))
    )
    # Those questions hold typos too. A word that only turns up once or twice may be one.
    common = {word for word, times in asked.items() if times >= 3}
    return frozenset(common.union(WORD.findall(load_knowledge().system.casefold()), KEY_WORDS))


def tidy(text: str) -> str:
    """Lower case, one space between words, and the key words spelled right."""
    text = text.replace("’", "'").casefold()
    text = GLUED.sub(r"\1 \2", text)

    def fix(found: re.Match) -> str:
        word = found.group()
        if word in KEY_WORDS or len(word) < 4:
            return word
        close = difflib.get_close_matches(word, KEY_WORDS, n=1, cutoff=0.84)
        return close[0] if close and not real_word(word) else word

    return " ".join(WORD.sub(fix, text).split())


def real_word(word: str) -> bool:
    return word in known_words()


@cache
def my_product() -> re.Pattern:
    """ "my kettle", "my chairs": the last word of each product's name, one or several."""
    nouns = {p.name.split()[-1].casefold() for p in load_store().products.values()}
    return re.compile(rf"\bmy (?:\w+ )?(?:{'|'.join(sorted(nouns))})s?\b")


def names_customer(text: str, customer: Customer) -> bool:
    street = customer.address.split(",")[0]
    own = (customer.name, customer.email, street, customer.order.id)
    return any(re.search(rf"\b{re.escape(value.casefold())}\b", text) for value in own)


def route(ask: Ask) -> Route:
    text = tidy(ask.text)
    customer = next(c for c in load_store().customers if c.id == ask.customer_id)
    if IDENTIFIER.search(text) or names_customer(text, customer):
        # Even a general question: the reply could repeat the detail to the next customer.
        return Route(True, "holds a personal detail")
    for reason, pattern in PERSONAL.items():
        if re.search(pattern, text):
            return Route(True, reason)
    words = WORD.findall(text)
    if not words or sum(map(real_word, words)) / len(words) < 0.5:
        return Route(True, "unsure: can't read it")
    if (MINE.search(text) or my_product().search(text)) and not HOW_TO.search(text):
        return Route(True, "unsure: theirs, but not something we explain how to do")
    return Route(False, "general")
