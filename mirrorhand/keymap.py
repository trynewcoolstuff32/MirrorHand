# SPDX-License-Identifier: FSL-1.1-MIT
"""Text and key names as HID key codes.

The PC sends key codes, and the iPhone makes characters of them with the layout that is set there for hardware keyboards.
The tables hold the layouts of Apple, which differ from those of Windows. ADR 0026 names their sources.
"""

import asyncio
import re
import time
import unicodedata
from functools import cache
from itertools import groupby, pairwise

CTRL, SHIFT, ALT, CMD = 0x01, 0x02, 0x04, 0x08
MODIFIERS = {"ctrl": CTRL, "shift": SHIFT, "alt": ALT, "option": ALT, "opt": ALT, "cmd": CMD, "command": CMD, "win": CMD}
# Apple calls the backspace key «delete», and so does an AI that has learned from Apple's examples.
NAMED = {
    "enter": 0x28, "return": 0x28, "esc": 0x29, "escape": 0x29, "backspace": 0x2A, "delete": 0x2A, "tab": 0x2B, "space": 0x2C,
    "forwarddelete": 0x4C, "forward_delete": 0x4C, "del": 0x4C,
    "capslock": 0x39, "home": 0x4A, "end": 0x4D, "pageup": 0x4B, "pagedown": 0x4E,
    "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52, **{f"f{i}": 0x3A + i - 1 for i in range(1, 13)},
}
# Every key by its place: row E holds the digits, B is the lowest one. E00 lies left of the 1, B00 right of the left Shift.
# On keyboards of Apple these two are the other way round. So this keyboard writes < with E00 in «ch» and § with B00:
# measured there on iOS 26, and reported by people who use the Hungarian layout with an ordinary keyboard.
_KEYS = dict(zip((f"{row}{n:02}" for row, numbers in (("E", range(13)), ("D", range(1, 14)), ("C", range(1, 12)), ("B", range(11))) for n in numbers),
                 bytes.fromhex("351e1f20212223242526272d2e 141a0815171c180c12132f3031 041607090a0b0d0e0f3334 641d1b0619051110363738"), strict=True))
_LAYERS = 0, SHIFT, ALT, ALT | SHIFT
_NONE = "␣"
# The rows E, D, C and B of each layout: the keys alone, with Shift, with Option, with both. ␣: nothing to type, not known,
# or a second way that would only be in the way. The last line names the accents that wait for a letter, again for the
# keys alone, with Shift, with Option and with both. If one of them has two keys there, the second one types it at once.
# Then the letters they make, if these are not the usual ones: without (-), with (+), or only (=).
_TABLES = r"""
ch
<1234567890'^ qwertzuiopü¨$ asdfghjklöä §yxcvbnm,.-
>+"*ç%&/()=?` QWERTZUIOPè!£ ASDFGHJKLéà °YXCVBNM;:_
≤±“#Ç[]|{}≠¿´ œ∑€®†Ω°¡øπ§‘¶ åß∂ƒ@ªº∆¬¢æ ﬁ¥≈©√∫~µ«…–
≥∞”‹⁄[]\ÒÔÚ␣^ ŒÁËÈÎÍÙıØ∏ÿ’• Åﬁﬂ‡‚·˜¯ˆ˘Æ ‰Ÿ™␣◊␣˙˚»÷—
^¨ ` ´~ ␣ -Ó

de
<1234567890ß´ qwertzuiopü+# asdfghjklöä ^yxcvbnm,.-
>!"§$%&/()=?` QWERTZUIOPÜ*' ASDFGHJKLÖÄ °YXCVBNM;:_
≤¡“¶¢[]|{}≠¿' «∑€®†Ω¨⁄øπ•±‘ å‚∂ƒ©ªº∆@œæ „¥≈ç√∫~µ∞…–
≥¬”#£ﬁ^\˜·¯˙˚ »„‰¸˝ˇÁÛØ∏°␣’ ÅÍ™ÏÌÓıˆﬂŒÆ “‡ÙÇ◊‹›˘˛÷—
´^ ` ¨~ ^

fr
<&é"'(§è!çà)- azertyuiop^$` qsdfghjklmù @wxcvbn,;:=
>1234567890°_ AZERTYUIOP¨*£ QSDFGHJKLM% #WXCVBN?./+
≤␣ë“‘{¶«¡Çø}— æÂê®†Úºîœπô€@ ‡Ò∂ƒﬁÌÏÈ¬µÙ •‹≈©◊ß~∞…÷≠
≥´„”’[å»ÛÁØ]– ÆÅÊ‚™ŸªïŒ∏Ô¥# Ω∑∆·ﬂÎÍË|Ó‰ Ÿ›⁄¢√∫ı¿•\±
^` ¨ ~ ´

it
<1234567890'ì qwertyuiopè+ù asdfghjklòà \zxcvbnm,.-
>!"£$%&/()=?^ QWERTYUIOPé*§ ASDFGHJKLç° |ZXCVBNM;:_
≤«“‘¥~‹÷´`≠¡ˆ „Ω€®™æ¨œøπ[]¶ åß∂ƒ∞∆ªº¬@# `∑†©√∫˜µ…•–
≥»”’¢‰›⁄␣␣≈¿± ‚ÀÈÌÒÆÙŒØ∏{}◊ Å¯˘˙˚¸˝˛ˇÇ∞ ı␣‡ÁÉÍÓÚ␣·—
␣ ␣ ´`ˆ¨˜ ␣

es
<1234567890'¡ qwertyuiop`+ç asdfghjklñ´ ºzxcvbnm,.-
>!"·$%&/()=?¿ QWERTYUIOP^*Ç ASDFGHJKLÑ¨ ªZXCVBNM;:_
≤|@#¢∞¬÷“”≠´‚ œæ€®†¥␣␣øπ[]} å∫∂ƒ␣™¶§␣~{ \Ω∑©√ß␣µ„…–
≥ı˝•£‰␣⁄‘’≈¸˛ ŒÆ€␣‡␣␣␣Ø∏ˆ±» Å␣∆ﬁﬂ␣¯ˇ˘˜« °‹›␣◊␣˙˚␣…—
`´ ^¨ ~ ␣

es-419
␣1234567890'¿ qwertyuiop´+} asdfghjklñ{ ␣zxcvbnm,.-
␣!"#$%&/()=?¡ QWERTYUIOP¨*] ASDFGHJKLÑ[ ␣ZXCVBNM;:_
␣␣␣␣␣␣␣␣␣␣␣␣␣ @␣␣␣␣␣␣␣␣␣␣␣␣ ␣␣␣␣␣␣␣␣␣␣␣ ␣␣␣␣␣␣␣␣␣␣␣
␣␣␣␣␣␣␣␣␣␣␣␣␣ ␣␣␣␣␣␣␣␣␣␣␣␣␣ ␣␣␣␣␣␣␣␣␣␣␣ ␣␣␣␣␣␣␣␣␣␣␣
´ ¨ ␣ ␣ -ÿŸ

pt
<1234567890'+ qwertyuiopº´\ asdfghjklç~ §zxcvbnm,.-
>!"#$%&/()=?* QWERTYUIOPª`| ASDFGHJKLÇ^ ±ZXCVBNM;:_
≤␣@€£‰¶÷[]≠§± œ∑æ®™¥†ıøπ°¨‹ åß∂ƒ˙ˇ¯„‘¸˜ §Ω«©√∫¬µ“…—
≥¡ﬁﬂ¢∞•⁄{}≈¿◊ Œ∑Æ®™¥‡˚Ø∏˚˝› Åß∆ƒ˙ˇ¯‚’˛ˆ ±Ω»©√∫¬µ”·–
´~ `^ ¨˜ ˆ -Ÿ

br-abnt2
'1234567890-= qwertyuiop´[] asdfghjklç˜ \zxcvbnm,.;
"!@#$%¨&*()_+ QWERTYUIOP`{} ASDFGHJKLÇˆ |ZXCVBNM<>:
`¹²³£¢¬¶•∑º–§ /?€®ŧ←↓→øþ´ªº æßðđ∆ħʝĸł·~ ∏Ω≈₢ʋ∫ŋµ≤≥…
’¡½¾¼⅜¨⅞×·°—± \¿€®Ŧ¥↑ıØÞ`ªº Æ§Ð◊˝Ħ&␣Łő^ ă<>©Ʋ™Ŋµ«»…
´˜ ¨`ˆ ␣ ␣ -Ñ

us
`1234567890-= qwertyuiop[]\ asdfghjkl;' §zxcvbnm,./
~!@#$%^&*()_+ QWERTYUIOP{}| ASDFGHJKL:" ±ZXCVBNM<>?
`¡™£¢∞§¶•ªº–≠ œ∑´®†¥¨ˆøπ“‘« åß∂ƒ©˙∆˚¬…æ §Ω≈ç√∫˜µ≤≥÷
`⁄€‹›ﬁﬂ‡°·‚—± Œ„´‰ˇÁ¨ˆØ∏”’» ÅÍÎÏ˝ÓÔ␣ÒÚÆ ±¸˛Ç◊ı˜Â¯˘¿
␣ ␣ `´¨ˆ˜ ␣

gb
`1234567890-= qwertyuiop[]\ asdfghjkl;' §zxcvbnm,./
~!@£$%^&*()_+ QWERTYUIOP{}| ASDFGHJKL:" ±ZXCVBNM<>?
`¡€#¢∞§¶•ªº–≠ œ∑´®†¥¨^øπ“‘« åß∂ƒ©˙∆˚¬…æ ␣Ω≈ç√∫~µ≤≥÷
Ÿ⁄™‹›ﬁﬂ‡°·‚—± Œ„‰ÂÊÁËÈØ∏”’» ÅÍÎÏÌÓÔ␣ÒÚÆ ␣ÛÙÇ◊ıˆ˜¯˘¿
␣ ␣ `´¨^~ ␣

se
<1234567890+´ qwertyuiopå¨' asdfghjklöä §zxcvbnm,.-
>!"#€%&/()=?` QWERTYUIOPÅ^* ASDFGHJKLÖÄ °ZXCVBNM;:_
≤©@£$∞§|[]≈±´ •Ωé®†µüıœπ˙~™ ␣ß∂ƒ¸˛√ªﬁøæ ¶÷≈ç‹›‘’‚…–
≥¡”¥¢‰¶\{}≠¿` °˝É√‡˜ÜˆŒ∏˚^’ ◊∑∆∫¯˘¬ºﬂØÆ •⁄␣Ç«»“”„·—
´¨ `^ ~ ␣

dk
<1234567890+´ qwertyuiopå¨' asdfghjklæø $zxcvbnm,.-
>!"#€%&/()=?` QWERTYUIOPÅ^* ASDFGHJKLÆØ §ZXCVBNM;:_
≤¡“§£∞™¶[]≠±' °∑é®†¥ü|œπ‘~@ ªß∂ƒ©«‹∆¬äö ␣Ω…ç√∫ñµ‚·–
≥¯”$¢‰˜\{}≈¿⁄ •˚ÉÂ‡ŸÜıŒ∏’^º Êˇ˘ﬁÁ»›˝ﬂÄÖ '¸˙Ç◊ËÑ˛„÷—
´¨ `^ ~ ␣

is
<1234567890ö- qwertyuiopð'+ asdfghjklæ´ °zxcvbnm,.þ
>!"#$%&/()=Ö_ QWERTYUIOPÐ?* ASDFGHJKLÆ´ ¨ZXCVBNM;:Þ
|¡@™¢‰^␣[]␣\– @∑€®°¥¨ıˆπ„~` åß∂ƒ©|∆¬…œ^ øΩ~ç√∫˜µ≤≥’
␣␣␣£€∞⁄÷{}≈≠— ¶§¿␣•␣␣ªº∏“·± Å˙˚¯˘¸˝˛ˇŒ‘ Ø␣␣Ç◊␣␣␣«»”
´° ´¨ ¨ˆ˜` ␣ +ýÝåÅ

pl
`1234567890-= qwertyuiop[]\ asdfghjkl;' §zxcvbnm,./
~!@#$%^&*()_+ QWERTYUIOP{}| ASDFGHJKL:" £ZXCVBNM<>?
`Ń™€ßį§¶•Ľľ–≠ Ō∑ę®†ī¨^óĻ„‚« ąś∂ń©ķ∆Żł…ĺ ¬żźć√ļńĶ≤≥÷
ŔŕŘ‹›řŖŗ°Š‚—Ī ő„Ę£śÁŤťÓł”’» ĄŚŽžŪÓÔūŁÚģ ¬ŻŹĆ◊űŃųÝýņ
␣ ␣ `¨^ ␣ =ôÔäöüÄÖÜ

cz
\+ěščřžýáíé=' qwertzuiopú)¨ asdfghjklů§ <yxcvbnm,.-
|1234567890%ˇ QWERTZUIOP/(` ASDFGHJKL"! >YXCVBNM?:_
␣`@#$~␣&*{}°^ ␣ėę€␣ż␣␣␣␣[]¨ ąß∂␣␣‘’␣ł;' ≤␣␣␣␣␣‚␣<>–
␣¬•≠£◊†¶÷«»␣␣ ␣ĖĘ®™Ż␣␣␣␣‹›␣ Ą∑∆␣␣“”␣Ł…␣ ≥␣␣©√␣„␣≤≥—
'¨ ˇ ¨^° ␣ =áćéíĺńóŕśúýźÁĆÉÍĹŃÓŔŚÚÝŹčďěľňřšťžČĎĚĽŇŘŠŤŽäöüÄÖÜôÔůŮ

hu
í123456789öüó qwertzuiopőúű asdfghjkléá 0yxcvbnm,.-
Í'"+!%/=()ÖÜÓ QWERTZUIOPŐÚŰ ASDFGHJKLÉÁ §YXCVBNM?:_
|&™£$‹›{[]}\≠ @ę€¶†ź¨^ŅĻ¨␣` ąß∂ń©ķ∆Ż•…^ ¬«»ć„”~Ķ–;–
ŔŕŘ#$řŖŗ™}°īĪ ļŁš®śŹ†ťĮłÝýĢ ĄżŽžŪÕÔ&Ůōˇ •<>©‚’Ųų*÷—
␣ ␣ ¨^~– ˇ =äÄôÔõÕčěňřšžČĚŇŘŠŽŤ

ro-std
\1234567890-= qwertyuiopăîâ asdfghjklșț „zxcvbnm,./
|!@#$%^&*()_+ QWERTYUIOPĂÎÂ ASDFGHJKLȘȚ ”ZXCVBNM;:?
␣˜ˇˆ˘˚˛`˙´˝¨¸ œ∑€®θ␣␣␣”π[]\ åßđƒ©˙∆˚ł;' `ƶ≈©√∫␣µ<>÷
“⁄€‹›≤≥‡°·‚—± Œ„€‰ΘÁ¨ˆ„§{}| ÅÍĐÏ˝ÓÔ␣Ł:" ~Ƶ˛©◊ı˜¥«»¿
␣ ␣ ˜ˇˆ˘˚˛`˙´˝¨¸ ␣

si
<1234567890/+ qwertyuiopšđž asdfghjklčć “zxcvbnm,.-
>!"#$%&'()=?* QWERTYUIOPŠĐŽ ASDFGHJKLČĆ ”ZXCVBNM;:_
`¡™£¢∞§¶•ªº-≠ œ∑´®†—¨^øπ[]\ åß∂ƒ©␣∆␣¬…^ ‹Ω≈ç√∫~µ≤≥÷
~⁄@‹›€ı–°·‚_± Œ„‰“‘”’ÉØ∏{}| ÅÍÎÏÌÓÔ␣ÒæÆ ›«»Ç◊Ñˆ¯Èˇ¿
␣ ␣ `´¨^~ ␣ -ÿŸ

tr
<1234567890*- qwertyuıopğü, asdfghjklşi "zxcvbnmöç.
>!'^+%&/()=?_ QWERTYUIOPĞÜ; ASDFGHJKLŞİ éZXCVBNMÖÇ:
|>£#$½§{[]}\| @∑€®†¥üiöπ¨~` æß∂ƒğ^∆¨¬´æ <Ω≈ç√∫~µ≤≥÷
Ÿ·€©‚˚˙‡°Øø—± Œ„‰ÂÊÁÜİÖ∏”’» ÆŞÎÏĞÓÔ␣ÒÚÆ ␣ÛÙÇ◊ßˆ˜¯˘¿
␣ ^ ¨~`´ ␣
"""
_USUAL = "àèìòùÀÈÌÒÙáéíóúÁÉÍÓÚâêîôûÂÊÎÔÛäëïöüÿÄËÏÖÜŸãñõÃÑÕ"
_ACCENTS = {"\u0300": "`", "\u0301": "´'", "\u0302": "^ˆ", "\u0303": "~˜", "\u0308": "¨\"", "\u030a": "°", "\u030c": "ˇ"}  # inside a letter: on a key


def _read(block):
    name, *rows = block.split()
    return name, (["".join(rows[i:i + 4]) for i in (0, 4, 8, 12)], rows[16:20], "".join(rows[20:]))


_SOURCES = dict(map(_read, _TABLES.strip().split("\n\n")))


def _like(name, accents="", **keys):
    """A layout that differs from another one in a few keys: the characters of a key alone, with Shift, with Option, with both."""
    layers, waiting, letters = _SOURCES[name]
    layers = [list(layer) for layer in layers]
    for key, chars in keys.items():
        for layer, char in zip(layers, chars, strict=False):  # what is not named stays
            layer[[*_KEYS].index(key)] = char
    return layers, accents.split() or waiting, letters


_SOURCES |= {
    "at": _SOURCES["de"],
    "be": _SOURCES["fr"],
    "ch-fr": _like("ch", D11="èü", C10="éö", C11="àä"),
    "us-intl": _like("us", "`' ~^\" `´¨ ␣", E06="6^", D08="iI␣", B06="nN␣"),
    "nl": _like("gb", E03="3#£"),
    "no": _like("se", E02="2\"™®", E04="4$€", E12="´``␣", D04="rR␣␣", D13="@*'␣", C10="øØöÖ", C11="æÆäÄ", B00="'§€Ÿ"),
    "fi": _SOURCES["se"],
    "cz-qwerty": _like("cz", D06="yY␣␣", B01="zZżŻ"),
    "sk": _like("cz", "' ˇ ¨^° ␣", E02="ľ", E05="ť", D12="ä", D13="ň)", C10="ô"),
    "ro": _like("us", "␣ ␣ ´`¨ˆ˜ ␣", E00="îÎșȘ", E05="5%∞«", E06="6^§»", D06="yY`", D09="oO“”", D11="ăĂ[{", D12="âÂ]}", D13="țȚ\\|", C03="dD∂`",
                C11="'\"‘’", B00="șȘ`~", B07="mMµ¥"),
    "hr": _like("si", E07="7/", E11="'?", D06="zZ", B01="yY"),
}
_SOURCES |= {"br": _SOURCES["us-intl"], "sk-qwerty": _like("sk", D06="yY␣␣", B01="zZżŻ")}


def _count(presses):
    return sum(1 + mods.bit_count() for _, mods in presses)


def _keys(layers, accents):
    """-> {(code, modifiers): character}, and the same for the accents that wait for a letter."""
    chars, waiting = {}, {}
    for mods, layer, wait in zip(_LAYERS, layers, accents, strict=True):
        for code, char in zip(_KEYS.values(), layer, strict=True):
            if char in wait and char != _NONE:
                waiting[code, mods] = char
                wait = wait.replace(char, "")
            elif char != _NONE:
                chars[code, mods] = char
    return chars, waiting


def _ways(layers, accents, letters):
    """-> {character: (code, modifiers)}, {character: [accent, letter]}. The way with the fewest keys; if two are equal, the accent."""
    # The first of several keys counts, so a dict is filled from the end. In a chat, Enter alone sends the message.
    chars, waiting = ({char: key for key, char in reversed(some.items())} for some in _keys(layers, accents))
    table, dead = {**chars, " ": (NAMED["space"], 0), "\t": (NAMED["tab"], 0), "\n": (NAMED["enter"], SHIFT)}, {}
    usual, own = {*_USUAL}, {*letters[1:]}
    made = {"": usual, "+": usual | own, "-": usual - own, "=": own}[letters[:1]]
    for char in (*waiting, *sorted(made)):
        letter, accent = (" ", char) if char in waiting else unicodedata.normalize("NFD", char)
        ways = [[waiting[a], table[letter]] for a in _ACCENTS.get(accent, accent) if a in waiting]
        way = min(ways, key=_count, default=None)
        if way and (char not in table or _count(way) <= _count([table[char]])):
            dead[char] = way
            table.pop(char, None)
    return table, dead


LAYOUTS = {name: _ways(*source) for name, source in _SOURCES.items()}
# These only keep a line together. To the eye the plain character is the same.
_SAME = str.maketrans({"\u00a0": " ", "\u202f": " ", "\u2011": "-", "\r": None})
# What people paste from the web and not every keyboard has: the plain character does the same job.
PLAIN = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2013": "-", "\u2014": "-", "\u2026": "..."})


def chord(keys, layout="ch"):
    """«cmd+shift+3» -> (modifiers, code). The key may be missing: «cmd+»."""
    parts = keys.lower().split("+")
    if parts[-2:] == ["", ""]:
        parts[-2:] = "+"  # the plus key itself, as in «cmd++»
    *mods, key = parts
    m = 0
    for name in mods:
        if name not in MODIFIERS:
            raise ValueError(f"unknown key: {name}")
        m |= MODIFIERS[name]
    if key == "" and mods:
        return m, 0
    if key in MODIFIERS and not mods:
        return MODIFIERS[key], 0
    if key in NAMED:
        return m, NAMED[key]
    code, own = LAYOUTS[layout][0].get(key, (0, 0))
    if not code:
        raise ValueError(f"unknown key: {key}")
    if m & ~SHIFT and key.isdecimal():
        own = 0  # French and Czech digits need Shift, but Cmd+3 must not become Cmd+Shift+3, a screenshot
    return m | own, code


def _tidy(text):
    """A letter and its accent as one character, one character for a new line."""
    return unicodedata.normalize("NFC", text).translate(_SAME)


def can_type(text, layout="ch"):
    """Whether the layout has a key, or an accent and a letter, for every character."""
    table, dead = LAYOUTS[layout]
    return all(char in table or char in dead for char in _tidy(text))


def split(text, layout="ch"):
    """-> [(part, whether it can be typed)] in order. What belongs together stays in one part, such as an emoji of several code points."""
    pieces = []
    for char in text:
        if pieces and unicodedata.category(char)[0] == "M":
            pieces[-1] += char  # an accent, or the mark that makes an emoji of a digit
        else:
            pieces.append(char)
    return [("".join(some), typed) for typed, some in groupby(pieces, lambda piece: can_type(piece, layout))]


def _reports(presses):
    """[(code, modifiers)] of the keys, one after the other -> what the keyboard sends, [(modifiers, code)].

    The shortest sequence iOS reads without errors: a key is only let go when the same one follows or a modifier
    is involved. Without any pause, 8 of 8 random texts with 114 different characters arrived complete.
    """
    reports, last = [], 0
    for code, mods in presses:
        if last and (mods or last == code):
            reports.append((0, 0))
        if mods:  # press the modifier first and let it go last, like a hand does
            reports += [(mods, 0), (mods, code), (mods, 0), (0, 0)]
            last = 0
        else:
            reports.append((0, code))
            last = code
    return [*reports, (0, 0)] if last else reports


def _together(presses, most):
    """The same with up to so many new keys in one report: [(modifiers, code or several codes)]. Nobody has tried yet whether iOS reads it without errors.

    The keys of a report go up in number: iOS may take them in the order of the report or in that of their numbers, as the driver does
    that Apple has published (ADR 38), and then both are the same. A modifier stays down as long as the next keys need it too.
    """
    reports, held, down, before = [], 0, (), ()  # before: what was down until this report, and is no new key in it
    for i, (code, mods) in enumerate(presses):
        if i and mods == held and len(down) < most and code > down[-1] and code not in before:
            down += (code,)
            reports[-1] = mods, down
            continue
        before = down if mods == held and code not in down else ()
        if held and mods != held:
            reports += [(held, 0), (0, 0)]
        elif i and not before:
            reports.append((held, 0))
        if mods and mods != held:
            reports.append((mods, 0))
        held, down = mods, (code,)
        reports.append((mods, down))
    return reports + [(held, 0)] * bool(held) + [(0, 0)] * bool(presses)


def typing(text, layout="ch", together=0):
    """Text -> (keyboard reports [(modifiers, code)], characters this layout cannot type). together: see _together(), 0 for the proven way."""
    table, dead = LAYOUTS[layout]
    text = _tidy(text)
    if any(ord(char) in PLAIN and not can_type(char, layout) for char in text):
        text = text.translate(PLAIN)  # all of them: a text with „ and " mixed looks broken
    presses, skipped = [], []
    for char in text:
        if char in table:
            presses.append(table[char])
        elif char in dead:
            presses += dead[char]
        else:
            skipped.append(char)
    return _together(presses, together) if together else _reports(presses), skipped


def _presses(line):
    letters, presses = LAYOUTS["ch"][0], []
    for part in line.split():
        presses += [letters[c] for c in part] if part.isalpha() else [(_KEYS[part[-3:]], SHIFT * ("s" in part) | ALT * ("o" in part))]
    return tuple(presses)


# What is typed to find the layout: words of letters that every layout has on the same keys, and between them keys that
# differ, by their place, s with Shift, o with Option. Without such words Windows reads nothing at all in 40 % of the
# lines. Any two layouts differ in at least two of the first four lines, so one line that is read wrongly never decides.
# The last two are only typed if one could not be read.
_LINES = [_presses(line) for line in (
    "euro oE03 D11 u C11 o sport", "euro D12 o sD11 o sC11 o sport", "euro soE02 sE03 o B01 sport", "euro oE02 D06 E02 sport",
    "euro D11 u sC11 o D12 u sD06 sport", "euro sB08 oE02 oE03 sport")]
# Signs that the recognition confuses, or that iOS puts in place of others.
_ALIKE = str.maketrans("´`’‘‚‹›“”„˝«»06|1iı", "'''''''\"\"\"\"\"\"oollll")
# What else it reads for characters it does not know well, as patterns. Often £ is swallowed by the next letter.
_READ_AS = {
    "'": "[l,]", '"': "ll", "[": "c", "]": "l", "£": "[ef]?", "§": "[s5]", "¶": "f?l|ll|q", "º": "[eqg]", "°": "o", "½": "l?h|%", "®": "@", "™": "m",
    "·": "•", "•": "e", "ð": "[od]", "đ": "d", "è": "&", "ò": "b", "ú": "[ea]", "î": "t", "ğ": "[oaec]", "š": "[oqeg5ß]", "ć": "[eo]", "ț": "!", "ř": "k",
    "ľ": "l'|r",
}
PATIENCE = 1.0  # s until the picture shows what the keys have done


def _fold(text):
    """Without accents, capitals and spaces: the recognition gets those wrong, and iOS changes them."""
    text = unicodedata.normalize("NFKD", text.translate(_ALIKE)).lower()
    return "".join(c for c in text if not unicodedata.combining(c) and not c.isspace()).translate(_ALIKE)


@cache
def _look(name, line):
    """A pattern for what the recognition reads when this layout has typed the line."""
    (chars, waiting), pattern = _keys(*_SOURCES[name][:2]), ""
    for key, after in pairwise((*line, None)):
        char = chars.get(key, "").translate(_ALIKE).lower()
        if char:
            pattern += f"(?:{re.escape(_fold(char))}|{_READ_AS.get(char, '(?!)')})"
        elif key not in waiting or chars.get(after) not in ("o", "u"):  # an accent on a vowel is not compared
            pattern += ".{0,2}"  # nobody knows
    return re.compile(pattern)


def _empty(text):
    return text == ""


async def _until(wanted, read):
    """-> (what wanted finds in the text of the field, this text) as soon as it finds something: the picture comes later than the keys."""
    end = time.monotonic() + PATIENCE
    while not (found := wanted(text := await read())) and time.monotonic() < end:
        await asyncio.sleep(0.02)
    return found, text


async def _try(line, type_raw, read):
    """Types a line and deletes it again. -> the layouts it looks like, None if something stays in the field or it has disappeared."""
    def fitting(text):
        seen = _fold(text or "")
        return [name for name in LAYOUTS if _look(name, line).search(seen)]

    async def delete():
        await type_raw(_reports([(NAMED["backspace"], 0)] * len(line)))
        return (await _until(_empty, read))[1]

    text = ""
    try:
        await type_raw(_reports(line))
        fit, text = await _until(fitting, read)
    finally:
        if text is not None:  # without the field, Backspace would delete something in another one, such as a draft
            text = await delete() and await delete()
    return fit if text == "" else None


async def detect(type_raw, read):
    """The layout of the iPhone, or None if that is not sure. Of several names for the same layout it is the first one.

    The cursor has to stand in an empty text field, and that is empty again afterwards. Enter is never pressed.
    type_raw(reports) sends what typing() gives. read() says what stands in the field now: "" for nothing at all, None if
    there is no field any more. Then no other key is sent.
    """
    if not (await _until(_empty, read))[0]:
        return None  # deleting would take somebody's text away
    against, unread = dict.fromkeys(LAYOUTS, 0), 0
    for line in _LINES:
        fit = await _try(line, type_raw, read)
        unread += not fit
        if fit is None or unread > 1:  # once the recognition may be wrong, twice it is a layout that is not in the tables
            return None
        for name in against:
            against[name] += bool(fit) and name not in fit
        first, *others = [name for name in against if against[name] < 2] or [None]
        if first and not against[first] and all(LAYOUTS[name] == LAYOUTS[first] for name in others):
            return first
    return None
