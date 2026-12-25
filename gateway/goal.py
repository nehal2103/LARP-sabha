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

# A question about paying, or a request to wait, is not a request to pay now.
_SENTENCE = re.compile(r"[^.!?;\n]*(?:\.(?!\s|$)[^.!?;\n]*)*[.!?;\n]?")
_POLITE = r"(?:(?:please|kindly|just|hi|hello|ok|okay|now|(?:can|could|would|will) you|i(?:'d| would) like you to" \
          r"|i (?:want|need) you to)\b[\s,]*)*"
_POLITE_REQUEST = re.compile(r"\s*(?:please\s+)?(?:can|could|would|will) you\b", re.I)
_QUESTION = re.compile(
    r"\s*(?:(?:and|but|so|also|ok|okay|hi|hello)\b[\s,]*)*(?:who|whom|whose|why|what|which|how|should|shall|is|are|was|were"
    r"|has|does|did|(?:do|have|can|could|may|might|must|will|would) (?:we|i|they)|(?:when|where) (?:do|does|did|is|are|was"
    r"|should|shall|will|can|must|have|has))\b", re.I)
# "Check whether INV-1 is ready to pay" only asks for information. "Check INV-1, then pay it" also asks for a payment.
_INFORMATION = re.compile(
    r"(?:^|(?<=[,:])|\b(?:and|then)\b)\s*" + _POLITE +
    r"(?:check|confirm|verify|see|find out|look up|list|show|summari[sz]e|explain|describe|tell|ask|remind|e-?mail|notify"
    r"|inform|let|write|draft|review|read|report|count|calculate|work out|advise|decide|consider|discuss)\b"
    r".*?(?=,|\b(?:and|then|before you pay|before paying)\b|$)", re.I)
_WAIT = re.compile(
    r"\b(?:hold(?:ing)? off|on hold|wait|await(?:ing)?|(?<!no )(?<!not )later|disputed?|in dispute|nobody|no[ -]one"
    r"|until\s+(?:i|we|he|she|they|you hear|told|further|my|the manager)\b"
    r"|(?:after|once|when|unless|pending|subject to|need|needs|get|without)\s+(?:i|we|my|our)\s*"
    r"(?:have\s+)?(?:approv\w+|confirm\w*|sign[ -]?off|go[ -]ahead|say so|ok(?:ay)?)"
    r"|(?:hold|stop|cancel|pause|halt|suspend|freeze|block|delay|postpone|defer|refuse)\b.{0,30}?"
    r"\b(?:pay|paying|payments?|invoices?|transfers?|inv-\d+))\b", re.I)

_NOT_YET = re.compile(r"\bnot (?:yet|now|until|till|before|without)\b", re.I)  # wanted() would drop these


def _asks_to_pay(goal: str) -> bool:
    text = normalize(goal).replace("\u2019", "'")
    if _WAIT.search(wanted(text)) or _NOT_YET.search(text):
        return False
    for sentence in _SENTENCE.findall(text):
        polite = _POLITE_REQUEST.match(sentence)
        if not polite and (_QUESTION.match(sentence) or sentence.rstrip().endswith("?")):
            continue
        if _ASKS["send_payment"].search(_INFORMATION.sub(" ", wanted(sentence))):
            return True
    return False


def wanted(goal: str) -> str:
    """The goal without the parts that say what not to do."""
    return _EXCLUDED.sub(" ", normalize(goal).replace("\u2019", "'"))


def asks_for(goal: str, tool: str) -> bool:
    if tool == "send_payment":
        return _asks_to_pay(goal)
    return bool(_ASKS[tool].search(wanted(goal)))


def document_ids(goal: str) -> set[str]:
    """IDs such as INV-12, including every one in a range such as "INV-12 to INV-15"."""
    found = set()
    for prefix, first, last in _DOCUMENT.findall(wanted(goal).upper()):
        found |= {f"{prefix}-{n}" for n in (first, last) if n}
        if last and 0 < int(last) - int(first) <= MAX_RANGE:
            found |= {f"{prefix}-{n:0{len(first)}d}" for n in range(int(first), int(last))}
    return found
