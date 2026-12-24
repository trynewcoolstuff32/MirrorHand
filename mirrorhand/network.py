# SPDX-License-Identifier: FSL-1.1-MIT
"""The networks this PC is in, and how Windows rates them. Changes nothing in Windows, needs no administrator.

    network.read()             -> [Net]
    network.at(address)        -> the Net in which this PC has this address, None if there is none
    network.kept("allowed")    -> ids of the public networks in which the person wants the shortcut all the same
    network.kept("told")       -> ids of those of which they have heard that others can listen in
    network.keep(what, net)    puts this one there. With False as well, it takes it away
"""

import contextlib
import ctypes
import ctypes.wintypes as W
import re
import uuid
from dataclasses import dataclass
from functools import cache

from mirrorhand import store

FILE = "networks.json"
PUBLIC, PRIVATE, DOMAIN = 0, 1, 2  # how Windows rates a network
TUNNELS = {23, 53, 131}  # kinds of network adapters
VPN = re.compile(r"vpn|\btap-|\btun\b|wireguard|wintun|anyconnect|pangp|juniper|zerotier|tailscale", re.I)


@dataclass(frozen=True)
class Net:
    """A network adapter of this PC."""

    name: str  # as its maker calls it
    kind: int
    address: str = ""  # empty if it is not connected
    gateway: bool = False
    network: str = ""  # as Windows shows it
    category: int = PUBLIC  # what Windows does not know counts as public there too
    id: str = ""  # by which Windows knows the network again. Its name is no proof: anybody can give their Wi-Fi the same one

    @property
    def vpn(self):
        return bool(self.address) and (self.kind in TUNNELS or bool(VPN.search(self.name)))


def at(address):
    return next((n for n in read() if n.address == address), None)


def read():
    networks, out = {}, []
    with contextlib.suppress(OSError):  # the names are a help, not a condition
        networks = _known()
    found = table(ctypes.WinDLL("iphlpapi").GetAdaptersInfo)
    place = found and ctypes.addressof(found)
    while place:
        a = _Adapter.from_address(place)
        known = networks.get(a.id.decode("ascii", "replace").upper(), ())
        out.append(Net(a.name.decode("mbcs", "replace"), a.kind, _address(a.ip), bool(_address(a.gateway)), *known))
        place = a.next
    return out


def kept(what):
    return store.load(FILE, {}).get(what, [])


def keep(what, net, yes=True):
    store.save(FILE, {**store.load(FILE, {}), what: [n for n in kept(what) if n != net.id] + [net.id] * yes})


def _known():
    """{id of the adapter: (name of its network, category, id of the network)}"""
    out = {}
    with Objects() as o:
        manager = ctypes.c_void_p()
        _ole().CoCreateInstance(NETWORK_LIST, None, 0x17, NETWORK_LIST_MANAGER, ctypes.byref(manager))
        connections = o.get(o.keep(manager), 9)
        while True:
            one, adapter, network_id, name = ctypes.c_void_p(), (ctypes.c_byte * 16)(), (ctypes.c_byte * 16)(), ctypes.c_void_p()
            o.call(connections, 8, 1, ctypes.byref(one), None)
            if not o.keep(one):
                return out
            o.call(one, 12, adapter)
            network = o.get(one, 7)
            o.call(network, 11, network_id)
            o.call(network, 7, ctypes.byref(name))
            text = ctypes.wstring_at(name) if name else ""
            ctypes.WinDLL("oleaut32").SysFreeString(name)
            out[f"{{{uuid.UUID(bytes_le=bytes(adapter))}}}".upper()] = text, o.number(network, 18), str(uuid.UUID(bytes_le=bytes(network_id)))


class _Ip(ctypes.Structure):  # IP_ADDR_STRING
    _fields_ = [("next", ctypes.c_void_p), ("address", ctypes.c_char * 16), ("mask", ctypes.c_char * 16), ("context", W.DWORD)]


class _Adapter(ctypes.Structure):  # IP_ADAPTER_INFO
    _fields_ = [("next", ctypes.c_void_p), ("combo", W.DWORD), ("id", ctypes.c_char * 260), ("name", ctypes.c_char * 132), ("length", W.UINT),
                ("mac", ctypes.c_ubyte * 8), ("index", W.DWORD), ("kind", W.UINT), ("dhcp", W.UINT), ("current", ctypes.c_void_p),
                ("ip", _Ip), ("gateway", _Ip)]  # more follows, which we do not need


def _address(ip):
    """Empty without one: only zeros, or one that Windows made up because nobody gave it any."""
    text = ip.address.decode("ascii", "replace")
    return "" if not text.strip("0.") or text.startswith("169.254.") else text


# What the doctor uses too

def table(function, *given):
    """Content of a table of Windows whose size is only known after asking. None if there is nothing to put in it."""
    size, content, nothing = W.DWORD(), None, 232
    while (error := function(content, ctypes.byref(size), *given)) in (111, 122):  # too small
        content = ctypes.create_string_buffer(size.value)
    if error not in (0, nothing):
        raise ctypes.WinError(error)
    return content


def guid(text):
    """text: without dashes, because rules.py takes the last group for a network address."""
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


NETWORK_LIST, NETWORK_LIST_MANAGER = guid("dcb00c01570f4a9b8d69199fdba5723b"), guid("dcb00000570f4a9b8d69199fdba5723b")


@cache
def _ole():
    """Windows objects work in every thread from now on. Nobody switches that off again: text recognition and Bluetooth use it too."""
    ole = ctypes.OleDLL("ole32")
    ole.CoIncrementMTAUsage(ctypes.byref(ctypes.c_void_p()))
    return ole


class Objects:
    """Objects of Windows for which none of our packages exists. Methods go by their number. What get() returned is given back at the end."""

    def __enter__(self):
        _ole()
        self.held = []
        return self

    def __exit__(self, *_):
        for thing in reversed(self.held):
            self.call(thing, 2)  # Release

    def call(self, thing, number, *given):
        kinds = [ctypes.c_uint32 if isinstance(g, int) else ctypes.c_void_p for g in given]
        methods = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(methods[number])(thing, *given)  # raises OSError

    def keep(self, thing):
        if thing:
            self.held.append(thing)
        return thing

    def get(self, thing, number, *given):
        """The object a method returns."""
        out = ctypes.c_void_p()
        self.call(thing, number, *given, ctypes.byref(out))
        return self.keep(out)

    def number(self, thing, number):
        """The number a method returns."""
        out = ctypes.c_int()
        self.call(thing, number, ctypes.byref(out))
        return out.value
