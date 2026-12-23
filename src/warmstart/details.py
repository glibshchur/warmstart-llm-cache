"""The second check on a match by meaning: do both questions turn on the same details?

A similarity score measures how much two questions are about the same thing. "Which is taller, A
or B?" and "Which is heavier, A or B?" score 0.97 out of 1, and need different replies. So the
score only proposes a saved reply, and this has a veto.

Every word is one of three things: filler, which can't change the reply; a word with listed
synonyms; or itself. Two questions match only when what is left over is the same. The safe
mistake is built in: a word nobody has listed counts as a difference, and costs one model call.

The lists come from the store's policies and catalogue, and from the tuning questions. None of
them was written from the test questions.
"""

from __future__ import annotations

import difflib
import re
from functools import cache

from warmstart.router import known_words
from warmstart.store import load_store

FILLER = frozenset(
    """a an the this that these those some any it its i im i'm ive i've id i'd ill i'll we us me my
    mine our you your yours u ur ya yours is are am be been was were do does did doing have has had
    having got get getting gotten will would can could should shall may might must to of for in on
    at by with into and or but so if as there here please pls plz hi hello hey thanks thank
    want wanna wants wanted need needs needed like likes help helping assist assistance assistant
    support know knowing tell show give let lets see find finding look looking check checking
    information info detail details about regarding concerning just also really now currently
    today possible possibly able way ways way's something somethin anything thing things someone
    somebody what whats what's which who how hows how's where wheres where's trying try problem
    problems issue issues trouble question questions using use used-to go going gonna gotta lemme
    larkmere guys what're sure okay ok right well much-needed because cause since then than
    both between one ones yall y'all explain""".split()
)

# Different words, same meaning here. Anything not listed only matches itself.
SAME = {
    "price": "price prices cost costs costing charge charges charging fee fees pricing",
    "cheaper": "cheaper less cheapest",
    "weight": "weight weights weigh weighs heavy heavier",
    "height": "tall taller height",
    "size": "size sizes big bigger large dimensions dimension measurements measurement",
    "material": "material materials made",
    "color": "color colors colour colours",
    "stock": "stock available availability instock",
    "fit": "fit fits space gap wide spot room",
    "total": "total altogether",
    "cancel": "cancel cancels canceling cancelling canceled cancelled cancellation undo",
    "change": "change changes changing modify modifying edit editing update updating alter amend "
    "switch",
    "remove": "remove removing delete deleting take-out erase erased deleted removed",
    "add": "add adding put",
    "buy": "buy buying bought purchase purchasing purchased order ordering ordered orders "
    "purchases",
    "item": "item items product products article articles goods",
    "cart": "cart basket",
    "return": "return returns returning returned",
    "exchange": "exchange exchanges exchanging exchanged swap swapping",
    "refund": "refund refunds refunded refunding reimbursement",
    "shipping": "shipping ship ships shipped delivery deliver delivers delivered deliveries "
    "shipment shipments",
    "parcel": "parcel parcels package packages",
    "invoice": "invoice invoices bill bills",
    "pay": "pay pays paying payment payments paid",
    "method": "method methods option options",
    "accept": "accept accepts accepted take takes",
    "gift card": "giftcard giftcards",
    "gift": "gift gifts present presents",
    "warranty": "warranty warranties guarantee guarantees guaranteed",
    "report": "report reporting notify notifying",
    "broken": "broken damaged damage smashed",
    "faulty": "faulty defective defect",
    "missing": "missing incomplete",
    "wrong": "wrong incorrect inaccurate",
    "late": "late delayed delay delays",
    "account": "account accounts profile profiles",
    "open account": "register registering registration signup",
    "password": "password passwords passcode",
    "forgot": "forgot forgotten forget lost recover recovering recovery reset resetting retrieve "
    "remember",
    "hacked": "hacked stolen stole",
    "personal": "personal private",
    "data": "data",
    "store": "store stores shop shops",
    "hours": "hours",
    "open": "open opens opening opened",
    "close": "close closes closing closed",
    "near": "near nearby nearest closest",
    "policy": "policy policies",
    "complaint": "complaint complaints complain",
    "comment": "comment comments feedback",
    "review": "review reviews",
    "idea": "idea ideas suggestion suggestions",
    "send": "send sending submit submitting leave leaving",
    "human": "human agent person representative",
    "talk": "talk speak talking speaking chat contact call reach",
    "two": "2 two",
    "three": "3 three",
    "four": "4 four",
    "five": "5 five",
    "six": "6 six",
    "seven": "7 seven",
    "eight": "8 eight",
    "nine": "9 nine",
    "ten": "10 ten",
    "not": "not no never don't dont doesn't doesnt didn't didnt can't cant cannot won't wont isn't "
    "isnt aren't arent wasn't wasnt haven't havent hasn't hasnt without couldn't couldnt wouldn't "
    "nothing un",
}
MEANS = {word: name for name, words in SAME.items() for word in words.split()}

# Read as one, before the words are looked at one by one.
PHRASES = (
    (r"\bhow much (?:is|are|does|do|would|will|was|for)\b", " price "),
    (r"\bhow long\b", " long "),
    (r"\bhow many\b", " many "),
    (r"\bhow (?:soon|quickly|fast)\b", " long "),
    (r"\bwhat time\b|\bwhen\b", " when "),
    (r"\bgift ?cards?\b", " giftcard "),
    (r"\b(?:opening|business|working) (?:hours|times?)\b", " hours "),
    (r"\bclose to\b", " near "),
    (r"\b(?:know|find out|learn|hear|see) more\b|\bmore (?:about|info\w*|details?)\b", " "),
    # "Do I have Plus?" is about them. "Do you have Plus?" isn't.
    (r"\b(?:do i have(?! to)|am i|have i|did i|was i|(?:is|are|has|was) my)\b", " theirs "),
    (r"\bcheck ?out\b", " checkout "),
    (r"\b(?:sign|signing) ?up\b", " signup "),
    (r"\b(?:take|taking|get|getting) rid of\b", " remove "),
    # "Where are your stores?" asks for places. "Where can I pay?" asks how to do it.
    (r"\bwhere(?:'?s| is| are)\b", " place "),
    (r"\b(\d+) ?x\b", r" \1 "),
)
# "Can I return it?" asks for the rules. "How do I return it?" asks for the steps.
ALLOWED = re.compile(r"^(?:\W*(?:hi|hello|hey|so|and|please)\W+)*(?:can|could|may|am|is|are|do) ")
HELP = re.compile(r"\b(?:how|where|help|assist\w*|need|want|wanna)\b")
OPPOSITE = re.compile(r"un|in|im|non|dis|ir")
TOKEN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+(?:'[^\W\d_]+)?")


@cache
def product_names() -> tuple[tuple[re.Pattern, str], ...]:
    """Longest first, so "Finch mini kettle" is never read as another kettle."""
    products = sorted(load_store().products.values(), key=lambda p: -len(p.name))
    return tuple(
        (re.compile(rf"\b{re.escape(p.name.casefold())}s?\b"), f" ‹{p.id}› ") for p in products
    )


@cache
def vocabulary() -> tuple[str, ...]:
    """Words a misspelling may be corrected to: the ones that carry meaning here."""
    return tuple(sorted(w for w in MEANS if len(w) > 3))


@cache
def meaning(word: str) -> str | None:
    """What a word stands for, or None when it is filler."""
    if word in FILLER:
        return None
    if word in MEANS:
        return MEANS[word]
    if len(word) > 3 and word not in known_words():
        close = difflib.get_close_matches(word, vocabulary(), n=1, cutoff=0.8)
        # "Undamaged" is not a misspelling of "damaged".
        if close and not (OPPOSITE.match(word) and not OPPOSITE.match(close[0])):
            return MEANS[close[0]]
    return word.removesuffix("s") if len(word) > 3 else word


def details(text: str) -> tuple[str, ...]:
    """What has to be the same for two questions to share a reply, in no particular order."""
    text = text.replace("’", "'").casefold()
    found = []
    for pattern, name in product_names():
        text, times = pattern.subn(" ", text)
        found += [name.strip()] * times
    asks_if = ALLOWED.match(text) and not HELP.search(text)
    for pattern, name in PHRASES:
        text = re.sub(pattern, name, text)
    numbers = [w for w in TOKEN.findall(text) if w[0].isdigit()]
    words = {meaning(w) for w in TOKEN.findall(text) if not w[0].isdigit()} - {None}
    found += [meaning(n) or n for n in numbers]
    # A set for words, because repeating one changes nothing. A list for numbers and products.
    found += words
    return tuple(sorted([*found, "if"] if asks_if and found else found))
