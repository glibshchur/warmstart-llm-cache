"""May a reply to this question be saved for other customers?

The router asks "does this look personal?" and lets everything else through. People ask about
their own orders in endless ways, so it misses some, and a missed one is reused for the next
customer. This asks the opposite: "are we sure it is general?" Anything else gets a fresh reply.

What tells them apart is the form more than the topic. A general question asks for a rule or a
way to do something: "how do I", "do you", "what does it cost". A personal one asks how
something stands: "is my", "has it been", "do I already have".

The two mistakes are far apart in price. Holding back a general question costs one model call,
about $0.0003 with the prefix cache on. Sharing a personal one sends a customer the wrong reply.

It only decides what is saved and reused. What the model is told stays the router's decision.
"""

from __future__ import annotations

import re
from functools import cache

from warmstart.details import FILLER, MEANS, details
from warmstart.router import WORD, known_words, tidy

THING = (
    r"(?:orders?|purchases?|deliver(?:y|ies)|packages?|parcels?|shipments?|box(?:es)?|stuff|"
    r"items?|things?|refunds?|money|returns?|exchanges?|swaps?|replacements?|payments?|charges?|"
    r"claims?|account|membership|points|address|email|pickup|plus)"
)

# Asks how something stands. Only this customer's record can say.
STATE = (
    # "is my", "was the refund", "has it", "are mine"
    r"\b(?:is|are|was|were|has|have|had|did|does|will)(?:n'?t)? "
    rf"(?:my|mine|our|ours|it|that|this|they|he|she|(?:the|that|this) (?:\w+ )?{THING})\b",
    # "do I have", "do I already have", "am I", "have I"; not "do I have to"
    r"\bdo (?:i|we) (?:\w+ )?(?:have|owe)\b(?! to\b)|\b(?:am|have|did|was|had) (?:i|we)\b",
    r"\b(?:been|gone|went|sent|dispatched|arrived|landed|processed|approved)\b",
    r"\b(?:still|yet|already|ready|waiting|no show|turned up|showed up|status|eta)\b",
    # "you have sent it", "do you have my return"; not "do you have a store in Austin"
    r"(?<!\bdo )\b(?:you|you've|u) (?:guys )?"
    r"(?:have|had|sent|took|charged|said|told|promised|owe)\b"
    r"|\byou (?:guys )?(?:have|got) (?:\w+ )?(?:my|our|me|us)\b",
    # "order update pls", not "update my address"
    r"\b(?:news|progress)\b|\bupdates?\b(?! (?:my|our|the|an?|ur|your)\b)",
    # What we hold on them: "is there a return open on my account?"
    r"\b(?:is|are) there\b.*\bmy\b"
    r"|\b(?:on|in|under|against) (?:my|our) (?:account|card|name|profile|order|balance)\b",
)
IS_STATE = re.compile("|".join(STATE))

# Asks for a rule, a fact or a way to do something.
GENERAL = re.compile(
    r"\bhow\b|\b(?:can|could|may|should|would|must) (?:i|we|you|u|ya|it|one|someone|plus|the)\b"
    r"|\b(?:do|does|would|will) (?:you|u|ya|plus|the|your|ur|returns?|shipping|gift)\b"
    r"|\bdo (?:i|we) (?:have to|need|get|pay|lose)\b"
    r"|\b(?:what|which|whats|what's|where|when)\b"
    r"|\b(?:is|are) (?:there|the|your|ur|gift|it possible)\b"
    r"|\bif (?:i|we)\b|\b(?:policy|hours|window|possible)\b"
)
# Steps that are the same for everyone, by the names `details` gives them.
STEPS = frozenset(
    "cancel change remove add return exchange report broken faulty missing wrong late warranty "
    "password forgot hacked invoice policy complaint open close near hours personal method".split()
)

# The customer is in the question: their things, or what they did or got.
THEIRS = re.compile(
    r"\b(?:my|mine|our|ours|me|us|i|we|i'm|im|i've|ive|we've|weve|i'd|id|i'll)\b"
    rf"|\b(?:the|that|this|those|these) (?:\S+ ){{0,2}}?{THING}\b"
)
# "Can I pay by card?" says "I" and means anyone. So these are taken out before looking.
ANYONE = re.compile(
    r"\b(?:can|could|may|do|should|would|must|shall|if) (?:i|we)\b"
    r"|\b(?:i|we) (?:want|wanna|need|would like|have|got|gotta|like|wish|try|am trying)(?: to)?\b"
    r"(?! (?:my|mine|our))|\b(?:i'd|id|we'd) like\b"
    r"|\b(?:tell|help|assist|show|give|let|advise|inform|teach|guide) (?:me|us)\b"
)
# Something happened to them, which may matter to the reply.
HAPPENED = re.compile(
    r"\b(?:arriv\w*|came|come|coming|comes|here|show(?:ed|s|ing)?|wait|happen\w*|going on|"
    r"track\w*|locat\w*|through|received?|shipped|delivered|charged|billed|refunded|credited|"
    r"paid|owe\w*|due|expected|supposed|when)\b"
)


@cache
def understood(word: str) -> bool:
    return word in FILLER or word in MEANS or word in known_words()


def may_share(text: str) -> bool:
    words = tidy(text)
    if not all(map(understood, WORD.findall(words))):
        return False  # perhaps the word that matters is the one we can't read
    if IS_STATE.search(words):
        return False
    steps = STEPS.intersection(details(text))
    if THEIRS.search(ANYONE.sub(" ", words)):
        return bool(steps) and not HAPPENED.search(words)
    return bool(steps) or GENERAL.search(words) is not None
