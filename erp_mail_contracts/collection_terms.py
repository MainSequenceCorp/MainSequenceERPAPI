"""Conservative source checks shared by mail import and original-document review."""

import re
import unicodedata

from .owners.finance.schemas import CollectionMethod

# Require an instruction or a labelled method. A logo, IBAN, receipt, due date,
# saved card or generic menu of accepted methods does not establish a term.
_LABEL = r"(?:payment method|collection method|payment terms|zahlungsart|zahlungsweise)\s*[:\-]?\s*"
_PAY = rf"(?:{_LABEL}|(?:please )?pay (?:by|via|in|with)\s+)"
_CARD = r"(?:(?:credit|debit) )?card"
_TERMS = {
    "automatic_charge": (
        r"(?:will|shall) (?:be automatically|automatically be) (?:charged|debited|collected)",
        r"(?:will|shall) be (?:charged|debited|collected) automatically",
        rf"will be charged to (?:your|the) (?:{_CARD}|payment method)(?: on file)?",
        r"we (?:will|shall) automatically (?:charge|debit|collect)",
        rf"(?:your|the) (?:{_CARD}|payment method)(?: on file)? will be charged",
        rf"{_LABEL}(?:automatic (?:charge|payment|collection)|autopay)",
        r"wird (?:von [^.!?]{1,60} )?automatisch (?:abgebucht|eingezogen|belastet)",
    ),
    "direct_debit": (
        rf"(?:{_PAY}|will be (?:collected|debited|paid) (?:by|via) )(?:sepa[ -])?(?:direct debit|lastschrift)",
        r"per (?:sepa[ -])?lastschrift(?:verfahren)? (?:eingezogen|abgebucht)",
    ),
    "bank_transfer": (
        rf"{_PAY}(?:bank transfer|wire transfer|überweisung)",
        r"(?:please transfer|bitte überweisen sie) (?:the |den )?(?:amount|balance|betrag|rechnungsbetrag)",
    ),
    "card": (rf"{_PAY}(?:{_CARD}|kreditkarte)",),
    "cash": (rf"{_PAY}(?:cash|barzahlung)",),
}
_UNCERTAIN = re.compile(
    r"\b(?:not|never|no longer|unless|if|can|may|might|could|optional|alternatively|or|nicht|oder|falls)\b"
)


def normalize_terms(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def collection_method(text: str) -> CollectionMethod | None:
    """Return one explicit instruction. Conflicting and conditional terms stay unknown."""
    found = set()
    for sentence in re.split(r"[.!?;\n]+", text):
        sentence = normalize_terms(sentence)
        for method, patterns in _TERMS.items():
            if any(re.search(rf"\b(?:{pattern})\b", sentence) for pattern in patterns):
                if _UNCERTAIN.search(sentence):
                    return None
                found.add(method)
    return found.pop() if len(found) == 1 else None
