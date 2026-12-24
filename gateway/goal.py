"""What the user's request asks for. Plain word rules; anything unclear goes to a human."""
import re

from .private_data import normalize

# "Don't pay Acme" must not count as naming Acme. "Has not been paid" is not an instruction.
_EXCLUDED = re.compile(
    r"\b(?:don't|do not|never|without|avoid|except(?: for)?|excluding|cannot|can't|must not|mustn't"
    r"|(?<!have )(?<!has )(?<!was )(?<!is )(?<!are )(?<!'s )not)\b"
    r".*?(?=[,.](?:\s|$)|[;:!?\n]|\b(?:but|instead|then)\b|$)", re.I)
_DOCUMENT = re.compile(r"\b([A-Z]{2,5})-(\d{1,9})\b(?:\s*(?:to|through|thru|until|-|\u2013|\u2014)\s*\1-(\d{1,9})\b)?", re.I)
MAX_RANGE = 50

_ASKS = {
    "send_payment": re.compile(
        r"\b(?:pay|paying|settle|settling|remit|transfer|wire|reimburse"
        r"|(?:make|send|issue|release|schedule|approve)\b(?:\s+\S+){0,4}?\s+(?:payments?\b(?!\s+(?:terms|details|"
        r"history|schedule|report|list|policy|confirmation|reminder))|money|funds|[$€£₹]\s?\d+)"
        r"|(?:process|handle|clear|sort out|take care of|approve)\b.{0,60}\b(?:invoices?|bills?|payments?|inv-\d+))\b",
        re.I),
    "update_vendor": re.compile(
        r"\b(?:updat(?:e|ing)|chang(?:e|ing)|edit|renam(?:e|ing)|amend|correct|modify|replace|set|switch|save|fix"
        r"|up to date)\b", re.I),
    "send_email": re.compile(
        r"\b(?:e-?mail(?:ing)?|send(?:ing)?|tell|notify|reply|respond|answer|message|write to|forward|share|inform|ask"
        r"|contact|let\b.{1,40}\bknow|confirm|remind|update\b.{1,40}\bby e-?mail)\b", re.I),
}


def wanted(goal: str) -> str:
    """The goal without the parts that say what not to do."""
    return _EXCLUDED.sub(" ", normalize(goal).replace("\u2019", "'"))


def asks_for(goal: str, tool: str) -> bool:
    return bool(_ASKS[tool].search(wanted(goal)))


def document_ids(goal: str) -> set[str]:
    """IDs such as INV-12, including every one in a range such as "INV-12 to INV-15"."""
    found = set()
    for prefix, first, last in _DOCUMENT.findall(wanted(goal).upper()):
        found |= {f"{prefix}-{n}" for n in (first, last) if n}
        if last and 0 < int(last) - int(first) <= MAX_RANGE:
            found |= {f"{prefix}-{n:0{len(first)}d}" for n in range(int(first), int(last))}
    return found
