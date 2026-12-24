# SPDX-License-Identifier: FSL-1.1-MIT
"""This PC as a Bluetooth keyboard with touch screen (HID over GATT), for one or more iPhones.

No mouse and no pointer: iOS misroutes Cmd, Shift and Option as soon as a device also has one and AssistiveTouch
is on. The touch screen needs «Accessibility > Zoom» on the iPhone, otherwise iOS ignores it without a word.
"""

import asyncio
import contextlib
import ctypes
import ctypes.wintypes as W
import logging
import math
import re
import uuid

from winrt.windows.devices.bluetooth import (
    BluetoothAdapter,
    BluetoothCacheMode,
    BluetoothConnectionStatus,
    BluetoothLEDevice,
    BluetoothLEPreferredConnectionParameters,
    BluetoothLEPreferredConnectionParametersRequestStatus,
)
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCharacteristicProperties as Can
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCommunicationStatus,
    GattLocalCharacteristicParameters,
    GattLocalDescriptorParameters,
    GattOpenStatus,
    GattProtectionLevel,
    GattServiceProvider,
    GattServiceProviderAdvertisingParameters,
    GattSharingMode,
    GattWriteOption,
)
from winrt.windows.devices.bluetooth.genericattributeprofile import GattServiceProviderAdvertisementStatus as AdvertisementStatus
from winrt.windows.storage.streams import DataWriter

from mirrorhand.hands import TOP
from mirrorhand.model import PhoneError, mistake

log = logging.getLogger("bluetooth")

ENCRYPTED = GattProtectionLevel.ENCRYPTION_REQUIRED
HID, BATTERY = 0x1812, 0x180F
OVER = AdvertisementStatus.STOPPED, AdvertisementStatus.ABORTED
INPUT, OUTPUT = 1, 2
MODEL = re.compile(r"(iPhone|iPad|iPod)\d+,\d+")
MODEL_TIME = 10.0  # s
ANSWER = 2.0  # s for Windows to answer. Then it is asked once more
SLOW = 2.0  # s after which a report that has not arrived is a reason to ask whether the iPhone is still there
SLEPT = 5.0  # s between two calls of watch() after which this PC has slept, or was so busy that it comes to the same
BACK = 8.0  # s after that in which an iPhone nearby has come back by itself
AWAY = "the iPhone is out of reach, or Bluetooth is off there"
SIZES = {"keys": (1, 8), "consumer": (3, 2), "touch": (4, 13)}  # kind of report -> (report ID, bytes)

# One finger: touching (1 bit), 7 spare bits, id, then x and y with 16 bits each.
_FINGER = [
    0x05, 0x0D, 0x09, 0x22, 0xA1, 0x02,
    0x09, 0x42, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x01, 0x81, 0x02,
    0x75, 0x07, 0x95, 0x01, 0x81, 0x03,
    0x09, 0x51, 0x75, 0x08, 0x95, 0x01, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x81, 0x02,
    0x05, 0x01, 0x09, 0x30, 0x15, 0x00, 0x26, TOP & 0xFF, TOP >> 8, 0x75, 0x10, 0x95, 0x01, 0x81, 0x02,
    0x09, 0x31, 0x81, 0x02,
    0xC0,
]
# The iPhone remembers this description: after a change it may have to forget the PC and pair again.
REPORT_MAP = bytes([
    # Keyboard, report ID 1: modifiers, spare byte, five lamps (output), six keys
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x01,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
    0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01, 0x29, 0x05, 0x91, 0x02, 0x95, 0x01, 0x75, 0x03, 0x91, 0x01,
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,
    0xC0,
    # Consumer control (Home, volume, brightness), report ID 3
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x03,
    0x15, 0x00, 0x26, 0xFF, 0x03, 0x19, 0x00, 0x2A, 0xFF, 0x03, 0x75, 0x10, 0x95, 0x01, 0x81, 0x00,
    0xC0,
    # Touch screen with two fingers, report ID 4, structure as in IceScreen Touch (MIT, see THIRD_PARTY.md)
    0x05, 0x0D, 0x09, 0x04, 0xA1, 0x01, 0x85, 0x04,
    *(_FINGER * 2),
    0x05, 0x0D, 0x09, 0x54, 0x15, 0x00, 0x25, 0x02, 0x75, 0x08, 0x95, 0x01, 0x81, 0x02,
    0xC0,
])


def full_speed():
    """Windows slows down programs without a window in front and stretches short pauses to 16 to 31 ms."""
    class Throttling(ctypes.Structure):
        _fields_ = [("version", W.ULONG), ("control", W.ULONG), ("state", W.ULONG)]

    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = W.HANDLE
    k.SetProcessInformation.argtypes = W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD
    k.SetPriorityClass.argtypes = W.HANDLE, W.DWORD
    me = k.GetCurrentProcess()
    ctypes.windll.winmm.timeBeginPeriod(1)
    for control in (0x1 | 0x4, 0x1):  # neither slower computing nor a coarse clock; Windows 10 only knows the first
        off = Throttling(1, control, 0)
        if k.SetProcessInformation(me, 4, ctypes.byref(off), ctypes.sizeof(off)):
            break
    k.SetPriorityClass(me, 0x80)  # high: it needs little, but at once. On a busy PC a finger else stayed down three times as long


def _uuid(short):
    return uuid.UUID(f"0000{short:04x}-0000-1000-8000-00805f9b34fb")


def _buffer(data):
    w = DataWriter()
    w.write_bytes(bytes(data))
    return w.detach_buffer()


def _leave(question):
    """Nobody waits for this task of winrt any more. Cancelled, it still goes on until Windows has ended it."""
    question.cancel()
    question.add_done_callback(lambda late: late.cancelled() or late.exception())  # else its mistake would be told, with the id in it


async def _answer(ask, tries=3):
    """Now and then Windows needs 40 s for an answer that it gives at once if it is asked again. Seen by Brevdue (MIT). Raises TimeoutError."""
    asked = []
    try:
        for _ in range(tries):
            asked.append(asyncio.ensure_future(ask()))
            if done := (await asyncio.wait(asked, timeout=ANSWER, return_when=asyncio.FIRST_COMPLETED))[0]:
                return done.pop().result()
        raise TimeoutError("Windows does not answer")
    finally:
        for question in asked:
            _leave(question)


async def _model(device):
    """What this iPhone writes about itself in its Device Information Service. Raises LookupError if it does not."""
    # Whoever takes reports is paired already, so there is nothing to pair. Reports are notifications: they do not wait for the answer to a question.
    # The iPhone has made the connection, and self.links keeps the device open: closing the service does not end it.
    services = []

    async def ask(question, *what):
        if device.connection_status != BluetoothConnectionStatus.CONNECTED:
            raise LookupError("it is out of reach")  # Windows would call it by itself
        answer = await question(*what, BluetoothCacheMode.UNCACHED)
        if answer.status != GattCommunicationStatus.SUCCESS:
            raise LookupError(f"Bluetooth status {answer.status.name}, protocol error {answer.protocol_error}")
        return answer

    try:
        services += (await ask(device.get_gatt_services_for_uuid_async, _uuid(0x180A))).services
        if not services:
            raise LookupError("no such service")
        opened = await services[0].open_async(GattSharingMode.SHARED_READ_ONLY)
        if opened not in (GattOpenStatus.SUCCESS, GattOpenStatus.ALREADY_OPENED):
            raise LookupError(f"Windows does not open the service: {opened.name}")
        parts = list((await ask(services[0].get_characteristics_for_uuid_async, _uuid(0x2A24))).characteristics)
        if not parts:
            raise LookupError("no such characteristic")
        model = bytes((await ask(parts[0].read_value_async)).value).decode("ascii", "replace")
        if not MODEL.fullmatch(model):
            raise LookupError("not the name of a model")
        return model
    finally:
        for service in services:
            with contextlib.suppress(OSError):
                service.close()


class Bluetooth:
    """on_change() is called in the event loop whenever an iPhone connects or goes, or its model becomes known.
    None gets anything before use() has named it."""

    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.loop = asyncio.get_running_loop()
        self.providers, self.channels = [], {}
        self.clients = {kind: {} for kind in SIZES}  # kind -> {device id: client}, in the order they came
        self.mine = None  # the one that gets the reports, also while it is out of reach
        self.told = []  # here() at the last on_change()
        self.round = 0  # of create(): events of services that have ended do not count any more
        self.lamps = 0
        self.links = {}  # device id -> (device, request for short intervals); both have to stay in memory
        self.unwatched = set()  # device ids for which the log says already that Windows does not find the device
        self.away = set()  # device ids Windows still counts as listening, although the iPhone is out of reach
        self.models = {}  # device id -> "iPhone14,8", as AirPlay calls it too; without those that do not say it
        self.asked = set()  # device ids that were asked for their model, whatever came of it
        self.tasks = set()
        self.reports = 0
        self.waiting = {}  # reports that have not arrived yet: what _give_up() sets, so that nobody waits any more -> (device id, since when)
        self.clock = self.loop.time
        self.watched, self.due = self.clock(), math.inf  # when watch() was called last, and when somebody has to be back after a sleep
        self.checked = set()  # device ids that are being asked whether they are still there
        self.dead = False  # Windows has not noticed that a connection is over. Only new services help

    # What the rest of the program needs

    def device(self):
        """Id of the iPhone that gets the reports, None without one."""
        return self.mine if self.mine in self.here() else None

    def touch(self):
        """Whether this iPhone knows the touch screen as well. One that was paired with an older version does not, until its Bluetooth was off."""
        return self.device() in self.clients["touch"]

    def here(self):
        """Ids of all iPhones that are connected, in the order they came."""
        return [i for i in self.clients["keys"] if i not in self.away]

    def use(self, device):
        """From now on this one of here() gets the reports, or nobody. The one before lets go of everything."""
        before, self.mine = self.mine, device
        if before != device and before in self.here():
            self._later(self._let_go(before))

    def _changed(self):
        """The same news comes several times in a row, once for each kind of report."""
        if (here := self.here()) != self.told:
            self.told = here
            self.on_change()

    async def _let_go(self, device):
        """No finger and no key stays down on an iPhone that is not in use any more."""
        for kind, (_, size) in SIZES.items():
            if client := self.clients[kind].get(device):
                with contextlib.suppress(OSError):
                    await self.channels[kind].notify_value_for_subscribed_client_async(_buffer(bytes(size)), client)

    async def send(self, kind, data):
        device = self.device()
        client = self.clients[kind].get(device)
        if client is None:
            if kind == "touch" and device:
                raise PhoneError("NO_TOUCH", "the iPhone does not know the touch screen yet: turn Bluetooth on the iPhone off and on")
            raise PhoneError("NO_BLUETOOTH", "the iPhone is not connected: check Bluetooth on the iPhone")
        report = asyncio.ensure_future(self.channels[kind].notify_value_for_subscribed_client_async(_buffer(data), client))
        gone = self.loop.create_future()
        self.waiting[gone] = device, self.clock()
        try:
            await asyncio.wait((report, gone), return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            _leave(report)
            await asyncio.wait((report, gone), return_when=asyncio.FIRST_COMPLETED)  # the next report must not overtake it
            raise
        finally:
            del self.waiting[gone]
        if not report.done():  # left alone, Windows waits for up to a minute
            _leave(report)
            raise PhoneError("NO_BLUETOOTH", AWAY)
        result = report.result()
        if result.status != 0:  # without this check a silent failure would look like success
            self._link_changed(device)
            if device in self.away:
                raise PhoneError("NO_BLUETOOTH", AWAY)
            raise PhoneError("NOT_DELIVERED", f"Bluetooth status {result.status}, protocol error {result.protocol_error}")
        self.reports += 1

    def watch(self):
        """The service calls this about once a second. Windows may go on calling a connection alive that is over, above all after this PC has slept.
        Then the iPhone does not come back by itself, because for Windows it is there."""
        now, before, self.watched = self.clock(), self.watched, self.clock()
        if self.clients["keys"].keys() - self.links.keys():
            self._later(self._speed_up(set(self.clients["keys"])))
        doubtful = {device for device, since in self.waiting.values() if now - since > SLOW}
        if self.providers and now - before > SLEPT:
            log.info("this PC has slept")
            self.due, doubtful = now + BACK, self.here()
        for i in doubtful:
            self._later(self._check(i))
        if now >= self.due:
            self.due = math.inf
            if not self.here():
                self._start_again("nobody has come back after the sleep")

    def status(self):
        """For the diagnosis."""
        here = {kind: len(set(clients) - self.away) for kind, clients in self.clients.items()}
        out = {"keyboard": here["keys"], "touch": here["touch"], "reports": self.reports,
               "advertising": [p.advertisement_status.name for p in self.providers]}
        for device, _ in filter(None, self.links.values()):
            with contextlib.suppress(OSError, AttributeError):  # just disconnected
                p = device.get_connection_parameters()
                out["radio"] = {"interval_ms": p.connection_interval * 1.25, "skipped": p.connection_latency}
        return out

    # Events arrive on a thread of Windows; everything else happens in the event loop.

    def _later(self, work):
        def start():
            task = asyncio.ensure_future(work)
            self.tasks.add(task)  # without a reference Python may drop the task half-way
            task.add_done_callback(self.tasks.discard)

        self.loop.call_soon_threadsafe(start)

    def _on_request(self, answer):
        def handler(_, args):
            deferral = args.get_deferral()

            async def respond():
                try:
                    if request := await args.get_request_async():
                        answer(request)
                except OSError as e:  # on a busy PC: the iPhone has gone meanwhile, or no longer waits and will ask again
                    log.info("too late for an answer: %s", e)
                finally:
                    deferral.complete()

            self._later(respond())

        return handler

    def _on_read(self, value):
        return self._on_request(lambda request: request.respond_with_value(_buffer(value())))

    def _on_write(self, keep=lambda data: None):
        def answer(request):
            keep(bytes(request.value) if request.value else b"")
            if request.option == GattWriteOption.WRITE_WITH_RESPONSE:
                request.respond()

        return self._on_request(answer)

    def _on_clients(self, kind):
        def handler(channel, _, round=self.round):
            now = {c.session.device_id.id: c for c in channel.subscribed_clients}
            self.loop.call_soon_threadsafe(self._clients_changed, kind, now, round)

        return handler

    def _clients_changed(self, kind, now, round):
        if round != self.round:
            return
        before = self.clients[kind]
        self.clients[kind] = {**{i: now[i] for i in before if i in now}, **{i: c for i, c in now.items() if i not in before}}
        if now.keys() != before.keys():
            log.info("%s: %d connected", kind, len(now))
        if kind == "keys":  # one of the three is enough, the connection is the same
            self._later(self._speed_up(set(now)))
        self._changed()

    async def _speed_up(self, devices):
        """Ask Windows 11 for short intervals; older versions do not know the request. Idea: IceScreen Touch (MIT)."""
        for gone in set(self.links) - devices:
            del self.links[gone]
        self.away &= devices
        self.unwatched &= devices
        self._changed()  # one that was away may be back already
        for i in devices:
            if i in self.links:
                continue
            self.links[i] = None  # at once: the event often comes several times in a row
            try:
                device = await _answer(lambda i=i: BluetoothLEDevice.from_id_async(i))
                if i not in self.links:  # gone meanwhile
                    continue
                device.add_connection_status_changed(lambda *_, i=i: self.loop.call_soon_threadsafe(self._link_changed, i))
            except (OSError, AttributeError) as e:  # no answer in time, a mistake of Windows, or None instead of a device
                if i not in self.unwatched:
                    self.unwatched.add(i)
                    log.info("the iPhone cannot be watched yet: %s", type(e).__name__)
                if i in self.links and self.links[i] is None:
                    del self.links[i]  # watch() tries it again. Without the device nobody would notice that the connection is over
                continue
            self.unwatched.discard(i)
            self.links[i] = device, None
            self._link_changed(i)  # what happened before the line above is not told any more
            if i not in self.away and i not in self.asked:
                self.asked.add(i)
                self._later(self._ask_model(i, device))  # begins after the request below
            try:
                request = device.request_preferred_connection_parameters(BluetoothLEPreferredConnectionParameters.throughput_optimized)
            except (OSError, AttributeError) as e:
                log.info("no short intervals: %s", e)
                continue
            if request.status != BluetoothLEPreferredConnectionParametersRequestStatus.SUCCESS:
                log.info("short intervals refused: %s", request.status.name)
            elif i in self.links:
                self.links[i] = device, request

    async def _check(self, i):
        """Asks the iPhone something that Windows cannot answer by itself."""
        device, _ = self.links.get(i) or (None, None)
        if device is None or i in self.checked:
            return
        self.checked.add(i)
        alive = False
        try:
            answer = await _answer(lambda: device.get_gatt_services_for_uuid_async(_uuid(0x180A), BluetoothCacheMode.UNCACHED), tries=2)
            alive = answer.status != GattCommunicationStatus.UNREACHABLE
            for service in answer.services or ():
                with contextlib.suppress(OSError):
                    service.close()
        except OSError as e:  # TimeoutError is one too
            log.info("the iPhone was asked whether it is there: %s", type(e).__name__)
        finally:
            self.checked.discard(i)
        if alive or (self.links.get(i) or (None, None))[0] is not device:
            return
        self._link_changed(i)  # by now Windows may know it too
        if i not in self.away:
            self.away.add(i)
            self._give_up(i)
            self._start_again("a connection is over, and Windows has not noticed it")
            self._changed()

    def _give_up(self, i):
        """What is still on its way to this one does not arrive any more."""
        for gone, (device, _) in self.waiting.items():
            if device == i and not gone.done():
                gone.set_result(None)

    def _start_again(self, why):
        """From now on works() is False, so the service calls stop() and create()."""
        log.info("the services start again: %s", why)
        self.dead = True

    async def _ask_model(self, i, device):
        try:
            async with asyncio.timeout(MODEL_TIME):
                self.models[i] = await _model(device)
        except LookupError as e:
            log.info("the iPhone does not say its model: %s", e)
        except Exception as e:  # nothing else depends on it
            log.info("the iPhone does not say its model: %s", mistake(e))
        else:
            self.on_change()

    def _link_changed(self, i):
        """Windows does not always notice that a listening iPhone has gone. The link itself tells: without it nothing arrives."""
        device, _ = self.links.get(i) or (None, None)
        away = device is not None and device.connection_status != BluetoothConnectionStatus.CONNECTED
        if away == (i in self.away):
            return
        log.info("the iPhone is out of reach" if away else "the iPhone is back")
        if away:
            self.away.add(i)
            self._give_up(i)
        else:
            self.away.discard(i)
            del self.links[i]  # short intervals count for one connection
            self._later(self._speed_up(set(self.clients["keys"])))
        self._changed()

    # The services

    async def _service(self, short):
        r = await GattServiceProvider.create_async(_uuid(short))
        if r.error != 0:
            raise PhoneError("BLUETOOTH_REFUSED", f"service {short:04x}: error {r.error}")
        self.providers.append(r.service_provider)
        return r.service_provider.service

    async def _channel(self, service, short, can, value=None, read=ENCRYPTED):
        p = GattLocalCharacteristicParameters()
        p.characteristic_properties, p.read_protection_level, p.write_protection_level = can, read, ENCRYPTED
        if value is not None:
            p.static_value = _buffer(value)
        r = await service.create_characteristic_async(_uuid(short), p)
        if r.error != 0:
            raise PhoneError("BLUETOOTH_REFUSED", f"characteristic {short:04x}: error {r.error}")
        return r.characteristic

    async def _report(self, service, number, kind, can, value):
        c = await self._channel(service, 0x2A4D, can)
        c.add_read_requested(self._on_read(value))
        p = GattLocalDescriptorParameters()
        p.static_value, p.read_protection_level = _buffer([number, kind]), ENCRYPTED
        r = await c.create_descriptor_async(_uuid(0x2908), p)
        if r.error != 0:
            raise PhoneError("BLUETOOTH_REFUSED", f"report {number}: error {r.error}")
        return c

    async def create(self):
        """Set up the services. No device sees them before advertise()."""
        adapter = await BluetoothAdapter.get_default_async()
        if adapter is None:
            raise PhoneError("BLUETOOTH_OFF", "this PC has no Bluetooth, or it is turned off")
        if not adapter.is_peripheral_role_supported:
            raise PhoneError("BLUETOOTH_REFUSED", "this Bluetooth adapter cannot act as a keyboard")
        battery = await self._service(BATTERY)
        c = await self._channel(battery, 0x2A19, Can.READ | Can.NOTIFY, read=GattProtectionLevel.PLAIN)
        c.add_read_requested(self._on_read(lambda: bytes([100])))

        hid = await self._service(HID)
        await self._channel(hid, 0x2A4A, Can.READ, [0x11, 0x01, 0x00, 0x02])  # HID 1.11, normally connectable
        await self._channel(hid, 0x2A4B, Can.READ, REPORT_MAP)
        c = await self._channel(hid, 0x2A4C, Can.WRITE_WITHOUT_RESPONSE)  # control point
        c.add_write_requested(self._on_write())
        c = await self._channel(hid, 0x2A4E, Can.READ | Can.WRITE_WITHOUT_RESPONSE)  # protocol mode: reports
        c.add_read_requested(self._on_read(lambda: bytes([1])))
        c.add_write_requested(self._on_write())
        for kind, (number, size) in SIZES.items():
            self.channels[kind] = c = await self._report(hid, number, INPUT, Can.READ | Can.NOTIFY, lambda size=size: bytes(size))
            c.add_subscribed_clients_changed(self._on_clients(kind))
        c = await self._report(hid, 1, OUTPUT, Can.READ | Can.WRITE | Can.WRITE_WITHOUT_RESPONSE, lambda: bytes([self.lamps]))
        c.add_write_requested(self._on_write(lambda data: setattr(self, "lamps", data[0] if data else 0)))

    def works(self):
        """False before create(), and after Bluetooth was turned off: Windows then ends the services for good. Also if watch() has found a dead
        connection."""
        return bool(self.providers) and not self.dead and all(p.advertisement_status not in OVER for p in self.providers)

    def advertise(self):
        for i, provider in enumerate(self.providers):
            p = GattServiceProviderAdvertisingParameters()
            p.is_connectable = True
            p.is_discoverable = i == len(self.providers) - 1  # only the keyboard fits into the packet
            provider.start_advertising_with_parameters(p)
        self.watched = self.clock()  # all this has taken a while
        log.info("this PC is visible as a keyboard")

    def stop(self):
        for provider in self.providers:
            with contextlib.suppress(OSError):
                provider.stop_advertising()
        self.providers, self.channels, self.dead, self.due = [], {}, False, math.inf
        for device, _ in self.waiting.values():
            self._give_up(device)
        self.round += 1
        for kind in SIZES:
            self._clients_changed(kind, {}, self.round)
