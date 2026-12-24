# SPDX-License-Identifier: FSL-1.1-MIT
"""The Bluetooth services of the iPhone in use: one connection for all of them, and one way to come back after a disconnection.

    await Line(device, Notices(on_notice), Media(on_media)).watch()

If the iPhone refuses one service, the others go on. What a service says, nobody in here understands: see notices.py and media.py.
It is the connection that the iPhone has opened to the keyboard. An iPhone that is not connected is never called.
"""

import asyncio
import contextlib
import logging
import re
import uuid
import winreg

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothConnectionStatus, BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue as Subscription,
)
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCommunicationStatus,
    GattOpenStatus,
    GattSharingMode,
    GattWriteOption,
)

from mirrorhand import store
from mirrorhand.model import PhoneError

POLL = 1.0  # s; how fast switching on or off and changing to another iPhone takes effect
PAUSES = 0.0, 1.0, 3.0, 7.0, 15.0, 30.0  # s before the next try, by the number of refusals in a row
OPEN_TIME, ANSWER_TIME, CLOSE_TIME = 30.0, 8.0, 3.0  # s
TURN, SETTLE = 2.0, 5.0  # s; see Radio.turn() and Radio.settle()
CHANGED = "the services of the iPhone have changed"
UNTRUSTED = 0x05, 0x08, 0x0F  # errors: it wants to know the PC better, or has not allowed it

# Without dashes, because rules.py takes the last group for a network address.
ANCS = uuid.UUID("7905F431B5CE4E99A40F4B1E122D00D0")  # the notifications, which only an iPhone offers
# Control characters, and those that turn the writing direction: a sender could make a text look like another one.
# And those that are drawn as nothing or as a blank, and with which an AI could hide a second text in a message that the person approves.
_INVISIBLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u200e\u200f\u2028-\u202e"
                        "\u2060-\u206f\u2800\u3164\ufeff\uffa0\ufff0-\ufffb\U000e0000-\U000e0fff]")
_JOINERS = re.compile("(?<!\\S)[\u200c\u200d\ufe00-\ufe0f]+|[\u200c\u200d\ufe00-\ufe0f]{3,}")  # an emoji and some scripts need one or two between their signs
log = logging.getLogger(__name__)


class Service:
    """What one service of the iPhone is made of, and who gets what it sends. For each kind of service there is a subclass."""

    uuid = None
    short = name = ""  # «ANCS», «notifications»
    offer = ""  # the same in a sentence: «its notifications»
    parts = ()  # those that it must have
    listens = ()  # (part, name): what to subscribe to, in this order
    code = ""  # of its errors
    hint = ""  # what the person can do if the iPhone does not let this PC in

    def __init__(self):
        self.problem = None  # PhoneError: why nothing comes although it is wanted

    def wanted(self, settings):
        """Whether the person wants it, by what stands in settings.json."""
        return True

    async def prepare(self):
        """What has to be there before the first packet. Raises PhoneError if it cannot be."""

    def begin(self, channel):
        """A session, from now to the disconnection: hear(part, data) gets each packet in the event loop, run() runs until it is cancelled."""
        raise NotImplementedError

    def over(self):
        """The session has ended."""

    def tell(self, listener, news):
        """Whatever the listener does wrong, the connection goes on."""
        try:
            listener(news)
        except Exception as e:  # not the message of the error: it could quote what the iPhone has said
            log.error("%s: the listener failed with %s", self.name, type(e).__name__)


class Broken(Exception):
    """The connection to the iPhone does not work, for all its services."""


class Line:
    """Holds the connection, and on it the services that the person wants. All methods belong into the same event loop."""

    def __init__(self, device, *services):
        """device() returns the Bluetooth id of the iPhone in use while it is connected, as in session.device_id.id, otherwise None."""
        self._device, self._services = device, services
        self._said = ""  # why there was no connection the last time, so that the log has it once

    async def watch(self):
        """Runs until it is cancelled, and comes back by itself after every disconnection."""
        rest = _Rest()
        while True:
            device, wanted = await self._wanted()
            if not wanted:
                rest = _Rest()
            elif rest.is_over():
                began = asyncio.get_running_loop().time()
                await self._hold(device, SETTLE if rest.failures > 1 else 0.0)
                rest.note(began)
            await asyncio.sleep(POLL)

    async def _wanted(self):
        """The iPhone in use, and which services the person wants of it: none without an iPhone."""
        settings = await asyncio.to_thread(store.load, "settings.json")  # in a thread: it waits if another program is writing
        device, settings = self._device(), settings if isinstance(settings, dict) else {}
        wanted = [service for service in self._services if device is not None and service.wanted(settings)]
        for service in self._services:
            if service not in wanted:
                service.problem = None
        return device, wanted

    async def _hold(self, device, settle):
        """One connection: until the iPhone is gone, another one is in use, or none of the services is wanted or works any more."""
        radio, works, rests, fresh = Radio(device), {}, {}, True  # works, rests: by service. fresh: nothing has been opened so far
        try:
            await radio.open(settle)
            self._said = ""
            while not radio.lost.done():
                now, wanted = await self._wanted()
                if now != device:
                    return
                for service in [service for service, work in works.items() if work.task.done() or service not in wanted]:
                    work = works.pop(service)
                    if work.task.done():
                        rests.setdefault(service, _Rest()).note(work.began)
                        _refused(service, work.task.exception())
                    await work.close()
                for service in wanted:
                    if service not in works and (service not in rests or works and rests[service].is_over()):
                        works[service] = _Work(radio, service, 0.0 if fresh else SETTLE)
                if not works:
                    return  # a new connection may help
                fresh = False
                await asyncio.wait({radio.lost, *(work.task for work in works.values())}, timeout=POLL, return_when=asyncio.FIRST_COMPLETED)
                if radio.is_in_doubt() and not all([await work.is_heard() for work in works.values()]):
                    radio.end(CHANGED)
            log.info("Bluetooth services: %s", radio.lost.result())
        except Broken as e:
            for service in (await self._wanted())[1]:
                service.problem = PhoneError(service.code, str(e))
            if str(e) != self._said:
                log.warning("Bluetooth services: %s", e)
            self._said = str(e)
        finally:
            await asyncio.gather(*(work.close() for work in works.values()))
            radio.close()


class _Rest:
    """How long to wait before the next try: longer after each refusal, and not at all after a session that has lasted."""

    def __init__(self):
        self.failures, self._again = 0, 0.0

    def note(self, began):
        now = asyncio.get_running_loop().time()
        self.failures = 0 if now - began > PAUSES[-1] else self.failures + 1
        self._again = now + PAUSES[min(self.failures, len(PAUSES) - 1)]

    def is_over(self):
        return asyncio.get_running_loop().time() >= self._again


class _Work:
    """A service in use: from its opening to its end."""

    def __init__(self, radio, service, settle):
        """settle: see Radio.settle(), from the moment on when it is its turn."""
        self.began, self._settle = asyncio.get_running_loop().time(), settle
        self._radio, self._service, self._channel = radio, service, Channel(radio, service)
        self.task = asyncio.create_task(self._run())

    async def _run(self):
        async with self._radio.turn():
            self._radio.settle(self._settle)
            await self._service.prepare()
            session = self._service.begin(self._channel)
            await self._channel.open(session.hear)
        self._service.problem = None
        await session.run()

    async def is_heard(self):
        """Whether what the iPhone says still arrives. One that has ended has found out by itself."""
        return self.task.done() or await self._channel.is_subscribed()

    async def close(self):
        self._service.over()
        self.task.cancel()  # has an effect after its end too: asyncio does not complain about an error that nobody has asked for
        await asyncio.wait({self.task}, timeout=CLOSE_TIME)
        await self._channel.close()


def _refused(service, error):
    if not isinstance(error, PhoneError):  # a mistake in here. Not its message: that could quote what the iPhone has said
        error = PhoneError(service.code, f"MirrorHand has made a mistake: {type(error).__name__}")
    if str(error) != str(service.problem):
        log.warning("%s: %s", service.name, error)
    service.problem = error


class Radio:
    """The connection to one iPhone, by way of Windows. Raises Broken."""

    def __init__(self, device):
        """device: see Line, or the address as 12 digits."""
        self._loop = asyncio.get_running_loop()
        self.lost = self._loop.create_future()  # says why as soon as the connection or the services are gone
        self.echoes = 0  # see settle()
        self.writing, self._opening = asyncio.Lock(), asyncio.Lock()  # one after the other: of commands that come together, the iPhone drops some
        self._id, self._device, self._undo, self._quiet, self._doubt = device, None, [], 0.0, False

    async def open(self, settle):
        with _errors_of_windows():
            async with asyncio.timeout(OPEN_TIME):
                if re.fullmatch("[0-9a-f]{12}", self._id, re.I):
                    self._device = await BluetoothLEDevice.from_bluetooth_address_async(int(self._id, 16))
                else:
                    self._device = await BluetoothLEDevice.from_id_async(self._id)
        if self._device is not None:
            self._undo.append(self._device.close)
        self._must_be_connected()
        self.settle(settle)
        # Whatever the state is by now: after a sleep of the PC, the end and the next beginning may arrive together.
        self._undo += [self.listen_to(self._device, "connection_status_changed", lambda _: self.end("the iPhone has disconnected")),
                       self.listen_to(self._device, "gatt_services_changed", self._services_changed)]

    @contextlib.asynccontextmanager
    async def turn(self):
        """To open one service after the other. But one that hangs, such as while the iPhone asks the person, holds up the next one for TURN at most."""
        def leave():
            nonlocal mine
            if mine:
                mine = False
                self._opening.release()

        mine = await self._opening.acquire()
        late = self._loop.call_later(TURN, leave)
        try:
            yield
        finally:
            late.cancel()
            leave()

    def settle(self, seconds):
        """For so long, a report of changed services does not end the connection. It means that everything has to be opened again. But if it is an
        echo of the opening itself, that would never end. So it only raises a doubt."""
        self._quiet = max(self._quiet, self._loop.time() + seconds)

    def is_in_doubt(self):
        """Whether there was such a report. Says so once, when that time is over."""
        doubt = self._doubt and self._loop.time() >= self._quiet
        self._doubt = self._doubt and not doubt
        return doubt

    async def services(self, uuid):
        return await self.call(self._device.get_gatt_services_for_uuid_async, uuid, BluetoothCacheMode.UNCACHED)

    async def call(self, function, *args):
        """Every question to the iPhone. An absent one Windows would call by itself, next to the connection that the iPhone makes to the keyboard."""
        self._must_be_connected()
        with _errors_of_windows():
            return await function(*args)

    def listen_to(self, thing, event, react):
        """Windows calls from threads of its own. react gets the content of a packet, None for other events. Returns what ends it."""
        def handler(_, args):
            data = bytes(args.characteristic_value) if event == "value_changed" else None
            with contextlib.suppress(RuntimeError):  # the loop has just ended
                self._loop.call_soon_threadsafe(react, data)
        token = getattr(thing, "add_" + event)(handler)
        return lambda: getattr(thing, "remove_" + event)(token)

    def close(self):
        """Also after an open() that has failed half way."""
        _undo(self._undo)

    def _must_be_connected(self):
        if self._device is None or self._device.connection_status != BluetoothConnectionStatus.CONNECTED:
            raise Broken("the iPhone is not connected over Bluetooth")

    def _services_changed(self, _):
        if self._loop.time() >= self._quiet:
            self.end(CHANGED)
        else:
            self.echoes, self._doubt = self.echoes + 1, True

    def end(self, why):
        if not self.lost.done():
            self.lost.set_result(why)


class Channel:
    """One service of one iPhone. Raises nothing but PhoneError, with the code of the service."""

    def __init__(self, radio, service):
        self._radio, self._service = radio, service
        self._parts, self._subscribed, self._undo = {}, [], []

    async def open(self, hear, say=lambda text: None):
        """Ends at the first step that fails. say() hears about those that worked."""
        with self._errors():
            async with asyncio.timeout(OPEN_TIME):
                parts = await self._find(say)
                self._parts = parts
                for part, name in self._service.listens:
                    self._undo.append(self._radio.listen_to(parts[part], "value_changed", lambda data, part=part: hear(part, data)))
                    result = await self._radio.call(
                        parts[part].write_client_characteristic_configuration_descriptor_with_result_async, Subscription.NOTIFY)
                    self._need(result, f"it does not let this PC subscribe to {name}")
                    self._subscribed.append(parts[part])
                    say(f"subscribed to {name}")

    async def is_subscribed(self):
        """Whether the iPhone still knows of all subscriptions that were made so far."""
        try:
            for part in self._subscribed:
                answer = await self._ask(part.uuid, "read_client_characteristic_configuration_descriptor_async")
                if answer.status != GattCommunicationStatus.SUCCESS or answer.client_characteristic_configuration_descriptor != Subscription.NOTIFY:
                    return False
        except PhoneError:
            return False
        return True

    async def write(self, part, data):
        """False if the iPhone refuses it, for example because the notification is gone."""
        async with self._radio.writing:
            result = await self._ask(part, "write_value_with_result_async", data, GattWriteOption.WRITE_WITH_RESPONSE)
        if _is_refused(result):
            return False
        self._need(result, "it takes no commands")
        return True

    async def read(self, part):
        """None if the iPhone has nothing there."""
        result = await self._ask(part, "read_value_async", BluetoothCacheMode.UNCACHED)
        if _is_refused(result):
            return None
        self._need(result, "it does not say what is there")
        return bytes(result.value)

    async def close(self):
        """Also after an open() that has failed half way."""
        try:
            for part in self._subscribed:
                with contextlib.suppress(PhoneError), self._errors():
                    async with asyncio.timeout(CLOSE_TIME):
                        await self._radio.call(part.write_client_characteristic_configuration_descriptor_with_result_async, Subscription.NONE)
        finally:
            _undo(self._undo)

    async def _ask(self, part, function, *args):
        if part not in self._parts:
            raise PhoneError(self._service.code, "the iPhone is just being connected")
        with self._errors():
            async with asyncio.timeout(ANSWER_TIME):
                return await self._radio.call(getattr(self._parts[part], function), *args)

    async def _find(self, say):
        service = self._service
        found = await self._radio.services(service.uuid)
        self._need(found, f"no answer to the question for {service.offer}")
        services = list(found.services)
        self._undo += [one.close for one in services]
        if not services:
            raise PhoneError(service.code, f"the iPhone does not offer {service.offer} to this PC{service.hint and '; ' + service.hint}")
        say(f"it offers {service.offer} ({service.short})")
        opened = await self._radio.call(services[0].open_async, GattSharingMode.SHARED_READ_AND_WRITE)
        if opened not in (GattOpenStatus.SUCCESS, GattOpenStatus.ALREADY_OPENED):
            raise PhoneError(service.code, f"Windows does not let this program in ({opened.name}); another one may use them, such as Phone Link")
        say("Windows lets this program in")
        found = await self._radio.call(services[0].get_characteristics_async, BluetoothCacheMode.UNCACHED)
        self._need(found, f"it does not list the parts of {service.short}")
        parts = {part.uuid: part for part in found.characteristics}
        there = len(set(service.parts) & parts.keys())
        if there < len(service.parts):
            raise PhoneError(service.code, f"only {there} of the {len(service.parts)} parts of {service.short} are there")
        say(f"all {there} parts of {service.short} are there")
        return parts

    @contextlib.contextmanager
    def _errors(self):
        try:
            with _errors_of_windows():
                yield
        except Broken as e:
            raise PhoneError(self._service.code, str(e)) from None

    def _need(self, result, otherwise):
        if result.status != GattCommunicationStatus.SUCCESS:
            error, hint = result.protocol_error, self._service.hint
            raise PhoneError(self._service.code, f"{otherwise}: {result.status.name}{f' 0x{error:02X}' if error else ''}"
                                                 f"{f'; {hint}' if hint and error in UNTRUSTED else ''}")


def _is_refused(result):
    """The own error codes of Apple's services: such as a notification that is gone, or nothing that could be read."""
    return result.status == GattCommunicationStatus.PROTOCOL_ERROR and 0xA0 <= (result.protocol_error or 0) <= 0xA3


@contextlib.contextmanager
def _errors_of_windows():
    try:
        yield
    except TimeoutError:
        raise Broken("no answer in time") from None
    except OSError as e:
        raise Broken(f"Windows reports 0x{(e.winerror or 0) & 0xFFFFFFFF:08X} {e.strerror}") from None


def _undo(steps):
    while steps:
        with contextlib.suppress(OSError):
            steps.pop()()


def text(data):
    """A text of the iPhone, without what could make it look like another one."""
    return visible(data.decode("utf-8", "ignore")).strip()  # ignore: the end may be cut in the middle of a letter


def visible(text):
    """Without the characters that nobody sees, and with every end of a line as \\n."""
    return _JOINERS.sub("", _INVISIBLE.sub("", "\n".join(text.splitlines())))


# ---------- Trying it out ----------


def paired():
    """Addresses of the paired iPhones, connected or not: those that have offered ANCS to Windows."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\BTHLEDevice") as key:
            names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []
    return [name.rpartition("_")[2] for name in names if name.lower().startswith(f"{{{ANCS}}}")]


@contextlib.asynccontextmanager
async def opened(device, service, say):
    """One service alone: (channel, session, packets, radio). packets gets each (part, data) that comes. Raises PhoneError."""
    radio, packets = Radio(device), []
    channel = Channel(radio, service)
    session = service.begin(channel)

    def hear(part, data):
        packets.append((part, data))
        session.hear(part, data)

    try:
        try:
            await radio.open(SETTLE)
        except Broken as e:
            raise PhoneError(service.code, str(e)) from None
        say("the iPhone is connected")
        await channel.open(hear, say)
        say("it confirms the subscriptions" if await channel.is_subscribed() else  # see Radio.settle()
            "it does not confirm the subscriptions, so MirrorHand would open everything again after a report of changed services")
        yield channel, session, packets, radio
    finally:
        await channel.close()
        radio.close()
    if radio.lost.done():
        raise PhoneError(service.code, f"in the meantime, {radio.lost.result()}")
    say("unsubscribed, and the iPhone is still connected")


async def check(what, one, devices=None, say=print):
    """Runs one(device, say) for the given iPhones or the paired ones, and tells it in sentences. Returns whether it works with one of them.

    Not while MirrorHand is running: at the end this unsubscribes, which may count for the whole PC.
    """
    devices = paired() if devices is None else devices
    say(f"paired iPhones that have offered their notifications to Windows: {len(devices)}")
    if not devices:
        say("  FAILED  connect the iPhone with this PC over Bluetooth first")
    works = False
    for n, device in enumerate(devices, 1):
        say(f"iPhone {n}")
        try:
            await one(device, lambda text: say(f"  ok      {text}"))
            works = True
        except PhoneError as e:
            say(f"  FAILED  {e.detail}")
    say(f"Result: {what} " + ("work" if works else "do not work yet"))
    return works


def main(module, tries, args):
    """The program behind «python -m mirrorhand.… --check»."""
    if args[:1] != ["--check"]:
        print(f"Usage: python -m mirrorhand.{module} --check [Bluetooth id]")
        return 2
    return 0 if asyncio.run(tries(args[1:] or None)) else 1
