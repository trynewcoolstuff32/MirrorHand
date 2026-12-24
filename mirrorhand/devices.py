# SPDX-License-Identifier: FSL-1.1-MIT
"""The iPhones this PC knows: name, model with its display, keyboard layout, and which one is in use.

One iPhone shows up under two identifiers, one over Bluetooth and one over AirPlay; in_use() puts them together.
Others could track the iPhone with them, so they stay in the file. Everyone else gets a short random id.
"""

import contextlib
import copy
import ctypes
import logging
import msvcrt
import secrets
import time
from dataclasses import asdict, dataclass
from typing import NamedTuple

from mirrorhand import store
from mirrorhand.model import PhoneError

FILE = "devices.json"
# Of the keyboard, as in keymap.py
LAYOUT_NAMES = {
    "ch": ("Swiss German", "Deutsch (Schweiz)"), "ch-fr": ("Swiss French", "Französisch (Schweiz)"), "de": ("German", "Deutsch"),
    "at": ("Austrian", "Deutsch (Österreich)"), "fr": ("French", "Französisch"), "be": ("Belgian", "Belgisch"), "nl": ("Dutch", "Niederländisch"),
    "gb": ("British", "Britisch"), "us": ("U.S.", "USA"), "us-intl": ("U.S. International", "USA international"), "it": ("Italian", "Italienisch"),
    "es": ("Spanish", "Spanisch"), "es-419": ("Latin American", "Lateinamerikanisch"), "pt": ("Portuguese", "Portugiesisch"),
    "br": ("Brazilian", "Brasilianisch"), "br-abnt2": ("Brazilian ABNT2", "Brasilianisch ABNT2"), "dk": ("Danish", "Dänisch"),
    "no": ("Norwegian", "Norwegisch"), "se": ("Swedish", "Schwedisch"), "fi": ("Finnish", "Finnisch"), "is": ("Icelandic", "Isländisch"),
    "pl": ("Polish", "Polnisch"), "cz": ("Czech", "Tschechisch"), "cz-qwerty": ("Czech QWERTY", "Tschechisch QWERTY"), "sk": ("Slovak", "Slowakisch"),
    "sk-qwerty": ("Slovak QWERTY", "Slowakisch QWERTY"), "hu": ("Hungarian", "Ungarisch"), "ro": ("Romanian", "Rumänisch"),
    "ro-std": ("Romanian Standard", "Rumänisch Standard"), "hr": ("Croatian", "Kroatisch"), "si": ("Slovenian", "Slowenisch"),
    "tr": ("Turkish QWERTY", "Türkisch QWERTY"),
}
LAYOUTS = tuple(LAYOUT_NAMES)
# The language of a keyboard of Windows -> what an iPhone begins with in that language. A guess: only the connection test finds out what is set there
_WINDOWS = {
    "0807": "ch", "100c": "ch-fr", "0407": "de", "040c": "fr", "080c": "be", "0813": "be", "0413": "nl", "0809": "gb", "1809": "gb", "0410": "it",
    "040a": "es", "080a": "es-419", "0816": "pt", "0416": "br", "0406": "dk", "0414": "no", "041d": "se", "040b": "fi", "040f": "is", "0415": "pl",
    "0405": "cz", "041b": "sk", "040e": "hu", "0418": "ro", "041a": "hr", "0424": "si", "041f": "tr",
}
PATIENCE = 2.0  # s; how long to wait for another program that is changing the file
ALONE = 60.0  # s; an iPhone that has gone for no longer may only have lost its connection for a moment
PAIRED = 8  # so many old ids of an iPhone are kept
MONTH = 30 * 86400.0  # s; then an entry goes that has only shown up on one of the two ways
log = logging.getLogger(__name__)
_last = {"data": {"active": "", "chosen": 0.0, "devices": []}, "told": False}  # what was in the file; told: that it cannot be used now is in the log


@dataclass(frozen=True)
class Display:
    """Upright. Apps measure in points, the panel has the pixels."""

    points: tuple[int, int]
    pixels: tuple[int, int]
    cutout: str  # "notch", "island" or "" for none
    radius: float | None  # of the rounded corners, in points; None: not known


@dataclass(frozen=True)
class Model:
    name: str
    displays: tuple[Display, ...]  # a foldable iPhone has two, the outer one first


# Sizes: developer.apple.com (App Store Connect, screenshot specifications) and the technical specifications on apple.com.
# Identifiers: everymac.com. Corners: not published by Apple, taken from ScreenCorners, see THIRD_PARTY.md.
_HOME = Display((375, 667), (750, 1334), "", 0)
_MINI = Display((375, 812), (1080, 2340), "notch", 44)
_NOTCH = Display((390, 844), (1170, 2532), "notch", 47.33)
_NOTCH_MAX = Display((428, 926), (1284, 2778), "notch", 53.33)
_ISLAND = Display((393, 852), (1179, 2556), "island", 55)
_ISLAND_MAX = Display((430, 932), (1290, 2796), "island", 55)
_PRO = Display((402, 874), (1206, 2622), "island", 62)
_PRO_MAX = Display((440, 956), (1320, 2868), "island", 62)
MODELS = {identifier: Model(name, tuple(displays)) for identifier, name, *displays in (
    ("iPhone12,1", "iPhone 11", Display((414, 896), (828, 1792), "notch", 41.5)),
    ("iPhone12,3", "iPhone 11 Pro", Display((375, 812), (1125, 2436), "notch", 39)),
    ("iPhone12,5", "iPhone 11 Pro Max", Display((414, 896), (1242, 2688), "notch", 39)),
    ("iPhone12,8", "iPhone SE (2nd generation)", _HOME),
    ("iPhone13,1", "iPhone 12 mini", _MINI),
    ("iPhone13,2", "iPhone 12", _NOTCH),
    ("iPhone13,3", "iPhone 12 Pro", _NOTCH),
    ("iPhone13,4", "iPhone 12 Pro Max", _NOTCH_MAX),
    ("iPhone14,2", "iPhone 13 Pro", _NOTCH),
    ("iPhone14,3", "iPhone 13 Pro Max", _NOTCH_MAX),
    ("iPhone14,4", "iPhone 13 mini", _MINI),
    ("iPhone14,5", "iPhone 13", _NOTCH),
    ("iPhone14,6", "iPhone SE (3rd generation)", _HOME),
    ("iPhone14,7", "iPhone 14", _NOTCH),
    ("iPhone14,8", "iPhone 14 Plus", _NOTCH_MAX),
    ("iPhone15,2", "iPhone 14 Pro", _ISLAND),
    ("iPhone15,3", "iPhone 14 Pro Max", _ISLAND_MAX),
    ("iPhone15,4", "iPhone 15", _ISLAND),
    ("iPhone15,5", "iPhone 15 Plus", _ISLAND_MAX),
    ("iPhone16,1", "iPhone 15 Pro", _ISLAND),
    ("iPhone16,2", "iPhone 15 Pro Max", _ISLAND_MAX),
    ("iPhone17,1", "iPhone 16 Pro", _PRO),
    ("iPhone17,2", "iPhone 16 Pro Max", _PRO_MAX),
    ("iPhone17,3", "iPhone 16", _ISLAND),
    ("iPhone17,4", "iPhone 16 Plus", _ISLAND_MAX),
    ("iPhone17,5", "iPhone 16e", _NOTCH),
    ("iPhone18,1", "iPhone 17 Pro", _PRO),
    ("iPhone18,2", "iPhone 17 Pro Max", _PRO_MAX),
    ("iPhone18,3", "iPhone 17", _PRO),
    ("iPhone18,4", "iPhone Air", Display((420, 912), (1260, 2736), "island", 62)),
    # The corners of the following ones are assumed to be like those of the model before.
    ("iPhone18,5", "iPhone 17e", _NOTCH),
    ("iPhone19,2", "iPhone 18 Pro", _PRO),
    ("iPhone19,3", "iPhone 18 Pro Max", _PRO_MAX),
    ("iPhone19,7", "iPhone 18 Pro Max", _PRO_MAX),
    ("iPhone19,4", "iPhone Duo", Display((466, 678), (1398, 2034), "island", None), Display((669, 951), (1878, 2670), "", None)),
)}
MEASURED = 428  # points; the width of the iPhone 14 Plus, on which all sizes and places in this program were measured


def larger(model, width, height):
    """How much larger things are on this screen than on the one they were measured on, both in units of model.WIDTH.

    iOS gives a button the same points on every iPhone, and one with fewer points across shows it on more of its width.
    model: as in MODELS. width, height: of the picture. Several answers if the model is not known, one for each width that iPhones of this shape have.
    """
    shape = max(width, height) / min(width, height)
    displays = MODELS[model].displays if model in MODELS else [d for m in MODELS.values() for d in m.displays]
    off = {d.points: abs(d.points[1] / d.points[0] - shape) for d in displays}
    return tuple(MEASURED / points for points in sorted({p[0] for p, by in off.items() if by < min(off.values()) + 0.02}, reverse=True))


def known():
    """All iPhones, oldest first, as dicts for the API: id, name, model, model_name, displays, layout, last (time.time()), active."""
    data = _read()
    return [_public(data, d) for d in data["devices"]]


def active():
    """The iPhone in use, None before the first one."""
    return next((d for d in known() if d["active"]), None)


def shown_as(key):
    """The iPhone that has this id over AirPlay, None if it is not in the list. May wait some seconds, as in_use() does."""
    data = _read()
    device = _by(data, "airplay", key)
    return device and _public(data, device)


class Use(NamedTuple):
    device: str | None  # the iPhone that gets the touches and keys, as Bluetooth calls it. None: nobody, whoever else is connected
    layout: str  # of the active iPhone
    why: str  # nobody gets anything although an iPhone is connected: it is "another" one, or it is "unclear" which one is in the picture,
    #           or the picture is "unwanted": the person has chosen another iPhone since it began
    saved: bool  # False: the file could not be used, so ask again soon


def address():
    """The Bluetooth address of the iPhone in use, empty if there is none. For the radio only: never for a client, a log or an error."""
    device = _active(_read())
    return str(device["keys"].get("bluetooth", "")) if device else ""


def in_use(here, sender=None, began=0.0, gone=(), models=None):
    """Which iPhone gets the touches and keys: the active one, and while there is a picture only if it is the one in the picture.

    here: the ids of all iPhones connected over Bluetooth, in the order they came. gone: those that were connected until now. models: id -> model
    such as «iPhone14,8», if the iPhone has said it over Bluetooth. sender: (id, name, model) over AirPlay of the one whose picture is there. Not
    before it has been let in: each new id makes a new entry, and others in the network can invent any number of them. began: time.time() when this
    picture began. Its iPhone becomes the active one, unless the person has chosen another one since then.
    The answer depends on nothing else, so it does not matter how often one asks, nor whether the last answer could be saved.
    Waits some seconds if another program is using the file, so call it from a thread and not in an event loop.
    """
    given = here, sender, began, gone, models or {}
    try:
        with _locked():
            data = _read(to_change=True)
            found = _choose(data, *given)
            store.save(FILE, data)
        _last.update(data=copy.deepcopy(data), told=False)
        return Use(*found, True)
    except OSError as e:
        if not _last["told"]:
            log.warning("%s is busy or cannot be written, this connection is not noted: %s", FILE, type(e).__name__)
        _last["told"] = True
        try:
            data = _read(to_change=True)
        except OSError:
            data = copy.deepcopy(_last["data"])  # taken for empty, it would make strangers of all iPhones
        return Use(*_choose(data, *given), False)


def change(id, values):
    """values may have "layout" and "active": True, which makes this iPhone the one in use. Returns the iPhone."""
    allowed = {"layout": LAYOUTS, "active": (True,)}
    if any(value not in allowed.get(name, ()) for name, value in values.items()):
        raise PhoneError("BAD_DEVICE", f"only layout ({', '.join(LAYOUTS)}) and active (true) can be changed")
    with _locked():
        data = _read(to_change=True)
        device = _find(data, id)
        device["layout"] = values.get("layout", device["layout"])
        if "active" in values:
            data["active"], data["chosen"] = id, time.time()
        store.save(FILE, data)
    return _public(data, device)


def forget(id):
    """Removes an iPhone. If it was the active one, the next one that connects takes its place."""
    with _locked():
        data = _read(to_change=True)
        data["devices"].remove(_find(data, id))
        store.save(FILE, data)


def _keyboard():
    """The keyboard of Windows as eight digits, the last four for its language. In a thread without a window it is the usual one of this person."""
    name = ctypes.create_unicode_buffer(9)
    ctypes.windll.user32.GetKeyboardLayoutNameW(name)
    return name.value


def _layout(data):
    """Whoever has two iPhones mostly types on both in the same way. For the first one, the PC gives a hint."""
    before = _active(data)
    return before["layout"] if before else _WINDOWS.get(_keyboard()[4:].lower(), "us")


def _choose(data, here, sender, began, gone, models):
    """The first three values of Use. Changes data."""
    now, ids, before = time.time(), {}, _active(data)  # ids: id of an entry -> the same iPhone as Bluetooth calls it
    ends = {_end(i) for i in here}
    for end in ends:
        _apart(data, now, end)
    data["devices"] = [d for d in data["devices"] if len(d["keys"]) > 1 or d is before or d["keys"].get("bluetooth") in ends or now - d["last"] < MONTH]
    for device in filter(None, (_by(data, "bluetooth", _end(i)) for i in gone)):
        device["there"] = now
    for i in here:
        device, model = _by(data, "bluetooth", _end(i)), models.get(i, "")
        if device and model and device["model"] not in ("", model):  # it was taken for the iPhone of a picture, and is another one
            del device["keys"]["bluetooth"]
            device = None
        device = device or _new(data, now, bluetooth=_end(i))
        device.update(last=now, there=now, model=device["model"] or model)
        ids[device["id"]] = i
    several = False
    if sender:
        shown, several = _shown(data, ids, now, *sender)
        if began > data["chosen"] or not _active(data):
            data["active"] = shown["id"]
    elif before and before["id"] not in ids:
        since = max(before["there"], data["chosen"])
        if later := [d for d in data["devices"] if d["id"] in ids and "airplay" not in d["keys"] and d["since"] > since]:
            data["active"] = later[-1]["id"]  # paired since the active one was here for the last time: most likely the same one once more
    if not _active(data):
        data["active"] = next(iter(ids), "")
    device, layout = ids.get(data["active"]), _layout(data)
    if sender and data["active"] != shown["id"]:
        return None, layout, "unwanted"
    if device or not here:
        return device, layout, ""
    return None, layout, "unclear" if several else "another"


def _shown(data, ids, now, key, name, model):
    """(the iPhone in the picture, whether several of those connected could be the same one)

    Bluetooth calls every iPhone «iPhone». So the two belong together only if there is exactly one that it can be: it has never shown a screen,
    has been paired since the one in the picture was here for the last time, and does not say that it is another model."""
    name, model = ("".join(c for c in text if c.isprintable())[:64] for text in (name, model))
    shown, several = _by(data, "airplay", key), False
    if not shown or shown["id"] not in ids:
        since = shown["there"] if shown and "bluetooth" in shown["keys"] else -1
        maybe = [d for d in data["devices"] if "airplay" not in d["keys"] and d["since"] > since and now - d["there"] < ALONE
                 and (not model or d["model"] in ("", model))]
        several = len(maybe) > 1 and any(d["id"] in ids for d in maybe)
        twin = maybe[0] if len(maybe) == 1 and maybe[0]["id"] in ids else None
        if twin and shown:  # one entry is enough
            shown["was"] = [*shown["was"], *filter(None, [shown["keys"].get("bluetooth")])][-PAIRED:]
            shown["keys"]["bluetooth"], shown["there"], ids[shown["id"]] = twin["keys"]["bluetooth"], now, ids.pop(twin["id"])
            data["devices"].remove(twin)
            data["active"] = shown["id"] if data["active"] == twin["id"] else data["active"]
        elif twin:
            shown = twin
            shown["keys"]["airplay"] = key
        shown = shown or _new(data, now, airplay=key)
    shown.update(last=now, name=name if name not in ("", "iPhone") else shown["name"], model=model or shown["model"])
    return shown, several


def _apart(data, now, end):
    """An iPhone that is paired again never comes back under its old id. So if one of these does, it was another iPhone that has got its place in
    _shown(). After one such change it is clear which one: the old one gets its place back. After several, both have to show anew who they are."""
    device = next((d for d in data["devices"] if end in d["was"]), None)
    if device:
        strangers, clear = [device["keys"].pop("bluetooth", None)], device["was"] == [end]
        device["was"] = []
        if clear:
            device["keys"]["bluetooth"] = end
        else:
            strangers.append(end)
        for key in filter(None, strangers):
            _new(data, now, bluetooth=key).update(since=device["there"], there=device["there"])  # not since now: it was not paired just now


def _end(i):
    """The part of a Bluetooth id that stands for the iPhone, without the address of the PC's own adapter."""
    return i.rpartition("-")[2] if i.startswith("BluetoothLE#") else i


def _new(data, now, **keys):
    data["devices"].append({"id": secrets.token_hex(4), "name": "", "model": "", "layout": _layout(data), "keys": keys, "was": [],
                            "last": now, "since": now, "there": 0.0})
    return data["devices"][-1]


def _by(data, channel, key):
    return next((d for d in data["devices"] if d["keys"].get(channel) == key), None)


def _active(data):
    return next((d for d in data["devices"] if d["id"] == data["active"]), None)


def _find(data, id):
    for device in data["devices"]:
        if device["id"] == id:
            return device
    raise PhoneError("NO_DEVICE", "no iPhone with this id")


def _public(data, device):
    model = MODELS.get(device["model"])
    return {
        "id": device["id"], "name": device["name"] or "iPhone", "model": device["model"], "model_name": model.name if model else "",
        "displays": [asdict(d) for d in model.displays] if model else [],
        "layout": device["layout"], "last": device["last"], "active": device["id"] == data["active"],
    }


def _read(to_change=False):
    """A damaged file counts as empty: it must not keep the iPhone from connecting. So does a busy one, unless it is about to be replaced."""
    data = store.load(FILE)
    if data is None and to_change:
        with contextlib.suppress(FileNotFoundError):
            (store.home() / FILE).read_bytes()  # raises if the file is only busy
    try:
        devices = [{"id": str(d["id"]), "name": str(d["name"]), "model": str(d["model"]), "last": float(d["last"]), "keys": dict(d["keys"].items()),
                    "layout": d["layout"] if d["layout"] in LAYOUTS else LAYOUTS[0],
                    "was": [str(key) for key in d.get("was", ())],  # what Bluetooth called it before it was paired again, as far as one can tell
                    "since": float(d.get("since", 0)),  # when it was seen for the first time
                    "there": float(d.get("there", d["last"]))} for d in data["devices"]]  # when it was last connected over Bluetooth
        return {"active": data["active"], "chosen": float(data.get("chosen", 0)), "devices": devices}  # chosen: when the person did that
    except (TypeError, KeyError, ValueError, AttributeError):
        return {"active": "", "chosen": 0.0, "devices": []}


@contextlib.contextmanager
def _locked():
    """One program at a time, otherwise two that save together lose an iPhone. Windows frees the lock when a program dies."""
    path = store.home() / (FILE + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + PATIENCE
    with path.open("wb") as file:
        while True:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.01)
        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
