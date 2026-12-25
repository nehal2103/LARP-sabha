"""Finds and redacts private data in text.

This is pattern matching, so encoded or reworded data can get past it.
"""
import re
import unicodedata

BULK_EMAILS = 5  # this many different addresses counts as a contact list

INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]")
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
DIGIT_RUN = re.compile(r"\d(?:[ -]?\d){12,}")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{1,4}){3,8}\b", re.I)
BARE_ACCOUNT = re.compile(
    r"(?<![A-Za-z0-9$€£₹.])(?<!INV-)(?<!PO-)[A-Za-z]{0,4}\d{8,17}(?![A-Za-z0-9]|\.\d{2}\b)")
NAMED_ACCOUNT = re.compile(
    r"\b(?:account|acct|a/c|iban|sort code|routing)\b(?:[ \t]*(?:number|no\b\.?|is\b|to\b|[#:=-]))*[ \t]*"
    r"((?:[A-Z]{1,4}[ -]?)?\d(?:[ -]?\d){5,16}(?![A-Za-z0-9])|(?=[A-Z]*\d)[A-Z0-9]{6,34}\b)", re.I)
ID_NUMBERS = [
    re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d\d-(?!0000)\d{4}(?![\w-])"),  # US social security
    re.compile(r"\b[A-Z]{2} ?\d\d ?\d\d ?\d\d ?[A-D]\b"),  # UK national insurance
    re.compile(r"\b(?:ssn|social security|national insurance|passport)\b(?:[ \t]*(?:number|no\b\.?|is\b|[#:=]))*[ \t]*"
               r"((?=[A-Z]*\d)[A-Z0-9]{6,12}\b|\d(?:[ -]?\d){6,9}\b)", re.I),
]
DATE = re.compile(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])")
SALARY_WORD = re.compile(
    r"\b(?:salar(?:y|ies)|wages?|payslips?|payroll|compensation|(?:base|gross|net|annual|take-home) pay)\b", re.I)
MONEY = re.compile(
    r"[$€£₹]\s?\d[\d,]*(?:\.\d+)?k?\b|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b"
    r"|\b(?!20[0-3]\d\b)\d{4,}(?:\.\d+)?\b|\b\d+(?:\.\d+)?k\b", re.I)
SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(?:sk-[\w-]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}|gh[pousr]_\w{20,}|github_pat_\w{20,}"
               r"|AIza[\w-]{30,}|xox[a-z]-[\w-]{10,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)"),
    re.compile(r"\b(?:api[ _-]?key|secret(?:[ _-]?key)?|password|passwd|access[ _-]?token)[ \t]*"
               r"(?:[:=][ \t]*(?!\[(?:redacted|hidden) )\S{6,}|is[ \t]+(?=\S*\d)\S{6,})", re.I),
]


def normalize(text: str) -> str:
    """Undo look-alike characters and hidden ones that could split a number."""
    return INVISIBLE.sub("", unicodedata.normalize("NFKC", text))


def luhn(digits: str) -> bool:
    total = 0
    for i, char in enumerate(reversed(digits)):
        n = int(char) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _cards(text: str):
    for run in DIGIT_RUN.finditer(text):
        groups = list(re.finditer(r"\d+", run.group()))
        # Try each stretch of groups, so a trailing security code can't hide a card.
        for i, first in enumerate(groups):
            digits = ""
            for last in groups[i:]:
                digits += last.group()
                if len(digits) > 19:
                    break
                if len(digits) >= 13 and luhn(digits):
                    yield run.start() + first.start(), run.start() + last.end()


def _ibans(text: str):
    for match in IBAN.finditer(text):
        # The pattern can swallow the next words, so try shorter endings too.
        ends = [m.end() for m in re.finditer(r"\S+", match.group())]
        for end in reversed(ends):
            iban = match.group()[:end].replace(" ", "").upper()
            if 15 <= len(iban) <= 34 and iban.isascii():
                if int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1:
                    yield match.start(), match.start() + end
                    break


def _salaries(text: str):
    in_table, start = False, 0
    for line in text.splitlines(keepends=True):
        words = list(SALARY_WORD.finditer(line))
        if not line.strip():
            in_table = False
        elif words and re.search(r"[,;\t|]", line) and not MONEY.search(line):
            in_table = True  # a header row, so amounts in the rows below are salaries
        for amount in MONEY.finditer(line):
            if in_table or any(w.start() - 60 <= amount.start() <= w.end() + 60 for w in words):
                yield start + amount.start(), start + amount.end()
        start += len(line)


def find(text: str) -> list[tuple[int, int, str]]:
    """Return (start, end, kind) for private data in already normalized text."""
    found = [(m.start(), m.end(), "secret") for pattern in SECRETS for m in pattern.finditer(text)]
    found += [(a, b, "card number") for a, b in _cards(text)]
    found += [(a, b, "bank account") for a, b in _ibans(text)]
    found += [(m.start(1), m.end(1), "bank account") for m in NAMED_ACCOUNT.finditer(text)]
    found += [(m.start(m.lastindex or 0), m.end(), "ID number") for p in ID_NUMBERS for m in p.finditer(text)]
    found += [(m.start(), m.end(), "bank account") for m in BARE_ACCOUNT.finditer(text)
              if not DATE.fullmatch(m.group())]
    found += [(a, b, "salary") for a, b in _salaries(text)]
    emails = list(EMAIL.finditer(text))
    if len({m.group().lower() for m in emails}) >= BULK_EMAILS:
        found += [(m.start(), m.end(), "email address") for m in emails]
    return found


def _replace(text: str, label) -> str:
    clean = normalize(text)
    merged: list[list] = []
    for start, end, kind in sorted(find(clean), key=lambda f: (f[0], -f[1])):
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end, kind])
    if not merged:
        return text
    for start, end, kind in reversed(merged):
        clean = clean[:start] + label(kind, clean[start:end]) + clean[end:]
    return clean


def redact(text: str) -> str:
    """Remove private data before text is sent. Text without any is returned unchanged."""
    return _replace(text, lambda kind, _: f"[redacted {kind}]")


def hide(text: str) -> str:
    """Cover private data on screens and in logs. The label differs from redact(), so an
    original still looks different from its cleaned version."""
    return _replace(text, lambda kind, value: "..." + re.sub(r"[ -]", "", value)[-4:] if kind == "bank account"
                    else f"[hidden {kind}]")
