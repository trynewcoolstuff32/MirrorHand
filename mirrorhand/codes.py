# SPDX-License-Identifier: FSL-1.1-MIT
"""Finds the one-time code in a message, so that a person can copy it with one click. Never for an AI: see notices.Notice.for_ai().

    find("Your code is 482 913. Valid for 10 minutes.")  # "482913"

The hard part is not to find digits, but not to find the wrong ones: an amount, an order number or a phone number. So digits count only if a word
such as «code» stands near them, and mostly not if a word such as «order» stands right before them. In case of doubt it finds nothing: nobody
misses a button that is not there, but an account number in the clipboard is a trap.

After otp.py of https://github.com/312arjun/iphone-companion, Copyright (c) 2026 Arjun, MIT License. See THIRD_PARTY.md
"""

import re
from itertools import islice

FAR = 44  # characters between the digits and a word that speaks of them; more would be another sentence
MANY, LONG = 100, 40  # so many numbers of a text are looked at, or a stranger could keep the program busy with one message; no word is longer
BEFORE = 16  # characters before the digits in which a word says that they are something else
SURE, LIKELY = 100, 45  # what the two kinds of words weigh; each character between them and the digits takes one away

# On their own they mean: the number next to me is a code to sign in.
_SURE = re.compile(
    r"\bo\.?t\.?p\b|\b2fa\b|\bmfa\b|passcode|two[- ]factor"
    r"|\b(?:one[- ]?time|verification|verify|security|access|log[- ]?in|sign[- ]?in|auth(?:entication|orization)?|confirmation|activation)"
    r"[ -](?:code|password|pin)\b"
    r"|(?-i:\b[mi]?TAN\b)|(?:best[äa]tigungs|verifi(?:zierungs|kations)|sicherheits|einmal|zugangs|zugriffs|anmelde|login|aktivierungs|freigabe"
    r"|freischalt|prüf|authentifizierungs|identifikations|sms)[- ]?(?:code|passwort|kennwort|pin)\b"
    r"|\bcode (?:de |d['’])(?:v[ée]rification|s[ée]curit[ée]|confirmation|validation|connexion|acc[èe]s|activation|authentification|identification)"
    r"|\b(?:code|mot de passe) (?:à usage unique|unique|temporaire|secret)"
    r"|\bcodice (?:di |d['’])(?:verifica|sicurezza|conferma|accesso|attivazione|autenticazione|autorizzazione|identificazione)"
    r"|\b(?:codice|password) (?:monouso|temporane[oa]|segret[oa])", re.I)
# These are enough only if nothing speaks against it.
_LIKELY = re.compile(r"code|codice|\bpin\b|\btoken\b|password|passwort|kennwort|mot de passe|v[ée]rif", re.I)
# Money, orders, phone numbers and other codes.
_OTHER = re.compile(
    r"[$€£₹]|\b(?:rs|inr|usd|eur|gbp|chf|sfr|fr|aed)\b|\b(?:"
    r"amount|balance|debit|credit|txn|transaction|transfer|paid|payment|a/c|acct|account|ending|ref\b|refer|order|invoice|awb|tracking|consignment|booking|pnr"
    r"|ticket|coupon|promo|discount|cashback|voucher|gst|emi|due|call|dial|contact|zip|postal|customer"
    r"|betrag|saldo|konto|rechnung|bestell|auftrag|sendung|paket|kunden|vertrag|zahlung|überweis|belast|gutschein|gutschrift|rabatt|aktion|termin|buchung"
    r"|tel\b|telef|ruf|anruf|plz|postleit|endet|nr\b"
    r"|montant|solde|compte|facture|commande|colis|envoi|réf|client|contrat|paiement|virement|débit|crédit|réservation|billet|réduction|appel|tél\b|téléph|n°"
    r"|importo|conto|fattura|ordine|pacco|spedizione|rif\b|cliente|contratto|pagamento|bonifico|addebit|accredit|prenotazione|biglietto|sconto|buono|chiama|cap\b)",
    re.I)
_END = re.compile(r"[.!?]\s")
_GAP = "[ \u00a0\u2009\u202f-]"
# 4 to 8 digits, also as 123 456 or 12 34 56, but not as a part of a word, a longer number, an amount, a date or a phone number.
_DIGITS = re.compile(rf"(?<!\w)(?<!\+)(?<!\d[.,:/'’])(?<!\d{_GAP})(?:\d{{3}}{_GAP}\d{{3}}|\d\d{_GAP}\d\d{_GAP}\d\d|\d{{4,8}})(?!\w)(?![.,:/'’]\d)(?!{_GAP}\d)")


def find(*texts):
    """The code in one of these texts, only its digits, or "". A word in one of them may speak of the digits in another, such as in the title."""
    text = "\n".join(texts)
    best, code = 0, ""
    for m in islice(_DIGITS.finditer(text), MANY):
        sure, likely = _weight(_SURE, SURE, text, m), _weight(_LIKELY, LIKELY, text, m)
        if _OTHER.search(text, max(0, m.start() - BEFORE), m.start()):
            likely = 0  # «OTP to confirm your order 8821» is still a code, «Coupon code 8821» is none
        if max(sure, likely) > best:
            best, code = max(sure, likely), re.sub(r"\D", "", m[0])
    return code


def _weight(words, most, text, digits):
    """The nearer, the more: in «OTP 1234 for order 998877» both are digits near a sure word."""
    near = words.finditer(text, max(0, digits.start() - FAR - LONG), digits.end() + FAR + LONG)
    gaps = ((max(digits.start() - word.end(), word.start() - digits.end(), 0), word) for word in near)
    return max((most - gap for gap, word in gaps if gap <= FAR and not _elsewhere(text, word, digits)), default=0)


def _elsewhere(text, word, digits):
    """The word is in another sentence, and the digits are something else in theirs: «Never share your security code. Your balance is 4821»."""
    if word.start() > digits.end():
        return _END.search(text, digits.end(), word.start()) and _OTHER.search(text, max(0, digits.start() - BEFORE), digits.start())
    end = _END.search(text, word.end(), digits.start())
    return end and _OTHER.search(text, end.end(), digits.start())
