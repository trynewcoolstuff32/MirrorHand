# SPDX-License-Identifier: FSL-1.1-MIT
"""What an AI may see: private pieces of the screen become placeholders such as [mail 1] before anything leaves this PC.

The AI lives on the masked side. Its steps are looked up on the masked screen too: a placeholder can be tapped, error messages
contain nothing real, and nobody can feel for a hidden number digit by digit. Nothing turns a placeholder back into text.
"""

import re
import threading
import unicodedata
from bisect import bisect_right
from collections import Counter
from dataclasses import replace
from itertools import pairwise
from typing import NamedTuple

from PIL import ImageDraw

from mirrorhand import store
from mirrorhand.model import WIDTH, Element, PhoneError, Screen

SETTINGS = "privacy.json"  # {"phone": "show"} switches one kind off; only the human changes it
KINDS = (
    "phone",
    "mail",
    "card",  # payment cards
    "iban",
    "id",  # social insurance: Swiss AHV, US SSN
    "code",  # confirmation codes, PINs and passwords, if the words around them say so
    "notice",  # banners, the lock screen and Notification Center
)
KNOWN = 200  # so many codes and numbers are remembered; a page must not be able to slow the search down


class _Piece(NamedTuple):
    """Something private in a text."""

    start: int
    end: int
    kind: str
    key: str  # the same for the same value, however it is written
    sure: bool = True


def _any(words):
    """A pattern for one of these words. «_» stands for a space."""
    return f"(?:{'|'.join(words.split())})".replace("_", "[ ]")


# ---------- Spellings ----------

_SIGNS = dict.fromkeys(map(ord, "\u00a0\u2007\u2009\u202f"), " ") | dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2212"), "-")
_ACCENTS = {c: unicodedata.normalize("NFD", chr(c))[0] for c in range(0xC0, 0x250)}
_ALIKE = str.maketrans("OoIl|", "00111")
_NUMBER = re.compile(r"(?<![\w|])(?=[OoIl|]*\d)[\dOoIl|]++(?![^\W\d_])")
_ZEROS = re.compile(r"(?<=\d[ .-])[OoIl]{2,4}(?:[ .-][OoIl]{2,4})*(?![^\W_])|(?<!\w)[Oo]{2}(?= ?\d)")
_ZONE = re.compile(r"(?:[+(] ?){0,2}\d(?:[ ()./:\t\n+-]{0,4}\d){8,}")  # nine digits: no phone number and no card number has fewer
# What stands in front of a harmless number: «Bestellnummer», «Meeting ID», «numéro de commande», «1Z 999 AA1». Not: «Handynummer», «my number».
_GOODS = re.compile(
    r"(?:\b(?!" + _any("tel handy mobil fax ruf ruckruf notruf natel festnetz haupt privat gesch direkt kontakt service whats kredit kart")
    + r")[\w-]{3,}(?:nummer|nr)"
    r"|\b(?!" + _any("""tele phone mobile cell fax contact whats my your new the his her our this work home office main direct support emergency
        card credit debit""") + r")\w{2,} (?:number|no|id)"
    r"|\b(?:n[uo]mero|n[°º.])(?: d[ei])? (?!" + _any("tel mov port cell whats cart tarj") + r")\w+"
    r"|\b" + _any("""order invoice tracking ticket ref isbn ean gtin upc sku imei iccid eid bestellung auftrag rechnung sendung paket artikel
        commande facture colis ordine fattura spedizione pedido factura envio""") + r"(?: (?:nr|no?))?"
    r"|\b[1il]z[\w ]{0,12})[ .:°º#0-]*$|(?<!\d)(?<!\d )(?:[€$£]|\b(?:chf|eur|usd|gbp|fr\.?)) ?$")
# And behind one. Not «mal» or «min»: «ruf 079 … mal an».
_COUNT = re.compile(r" ?(?:[€$£%]|" + _any(r"""chf eur usd gbp lines zeilen words worter characters zeichen people personen users nutzer downloads?
    [kmg]b km kg k?wh steps schritte views likes follower\w* punkte points""") + r"\b)")


def _low(text):
    """In lower case, without accents, just as long. Recognition made for one language reads «código» of another as «cödigo»."""
    return text.translate(_ACCENTS).lower()


class _Text:
    """A text in three spellings of the same length."""

    def __init__(self, text):
        self.text = text
        digits = _NUMBER.sub(lambda m: m[0].translate(_ALIKE), text.translate(_SIGNS))
        self.digits = _ZEROS.sub(lambda m: m[0].translate(_ALIKE), digits)  # also where recognition read letters: «079 000 oo 12», «oo 41»
        self.low = _low(self.digits)
        self._zones = [(m.start(), m.end() + 3) for m in _ZONE.finditer(self.digits)]

    def numbers(self, pattern):
        """The matches of a pattern for long numbers. It is tried only where many digits are, which takes a third of the time."""
        for start, end in self._zones:
            yield from pattern.finditer(self.digits, start, end)

    def is_harmless(self, start, end):
        """Whether the number between these two places belongs to an order, a parcel, a meeting, or counts something."""
        return (_GOODS.search(self.low, max(start - 40, 0), start) or _COUNT.match(self.low, end)) is not None


def _only_digits(text):
    return re.sub(r"\D", "", text)


# ---------- Numbers with a check digit ----------

_GAP = r"[ .:\t\n-]{0,2}"  # a colon if recognition took the first group for a label
_CARDS = [re.compile(rf"(?<!\d)(?=({shape})(?!\d))\d") for shape in (  # looks ahead, because the first group of four may belong to something else
    rf"[46]\d{{3}}(?:{_GAP}\d{{4}}){{3}}{_GAP}\d{{3}}",
    rf"(?:[4-6]\d{{3}}|2[2-7]\d\d|35\d\d)(?:{_GAP}\d{{4}}){{3}}",
    rf"3[0-9]\d\d{_GAP}\d{{6}}{_GAP}\d{{4,5}}",
    r"[2-6](?:[ -]?\d){13,18}(?![ -]?\d)")]
_BRAND = re.compile(r"(?:[4-6]\d{3}|2[2-7]\d\d|35\d\d)\d{12}|3[47]\d{13}|3[0689]\d{12}|[46]\d{18}")
# Groups of four with a wrong check digit: a digit was misread, or it is an IBAN without its beginning.
_LIKE_A_CARD = re.compile(r"(?<![\d.,/+-])(?<!\d )(?:[2-6]\d{3}(?: \d{4}){3}|\d{4}(?: \d{4}){3} \d{1,3})(?![\d.,/-]| \d)")
# Recognition sometimes leaves out one of the groups. Then the word in front of the number has to say what it is.
_PART_OF_A_CARD = re.compile(r"(?:karte|kartennummer|card|card number|carte|carta|tarjeta|kaart)[^\w\f]{1,5}(?P<number>\d{4}(?: \d{4}){1,2})(?! ?\d{3})")


def _luhn(number):
    return sum(int(d) if i % 2 == 0 else sum(divmod(2 * int(d), 10)) for i, d in enumerate(reversed(number))) % 10 == 0


def _cards(t):
    for m in (m for pattern in _CARDS for m in t.numbers(pattern)):
        number = _only_digits(m[1])
        if _BRAND.fullmatch(number) and _luhn(number):
            yield _Piece(*m.span(1), "card", number)
    for m in t.numbers(_LIKE_A_CARD):
        scale = all(int(g) % 10 == 0 or 1900 <= int(g) < 2100 for g in m[0].split())  # years, or the axis of a chart
        if not (scale or t.is_harmless(*m.span())):
            yield _Piece(*m.span(), "card", _only_digits(m[0]), sure=False)
    yield from (_Piece(*m.span("number"), "card", _only_digits(m["number"]), sure=False) for m in _PART_OF_A_CARD.finditer(t.low))


_LENGTHS = dict(re.findall(r"([A-Z]{2})(\d\d)", """
    AD24 AE23 AL28 AT20 AZ28 BA20 BE16 BG22 BH22 BR29 CH21 CY28 CZ24 DE22 DK18 EE20 ES24 FI18 FO18 FR27 GB22 GE22 GI23 GL18 GR27 HR21 HU28 IE22 IL23 IS26
    IT27 KW30 KZ20 LB28 LI21 LT20 LU20 LV21 MC27 MD24 ME22 MK19 MT31 NL18 NO15 PL28 PT25 QA29 RO24 RS22 SA24 SE24 SI19 SK24 SM27 TN24 TR26 UA29 VA22 XK20"""))
_IBAN = re.compile(r"(?<![^\W_])[A-Za-z]{2}[\dOoIlSBZ] ?[\dOoIlSBZ](?:[ \t\n]?[A-Za-z0-9]){10,30}")
_ALIKE_IBAN = str.maketrans("OILSBZ", "011582")


def _ibans(t):
    for m in _IBAN.finditer(t.text):
        signs = [(c.upper(), m.start() + i) for i, c in enumerate(m[0]) if c.isalnum()]
        size = int(_LENGTHS.get(signs[0][0] + signs[1][0], 0))
        signs = signs[:size]  # what follows is the next word
        raw = "".join(c for c, _ in signs)
        fixed = raw[:2] + raw[2:].translate(_ALIKE_IBAN)
        real = sum(c.isdigit() for c in raw) / max(len(raw), 1)
        sure = len(raw) == size and any(int("".join(str(int(c, 36)) for c in n[4:] + n[:4])) % 97 == 1 for n in (raw[:2] + fixed[2:4] + raw[4:], fixed) if n)
        if sure and real > .4 or real > .6:
            yield _Piece(m.start(), signs[-1][1] + 1, "iban", fixed, sure)


_AHV = re.compile(r"(?<![\d.])756(?:[. \n]{0,2}\d){10}(?!\d)")
_SSN = re.compile(r"(?<![\d-])(?!000|666|9)\d{3}-(?!00)\d\d-(?!0 ?0 ?0 ?0)\d(?: ?\d){3}(?![\d-])")
_SSN_OF = re.compile(r"\b(?:ssn?|social security(?: number)?)\W{0,3}(\d(?:[ -]?\d){8})(?!\d)")


def _ids(t):
    for m in t.numbers(_AHV):
        number = _only_digits(m[0])
        sure = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(number)) % 10 == 0
        if sure or m[0].count(".") == 3:
            yield _Piece(*m.span(), "id", number, sure)
    yield from (_Piece(*m.span(), "id", _only_digits(m[0])) for m in t.numbers(_SSN))
    yield from (_Piece(*m.span(1), "id", _only_digits(m[1])) for m in _SSN_OF.finditer(t.low))


# ---------- Mail addresses ----------

_AT = r"(?:@|[(\[]at[)\]])"
_MAIL = re.compile(rf"""(?x)(?<![\w.%+'-])[\w.%+'-]++(?:
      {_AT}[ \n]?(?:[\w-]+\n?\.)+[^\W\d_]{{2,}}  # an address may go on in the next line
    | [ ]?{_AT}[ ]?(?:[\w-]+\.\n?)+{_any("com org net ch li de at fr it es pt nl be lu eu uk io me info example")}\b
    | [ ]?{_AT}[ ]?[\w.-]+[ ]?\.[ ]?(?:com|org|net)\b
    | (?<=..)@(?!\d)[\w.-]*…?)""")
# Recognition reads «anna_b@» as «anna b@». Then the first half stands behind a colon or a word like «to», or has a dot in it.
_HALF = re.compile(r"""(?x)(?:
      (?:[:<(] | (?<!\w)(?:an|to|von|from|cc|bcc|per|a|da|de|di|para|por|pour|voor|naar|mail))[ ](?P<word>[^\W\d_]+)
    | (?<!\S)(?P<dotted>[^\W\d_][\w-]*[._][\w.-]*\w))[ ]$""")
_ALIKE_MAIL = str.maketrans("il|0", "111o", " \n")


def _mails(t):
    for m in _MAIL.finditer(t.text):
        low = max(m.start() - 40, 0)
        half = _HALF.search(t.low[low: m.start()])
        start = low + half.start(half.lastgroup) if half else m.start()
        key = t.text[start: m.end()].casefold().translate(_ALIKE_MAIL)
        yield _Piece(start, m.end(), "mail", key, sure=re.search(r"\.\s?[^\W\d_]{2,}$", m[0]) is not None)


# ---------- Phone numbers ----------

_END = r"(?!\d|:\d)"
_ABROAD = re.compile(rf"(?<![\w+])\(?(?:\+|00) ?[1-9]\d{{0,2}}\)?(?:[ ./-]?\(\d{{1,4}}\))?(?:[ ./\n-]{{0,2}}\d){{6,12}}{_END}")
_HOME = re.compile(rf"(?<![\w.,:/+-])\(?0[1-9]\d{{0,4}}\)?[ \n]?[/.-]?[ ]?\d{{1,10}}(?:[ .\n-]\d{{1,8}}){{0,5}}{_END}(?![.,/-]\d)")
_US = re.compile(rf"(?<![\w+(.-])(?:1[ .-]?)?(?:\(?[2-9]\d\d\)[ ]?|[2-9]\d\d[.-])[2-9]\d\d[ .-]?\d(?: ?\d){{3}}{_END}(?![.-]\d)")
_NUMBER_OF = re.compile(
    r"(?<![^\W\d_])" + _any(r"""tele(?:ph|f)on tel phone mobil handy natel cell fax telephone portable cellulare telefono movil celular telefoon whatsapp
        festnetz call dial text ruf anrufen appele[zr] chiama llama wa\.me/""") + rf"[^\d\f!?+]{{0,14}}(?P<number>\(?\d\d[\d ()./-]{{4,18}}\d){_END}")
_REST = re.compile(  # without its first digits, as recognition sometimes leaves it
    rf"(?<![\w.,:/+-])(?<!\d )(?:\d\d \d{{3}} \d\d \d\d|\d{{3}} \d\d \d\d \d\d|[2-9]\d\d \d{{3}} \d{{4}}|\d\d \d{{4}} \d{{4}}){_END}(?! ?\d|[.,/-]\d)")
_NO_PLUS = re.compile(r"(?<![^\f])(?:33 [1-9](?: \d\d){4}|(?=[\d ]*\d{3})(?:3[49]|4[1349])(?: \d{2,8}){2,5})(?![^\f])")  # below a picture that sign gets lost
_COUNTRY = {"1": 11, "31": 11, "33": 11, "34": 11, "351": 12, "41": 11, "44": 12, "45": 10, "46": 11, "47": 10, "48": 11, "61": 11}  # digits with the code
_TIME = re.compile(r"""(?x)\d\d?([./-])\d\d?\1(?:(?:19|20)\d\d|\d\d)(?!\1?\d) | (?:19|20)\d\d([./-])\d\d?\2\d\d?(?!\d) | 0\d[./-](?:19|20)\d\d(?!\d)
    | \d\d[.]\d\d[ ]?-[ ]?\d\d[.]\d\d(?!\d)""")


def _phones(t):
    for m in t.numbers(_ABROAD):
        end, number = _abroad(m)
        if len(number) >= 9 and ("+" in m[0] or not t.is_harmless(*m.span())):
            yield _Piece(m.start(), end, "phone", f"+{number}")
    for m in t.numbers(_HOME):
        if _is_national(m, t):
            yield _Piece(*m.span(), "phone", _only_digits(m[0]))
    for m in t.numbers(_US):
        if not t.is_harmless(*m.span()):
            yield _Piece(*m.span(), "phone", _only_digits(m[0]))
    for m in t.numbers(_NO_PLUS):
        if 11 <= len(number := _only_digits(m[0])) <= 13:
            yield _Piece(*m.span(), "phone", f"+{number}")
    for m in _NUMBER_OF.finditer(t.low):
        if 7 <= len(_only_digits(m["number"])) <= 15 and not _TIME.match(m["number"]):
            yield _Piece(*m.span("number"), "phone", _only_digits(m["number"]))
    for m in t.numbers(_REST):
        if any(int(g) % 10 for g in m[0].split()) and not t.is_harmless(*m.span()):
            yield _Piece(*m.span(), "phone", _only_digits(m[0]), sure=False)


def _abroad(m):
    """Where a number with a country code ends, and its digits. A time or a price that follows does not belong to it."""

    def number(end):
        return _only_digits(m[0][:end].replace("(0)", "")).removeprefix("00")

    size = next((n for code, n in _COUNTRY.items() if number(None).startswith(code)), 0)
    end = next((g.end() for g in re.finditer(r"\d+", m[0]) if len(number(g.end())) == size), len(m[0]))
    return m.start() + end, number(end)


def _is_national(m, t):
    """Whether digits that begin with 0 are a phone number, and not a date, a timetable, lottery numbers or the number of an order."""
    groups = re.findall(r"\d+", m[0])
    if not 9 <= sum(map(len, groups)) <= 12 or _TIME.match(m[0]) or t.is_harmless(*m.span()):
        return False
    if any(len(g) == 1 and g > "1" for g in groups):
        return False  # recognition likes to set a 0 or a 1 apart, but no other digit
    if all(len(g) == 4 for g in groups) and re.search(r"\d{4} $", t.digits[: m.start()][-5:]):
        return False  # the end of a longer number in groups of four
    if len(groups) == 1:
        return len(groups[0]) in (10, 11) or re.match(r"01[5-7]", m[0]) is not None
    if all(len(g) == 2 for g in groups):
        steps = [int(b) - int(a) for a, b in pairwise(groups)]
        drawn = min(steps) > 0 and int(groups[-1]) <= 50 or set(steps) == {1}
        return len(groups) == 5 and len(set(re.findall(r"\D+", m[0]))) == 1 and not drawn and not re.match(r"[ .-]\d\d\b", t.digits[m.end():])
    return True


# ---------- Codes and passwords ----------

_SPARE = (r"(?:backup|recovery|sicherungs|wiederherstellungs|notfall)[ -]?codes|codes de (?:secours|recup\w*)|codici di (?:backup|recup\w*)"
          r"|codigos de (?:respaldo|recup\w*)")
_PASSWORDS = (r"passphrase|pwd?|pass(?= ?[:=])|(?:netzwerk|wlan|wpa2?)-?schlussel|(?:network|wi-?fi|wlan|wpa2?)[ -]key"
              r"|mot de passe|mdp|cle wi-?fi|contrase\w{1,2}a|clave|parola d['’]ordine|senha|wachtwoord")
_CODES = (r"(?:[\w-]+-)?(?:pin[12il]?|puk[12il]?|otp|tan)|[aimse]tan|(?:push|photo|chip|sms)tan|pin-?nummer|nip|geheim(?:zahl|nummer)|cv[vc]2?|csc"
          rf"|{_SPARE}|from messages|aus nachrichten|depuis messages|da messaggi|de mensajes")  # the last ones: what iOS offers above the keyboard
_WORD = re.compile(rf"(?<![\w-])(?:(?P<password>{_PASSWORDS})|{_CODES}"
                   r"|[\w-]*(?:(?P<word>passwor[dt]|kennwort)|code|codice|codigo|kode|prufziffer))(?![^\W\d_])")
_HARMLESS = re.compile(r"(?:\b|_)" + _any(r"""zip post(?:al|leit)? area country lander dial\w* promo\w* coupon voucher gutschein\w* rabatt discount aktions?
    angebots? bonus referral error fehler status exit response source quell qr bar strich dress morse colou?r farb hex html python javascript product produkt
    artikel item model\w* style sku booking buchungs? reserv\w* x vs claude uni de en geo swift bic sort bank\w* iso iata empfehlungs? einladungs? invit\w*
    friend\w* freunde\w* creator tax steuer hs genetic da_vinci zoll tarif kunden mitglieds? member\w* store shop filial\w* sprach language""")
    + r"[ :-]{0,2}(?:code|codice|codigo|kode)$")
_HARMLESS_NEXT = re.compile(r" (?:(?:de|di|du|da|des|del|la|a|of|d['’l]) ?){0,2}" + _any(r"""postal\w* poste promo\w* sconto descuento reduction barr\w* err\w*
    prod\w* artic\w* coul\w* colore pays pais paese civil\w* penal\w* route qr prenot\w* reserv\w* conduct review editor block client\w* cadeau parrain\w*
    amic\w* amig\w* invit\w* regalo fiscale""") + r"\b")
_SALE = re.compile(r"\d ?%|\b" + _any(r"""off free gratis save savings spar\w* \w*rabatt discount sconto risparmi\w* descuento ahorra\w* remise reduction
    \w*gutschein coupon promo\w*""") + r"\b")
_THREE = re.compile(r"cv[vc]|csc|prufz|sicherheits|securit|sicurezza|seguridad")  # the code on a payment card has three digits
_IS = r"(?:is|ist|lautet|est|c['’]est|e|es)"
_YEAR = r"(?:19|20)\d\d(?!\d)"
_DIGITS = r"\d(?:[ \t-]?\d){3,7}"  # four to eight, however they are grouped; recognition also puts spaces where there are none
_GLUE = re.compile(rf"(?: d(?:[eio] |['’l])[^\W\d_]+)?(?P<sign> ?[:=#>(\t\n-]?[ \n]?(?:{_IS} ?:?[ \n])?)")
_VALUE = re.compile(rf"""(?x)(?P<value>(?:[A-Z]{{1,2}}-)?{_DIGITS}
    | (?!\d{{3}}[ ][A-Z])(?=[A-Z0-9 -]{{4,14}}(?:[\n\f\t]|$))(?=[A-Z -]*\d)(?=[\d -]*[A-Z])[A-Z0-9]+(?:[ -][A-Z0-9]+)*  # alone until the end of the line
    | (?=[A-Z-]*\d)(?=[\d-]*[A-Z])[A-Z0-9][A-Z0-9-]{{3,30}}
    | (?=[a-z]*\d)(?=\d*[a-z])[a-z0-9]{{5,10}})(?![\w-]|[.,:/]\d)""")
_CHECK = re.compile(r"[^\d\f.]{0,18}(?P<value>\d(?: ?\d){2,3})(?!\w|[.,:/]\d|[ -]\d{3}\b)")
_NEARBY = (  # in the same sentence, before or after the word
    re.compile(r"(?<![\w.,:/+#-])(?<!\d[ -])(?P<value>(?:[a-z]{1,2}-)?\d(?:[ -]?\d){4,7})(?![\w-]|[.,:/ ]\d)"),
    re.compile(rf"(?:: |\b{_IS}[ \n])(?P<value>(?!{_YEAR})\d{{4}})(?![\w-]|[.,:/ ]\d)"),
    re.compile(rf"(?<![\w.,:/+#-])(?P<value>\d{{4}})(?=[ \n]{_IS}[ \n])"))
_DO = re.compile(
    r"\b" + _any(r"""use enter type reply(?:_with)? antworte\w*(?:_mit)? gib nutze verwende\w* utilise[rz]? saisissez entrez usa inserisci introduce
        introduzca ingresa digite gebruik""")
    + rf"[ \n](?P<value>(?!{_YEAR}){_DIGITS})(?!\w|[.,:/]\d)(?=[^.\f]{{0,60}}"
    + _any("verif conf[ie]rm bestatig an(?:zu)?meld ein(?:zu)?logg log_?in sign_?in identi conn acce[sd] regist aktivier activ attiva") + r")"
    r"|(?<=@)[\w.-]+ #(?P<bound>\d{4,8})\b")  # «@example.com #482193», the form that browsers fill in on their own
_STRONG = re.compile(
    _any("verification confirmation security access login sms one-time einmal bestatigungs sicherheits zugangs freischalt")
    + r"[ -]?(?:code|pin|passwor[dt]|kennwort)|"
    + _any("""one-time one_time authenticat 2fa two-factor zwei-faktor passcode code_eingeben gib_.{0,20}code enter_.{0,20}code
        code_de_(?:verif|confirm|secu) codice_di_(?:verif|conferm|sicur) codigo_de_(?:verif|confirm|segur|acceso)""") + f"|{_SPARE}")
_ALONE = re.compile(rf"(?:(?<=[\f\t\n])|^)(?P<value>(?!{_YEAR}){_DIGITS}|(?=(?:[a-z -]*\d){{2}})[a-z\d ]{{4,9}}(?:-[a-z\d ]{{4,9}}){{1,3}})(?=[\f\t\n]|$)")


def _codes(t):
    for word in _WORD.finditer(t.low):
        if _HARMLESS.search(t.low[max(word.start() - 14, 0): word.end()]) or _HARMLESS_NEXT.match(t.low, word.end()):
            continue
        start, stop = _sentence(t.text, word)
        if word.lastgroup:
            yield from _password(t, word.end())
        else:
            yield from (_code(t, m) for m in _after(t, word, t.low[start:stop]))
        for pattern in _NEARBY:
            yield from (_code(t, m) for m in pattern.finditer(t.low, start, stop) if not t.is_harmless(*m.span("value")))
    yield from (_code(t, m, m.lastgroup) for m in _DO.finditer(t.low))
    if (alone := list(_ALONE.finditer(t.low))) and _STRONG.search(t.low):
        yield from (_code(t, m) for m in alone)


def _sentence(text, word):
    """Where the sentence around a word begins and ends. A label at the start of a line has nothing to do with what stands above it."""
    ends = ". ", "! ", "? ", "\f"
    low, high = max(word.start() - 120, 0), min(word.end() + 120, len(text))
    label = text[max(word.start() - 1, 0)] in "\t\n" and text[word.start()].isupper()
    start = word.start() if label else max(low, *(text.rfind(end, low, word.start()) + 1 for end in ends))
    return start, min(high, *(n for end in ends if (n := text.find(end, word.end(), high)) >= 0), high)


def _after(t, word, sentence):
    """The value that follows the word «code» directly."""
    glue = _GLUE.match(t.low, word.end())
    m = _VALUE.match(t.digits, glue.end())
    if m and not t.is_harmless(*m.span()):
        sign = glue["sign"].strip()  # «:» or «is»
        year = not sign and re.fullmatch(_YEAR, m["value"])
        row = not sign and "\n" in glue["sign"] and len(m["value"]) == 4 and re.match(r"[^\n\f\t]", t.digits[m.end():])  # «Code», below it «1234 commits»
        offer = re.search("[A-Z]{3}", m["value"]) and _SALE.search(sentence)  # «Code WINTER-2026: 20 % off»
        word_like = not sign and m["value"].islower()
        if not (year or row or offer or word_like):
            yield m
    if _THREE.search(t.low[max(word.start() - 12, 0): word.end() + 14]) and (m := _CHECK.match(t.digits, word.end())):
        yield m


def _code(t, m, group="value"):
    number = re.fullmatch(r"(?:[A-Za-z]{1,2}-)?[\d \t-]+", m[group])
    return _Piece(*m.span(group), "code", _only_digits(m[group]) if number else t.text[m.start(group): m.end(group)])


_SEPARATOR = rf"(?P<label> ?[:=\t][ \n]?)|(?P<verb> {_IS} ?:?[ \n])"
_NEAR = re.compile(rf"""(?:{_SEPARATOR}|[ \n](?:- )?)["'«„“‘]?(?P<value>[^\s"»“”]\S*)(?P<more>[^\t\n\f]{{0,50}})""")
_FAR = re.compile(rf"""(?:[ \n][^\s:.!?]+){{1,6}}?(?:{_SEPARATOR})["'«„“‘]?(?P<value>[^\s"»“”]\S*)""")
_COUNTED = re.compile(r"\d\d?(?:-\d\d?)?\+?[ -]?" + _any(r"characters? chars? zeichen caracteres? caratteri stellen stellig\w* digits mal\b x\b times"))
_PLAIN = re.compile(_any("""at must should can may are was has have not no none never set unset change changed reset forgot forgotten show hide hidden view
    copy copied edit update updated save saved weak strong good fair medium very too incorrect wrong invalid expired empty missing protected options settings
    security manager autofill on off yes enter type use choose create new old active current confirm repeat again min minimum max maximum and or for to from
    with without via by face touch passkey this please required optional length generator
    erforderlich notwendig andern geandert anzeigen ausblenden zeigen vergessen eingeben gib wahle verwende wiederholen bestatigen neu neues altes aktuelles
    falsch ungultig abgelaufen aktiv leer schwach stark mittel sicher unsicher zu nicht kein keine keins mind mindestens maximal muss ein aus und oder fur von
    mit ohne dieses bitte gespeichert kopiert kopieren zurucksetzen
    requis obligatoire facultatif modifier afficher masquer oublie invalide faible fort moyen aucun non oui au doit et ou pour nouveau actuel confirmer
    richiesta richiesto obbligatoria obbligatorio facoltativa opzionale modifica mostra nascondi dimenticata errata valida debole forte nessuna si almeno deve
    nuova attuale conferma
    obligatorio obligatoria requerida opcional cambiar mostrar ocultar olvidada olvidaste incorrecta invalida debil fuerte ninguna al debe para nueva
    actual confirmar obrigatoria alterar esqueceu verplicht wijzigen tonen vergeten onjuist"""))


def _password(t, at):
    """What follows the word «password», unless it is a word of the page such as «required» or «forgotten»."""
    for m in filter(None, (_NEAR.match(t.low, at), _FAR.match(t.low, at))):
        start = m.start("value")
        value = t.text[start: m.end("value")].rstrip(".,;)")
        if len(value) < 3 or _COUNTED.match(t.low, start) or _PLAIN.fullmatch(m["value"].strip("*().,;:!?'’«»")):
            continue
        if len(value) > 3 and re.search(r"\d|[^\w.,;:!?()'’-]", value):
            yield _Piece(start, start + len(value), "code", value, sure=any(c.isalnum() for c in value))
            return
        if m.re is _NEAR and (m["label"] or m["verb"]):  # an ordinary word, or several
            value = re.split(r"[.!?](?: |$)", t.text[start: m.end()])[0]
            yield _Piece(start, start + len(value), "code", value, sure=False)
            return


# ---------- All kinds together ----------

_AGAIN = re.compile(r"(?<!\d)\d(?:[ -]?\d){5,14}(?!\d)")


def _again(t, known):
    """Codes and numbers that were recognised before, now without the words that gave them away."""
    for m in _AGAIN.finditer(t.digits):
        if (key := _only_digits(m[0])) in known:
            yield _Piece(*m.span(), known[key], key)
    for key in known:
        if not key.isdigit():
            yield from (_Piece(*m.span(), known[key], key) for m in re.finditer(re.escape(key), t.text))


def _find(text, known):
    """Everything private in a text, from left to right, without overlaps. In doubt the more specific kind wins."""
    t, taken, found = _Text(text), bytearray(len(text)), []

    def add(pieces):
        for p in pieces:
            if taken.find(1, p.start, p.end) < 0:
                taken[p.start: p.end] = b"\1" * (p.end - p.start)
                found.append(p)

    for search in (_mails, _ibans, _ids, _cards, _phones, _codes):
        add(search(t))
    known = known | {p.key: p.kind for p in found if _is_worth_knowing(p)}
    if known:
        add(_again(t, known))
    return sorted(found, key=lambda p: p.start)


def _is_worth_knowing(piece):
    return piece.kind in ("code", "phone") and len(piece.key) > 5 and piece.sure


# ---------- The screen ----------

_NOW = re.compile("(?:^|: )" + _any("now jetzt maintenant a_l['’]instant adesso ora ahora agora nu") + "$")
_CENTER = re.compile(_any("""notification_cent(?:er|re) mitteilungszentrale centre_de_notifications centro_notifiche centro_de_notificaciones
    central_de_notificacoes berichtencentrum""") + "(?:[ :]*[x×✕])?")  # recognition may read the button beside it as a letter
GAP = 12  # units between a notification and what is below it; the lines inside are closer
STATUS, BAR = 44, 130  # units: the bar of a page with its title and the arrow back stands between them
EDGE, EVEN = 6, 5  # units by which the left edges of the rows of a list differ, and the distances from one row to the next
LARGER = 1.15  # times the letters of a row are those of a heading
MENU = 260  # units: no two names in the menu of AssistiveTouch are further apart
LABEL = 60  # units below an icon in which its name stands, in two lines at most


def _notices(elements, height):
    """The notifications on the screen as lists of positions: a banner at the top, or everything below the clock of the lock screen."""
    banner = next((e for e in elements if e.y < .17 * height and e.box[2] > .8 * WIDTH and _NOW.search(_low(e.text))), None)
    lock = next((e for e in elements if _is_clock(e, elements, height) or _is_center(e, elements)), None)
    if not (banner or lock):
        return []
    top = lock.box[3] if lock else banner.box[1] - GAP
    groups, bottom = [], -height
    for i, e in sorted(enumerate(elements), key=lambda t: t[1].box[1]):
        if e.box[1] < top or not e.text and e.kind == "icon":
            continue
        if e.box[1] > bottom + GAP:
            groups.append([])
        groups[-1].append(i)
        bottom = max(bottom, e.box[3])
    return groups if lock else groups[:1]


def _is_clock(e, elements, height):
    """The large time in the middle with the date above it."""
    return (re.fullmatch(r"\d{1,2}[:.]\d\d", e.text) is not None and e.h >= 45 and abs(e.x - WIDTH / 2) < 60 and e.y < .35 * height
            and any(0 < e.y - d.y < 130 and re.search(r"[^\W\d_]{2}.*\d|\d.*[^\W\d_]{2}", d.text) for d in elements))


def _is_center(e, elements):
    """The heading of Notification Center. Settings have rows with the same words, and the menu of AssistiveTouch has a symbol with that name.

    Only what is clearly one of these counts as harmless: a notification that stays visible is worse than a page that is black."""
    return _CENTER.fullmatch(_low(e.text)) is not None and not (_is_row(e, elements) or _is_in_a_menu(e, elements))


def _letters(e):
    """How large the letters are and where they stand, whichever they are: «Siri» is three quarters as high as «Mitteilungszentrale» in the same size."""
    tall, deep = re.search(r"[^\W_a-z]|[bdfhijklt]", e.text), re.search(r"[gjpqyQ,;()]", e.text)
    size = e.h / (.5 + .25 * bool(tall) + .25 * bool(deep))
    return size, e.box[3] - .25 * size * bool(deep)


def _is_row(e, elements):
    """Whether it is the title of a page with an arrow back, or one row of a list: as large as its neighbours and at the same left edge.
    The list has to stand below such a title, or at least four of its rows one below the other at the same distance."""
    arrow = next((a for a in elements if a.text == "back" and a.x < .2 * WIDTH and STATUS < a.y < BAR), None)
    title = arrow and next((t for t in elements if t is not arrow and t.text and abs(t.y - arrow.y) < 12 and abs(t.x - WIDTH / 2) < .2 * WIDTH), None)
    if title is e:
        return True
    rows = sorted((o for o in elements if o.kind != "icon" and o.text and abs(o.box[0] - e.box[0]) <= EDGE and o.y > BAR), key=lambda o: o.y)
    sizes = sorted(_letters(o)[0] for o in rows if o is not e)
    if e not in rows or not sizes or _letters(e)[0] > LARGER * sizes[len(sizes) // 2]:
        return False
    if title:
        return True
    at, ways = rows.index(e), [_letters(b)[1] - _letters(a)[1] for a, b in pairwise(rows)]
    way = ways[max(at - 1, 0)]
    first = next((i + 1 for i in range(at - 1, -1, -1) if abs(ways[i] - way) > EVEN), 0)
    last = next((i for i in range(at, len(ways)) if abs(ways[i] - way) > EVEN), len(ways))
    return first < at < last and last - first >= 3


def _is_in_a_menu(e, elements):
    """Whether it is the name of a symbol among others: beside it and above or below it there are more of them."""
    def named(o):
        return o.text and (o.kind == "icon" or any(
            i.kind == "icon" and i is not o and abs(i.x - o.x) < 15 and -4 < o.box[1] - i.box[3] < 20 for i in elements))

    others = [o for o in elements if o is not e and named(o) and abs(o.x - e.x) < MENU and abs(o.y - e.y) < MENU]
    return bool(named(e)) and any(abs(o.x - e.x) > LABEL for o in others) and any(abs(o.y - e.y) > LABEL for o in others)


def _layout(elements):
    """All texts in one string, and [(where it begins, position of the element)].

    A tab between two texts says that they share a row, a line break that the second one goes on below the first, a form feed neither.
    Icons come last, each for itself: the name of a symbol says nothing about the text beside it, but a person without a name in the
    contacts has the phone number below their picture."""
    rows = []
    for i, e in sorted(((i, e) for i, e in enumerate(elements) if e.text and e.kind != "icon"), key=lambda t: t[1].y):
        if rows and e.y - rows[-1][0][1].y < 9:
            rows[-1].append((i, e))
        else:
            rows.append([(i, e)])
    text, starts, above = "", [], []
    for row in rows:
        row.sort(key=lambda t: t[1].x)
        last = None
        for i, e in row:
            if last:
                text += " " if e.box[0] - last.box[2] < 1.2 * max(e.h, 12) else "\t"
            elif above:
                text += "\n" if any(_goes_on(a, e) for _, a in (above[0], above[-1])) else "\f"
            starts.append((len(text), i))
            text += e.text
            last = e
        above = row
    for i, e in enumerate(elements):
        if e.text and e.kind == "icon":
            text += "\f"
            starts.append((len(text), i))
            text += e.text
    return text, starts


def _goes_on(above, below):
    return -4 <= below.box[1] - above.box[3] < max(20, 1.1 * min(above.h, below.h)) and below.box[0] < above.box[2] and above.box[0] < below.box[2]


class Masked(Screen):
    """A screen without private pieces. Nothing else may leave this PC."""


_FAKE = re.compile(rf"(?i)[\[［【⟦]\s*(?:{'|'.join(KINDS)})\s*\d+\s*\??\s*[\]］】⟧]")
_PLACEHOLDER = re.compile(rf"\[({'|'.join(KINDS)}) (\d+)\??\]")


class Privacy:
    """What one AI may see during one session. The same value always gets the same placeholder, different values never do."""

    def __init__(self):
        self._lock = threading.Lock()
        self._names, self._count = {}, Counter()
        self._known = {}  # codes and numbers that need words around them to be recognised

    def mask(self, screen, picture=False):
        """The screen as the AI may see it. The picture is left out unless it is asked for: to black it out takes longer than all the rest."""
        if isinstance(screen, Masked):
            return screen
        hidden, black = _hidden(), []
        elements = [_with_text(e, _FAKE.sub(_round, e.text)) for e in screen.elements]
        if "notice" in hidden:
            elements, black = self._without_notices(elements, screen.height)
        cuts = self._cuts(elements, hidden)
        picture = screen.picture if picture else None
        if picture:
            picture = _black(picture, black + [_row(elements[i], elements) for i in cuts])
        elements = tuple(_with_text(e, _replace(e.text, cuts.get(i, ()))) for i, e in enumerate(elements))
        lines = _lines(screen.lines, [e for i, e in enumerate(elements) if i not in cuts])
        return Masked(elements, screen.height, picture, screen.frame, screen.time, lines, screen.notes)

    def text(self, text):
        """The same for a text from elsewhere, such as a notification. Never for what the AI wrote: the answer would tell which of its guesses is right."""
        given = [m.span() for m in _PLACEHOLDER.finditer(text) if self._is_given(m)]
        clean = _FAKE.sub(lambda m: m[0] if m.span() in given else _round(m), text)
        hidden = _hidden()
        return _replace(clean, [(p.start, p.end, self._name(p)) for p in _find(text, self._known) if p.kind in hidden])

    def step(self, step):
        """The step of an AI as it has to be looked up on a masked screen. Raises PhoneError instead of typing a placeholder."""
        if step.name in ("expect", "gone", "find"):
            wanted = self._wanted(step.text)  # of several texts only the first: each one is a guess
            return replace(step, text=wanted, texts=(wanted, *step.texts[1:]) if step.texts else ())
        for m in _PLACEHOLDER.finditer(" ".join([step.text, *map(str, step.options.values())])):
            if self._is_given(m):
                raise PhoneError("HIDDEN", f"{m[0]} stands for something that you may not see, so it cannot be typed. Ask the human to enter it")
        targets = {name: replace(t, text=self._wanted(t.text)) for name in ("target", "to") if (t := getattr(step, name)) and t.text}
        return replace(step, **targets) if targets else step

    def _wanted(self, text):
        """What an AI looks for: a value that it knows from the human stands behind a placeholder on its screen.

        Only one value, already hidden there, with a short label at most. Otherwise a single step could try hundreds of numbers.
        Never a code: with four digits there are so few that an AI could try them all."""
        pieces = _find(text, self._known)
        if len(pieces) == 1 and pieces[0][2:4] in self._names and pieces[0].kind in _hidden() - {"code"}:
            before, after = text[: pieces[0].start], text[pieces[0].end:]
            if re.fullmatch(r"\D{0,30}", before + after):
                return before + self._name(pieces[0]) + after
        return text

    def _cuts(self, elements, hidden):
        """What to replace in which element: {position: [(start, end, placeholder)]}. A number may be spread over several elements."""
        text, starts = _layout(elements)
        cuts = {}
        for piece in _find(text, self._known):
            if piece.kind in hidden:
                name = self._name(piece)
                for at, i in starts[bisect_right(starts, (piece.start, len(elements))) - 1:]:
                    if at >= piece.end:
                        break
                    cuts.setdefault(i, []).append((max(piece.start - at, 0), min(piece.end - at, len(elements[i].text)), name))
        return cuts

    def _is_given(self, m):
        return int(m[2]) <= self._count[m[1]]

    def _name(self, piece):
        with self._lock:  # two values must never get the same number
            if (piece.kind, piece.key) not in self._names:
                self._count[piece.kind] += 1
                self._names[piece.kind, piece.key] = self._count[piece.kind]
                if _is_worth_knowing(piece):
                    self._known = dict([*self._known.items(), (piece.key, piece.kind)][-KNOWN:])
            return f"[{piece.kind} {self._names[piece.kind, piece.key]}{'' if piece.sure else '?'}]"

    def _without_notices(self, elements, height):
        """The elements with one button per notification, and the places to black out."""
        black = []
        for group in _notices(elements, height):
            boxes = [elements[i].box for i in group]
            left, top, right, bottom = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
            name = self._name(_Piece(0, 0, "notice", " ".join(elements[i].text for i in group if not _NOW.fullmatch(_low(elements[i].text)))))
            black.append((0, top - GAP, WIDTH, bottom + GAP))
            notice = Element("button", (left + right) / 2, (top + bottom) / 2, right - left, bottom - top, name)
            elements = [notice if i == group[0] else None if i in group else e for i, e in enumerate(elements)]
        return [e for e in elements if e], black


def _hidden():
    settings = store.load(SETTINGS, {})
    return {k for k in KINDS if not isinstance(settings, dict) or settings.get(k) != "show"}


def _round(m):
    """A page that writes «[mail 1]» itself wants to be mistaken for a placeholder."""
    return f"({m[0][1:-1]})"


def _with_text(e, text):
    return e if text == e.text else replace(e, text=text)


def _replace(text, cuts):
    for start, end, name in sorted(cuts, reverse=True):
        text = text[:start] + name + text[end:]
    return text


def _lines(lines, elements):
    """The lines of paragraphs in which nothing is hidden. By place, because a keypad shows every digit of a code."""
    paragraphs = [(e.text, *e.box) for e in elements if e.kind == "text" and " " in e.text]
    return tuple(part for part in lines if any(
        part.text in text and left <= part.x + part.w / 2 <= right and top <= part.y + part.h / 2 <= bottom for text, left, top, right, bottom in paragraphs))


def _row(e, elements):
    """From the neighbour on the left to the one on the right: recognition may have missed the beginning of a number."""
    left, top, right, bottom = e.box
    bottom += LABEL if e.kind == "icon" else 0
    beside = [o.box for o in elements if o is not e and o.box[1] < bottom and top < o.box[3]]
    return max((b[2] for b in beside if b[2] <= left), default=0), top - 3, min((b[0] for b in beside if b[0] >= right), default=WIDTH), bottom + 3


def _black(picture, boxes):
    picture, k = picture.copy(), picture.width / WIDTH
    draw = ImageDraw.Draw(picture)
    for box in boxes:
        draw.rectangle([k * n for n in box], fill="black")
    return picture
