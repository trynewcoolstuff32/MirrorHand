# SPDX-License-Identifier: FSL-1.1-MIT
"""An iPhone for tests without a radio: Phone takes the place of the Windows class behind which a real one would be.

What it says over a service comes from a Speaker, such as Ancs in test_notices.py. Everything goes through the names of Windows, see Names there.
"""

import asyncio
import importlib.util
import io
import logging
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    HAS_WINRT = importlib.util.find_spec("winrt.windows.devices.bluetooth") is not None
except ModuleNotFoundError:
    HAS_WINRT = False
if not HAS_WINRT:
    raise unittest.SkipTest("winrt is missing: use the venv of the project")

from winrt.windows.devices.bluetooth import BluetoothConnectionStatus
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue as Subscription,
)
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus, GattOpenStatus
from winrt.windows.storage.streams import DataWriter

from mirrorhand import gatt

OK, ERROR, AWAY = GattCommunicationStatus.SUCCESS, GattCommunicationStatus.PROTOCOL_ERROR, GattCommunicationStatus.UNREACHABLE
ID = "BluetoothLE#BluetoothLE00:15:5d:00:00:01-" + "02:11:22:33:44" + ":56"


def result(status=OK, error=None, **more):
    return SimpleNamespace(status=status, protocol_error=error, **more)


def buffer(data):
    """A real one, as Windows brings it."""
    writer = DataWriter()
    writer.write_bytes(data)
    return writer.detach_buffer()


class Part:
    """GattCharacteristic"""

    def __init__(self, speaker, uuid):
        self.speaker, self.uuid, self.handlers = speaker, uuid, {}
        self.subscription = Subscription.NONE

    def add_value_changed(self, handler):
        token = object()
        self.handlers[token] = handler
        return token

    def remove_value_changed(self, token):
        del self.handlers[token]

    async def write_client_characteristic_configuration_descriptor_with_result_async(self, value):
        await self.speaker.phone.radio()
        answer = self.speaker.subscribe(self.uuid, value.name)
        if answer.status == OK:
            self.subscription = value
        return answer

    async def read_client_characteristic_configuration_descriptor_async(self):
        await self.speaker.phone.radio()
        return result(client_characteristic_configuration_descriptor=self.subscription)

    async def write_value_with_result_async(self, data, option):
        assert option.name == "WRITE_WITH_RESPONSE"
        phone = self.speaker.phone
        lost, phone.busy = phone.busy, True
        try:
            await phone.radio()
        finally:
            phone.busy = lost
        if lost:
            return result()  # an iPhone says so of commands that come together, and forgets them
        self.speaker.written.append(bytes(data))
        return result(*self.speaker.write(self.uuid, bytes(data)))

    async def read_value_async(self, mode):
        assert mode.name == "UNCACHED"
        await self.speaker.phone.radio()
        status, value = self.speaker.read(self.uuid)
        return result(ERROR, status, value=None) if status else result(value=buffer(value))


class Opened:
    """GattDeviceService"""

    def __init__(self, speaker):
        self.speaker, self.closed = speaker, False

    async def open_async(self, mode):
        self.speaker.phone.done.append(mode.name)
        return self.speaker.access

    async def get_characteristics_async(self, mode):
        assert mode.name == "UNCACHED"
        await self.speaker.phone.radio()
        parts = [part for uuid, part in self.speaker.parts.items() if uuid not in self.speaker.missing]
        return result(*self.speaker.fails.get("parts", ()), characteristics=parts)

    def close(self):
        self.closed = True


class Speaker:
    """What an iPhone does over one service."""

    NAMES = {}  # part: its name in «done», when somebody subscribes to it

    def __init__(self, phone):
        self.phone = phone
        self.parts = {uuid: Part(self, uuid) for uuid in self.NAMES}
        self.written, self.fails, self.missing = [], {}, set()
        self.access, self.offers = GattOpenStatus.SUCCESS, True

    def subscribe(self, uuid, value):
        name = self.NAMES[uuid]
        self.phone.done.append(f"{value} {name}")
        if name in self.fails:
            return result(*self.fails[name])
        if value == "NOTIFY":
            self.subscribed(uuid)
        return result()

    def subscribed(self, uuid):
        """What it sends at once."""

    def write(self, uuid, data):
        """Status, and the error if there is one."""
        raise NotImplementedError

    def read(self, uuid):
        """Error or 0, and the value."""
        raise NotImplementedError

    def send(self, uuid, data):
        args = SimpleNamespace(characteristic_value=buffer(data))
        for handler in list(self.parts[uuid].handlers.values()):
            self.phone.thread.submit(handler, None, args)


class Phone:
    """BluetoothLEDevice. Sends from another thread, as Windows does."""

    def __init__(self):
        self.connection_status = BluetoothConnectionStatus.CONNECTED
        self.speakers = {}  # uuid of the service: Speaker
        self.done, self.closed, self.busy = [], 0, False
        self.services, self.events = [], {"connection_status": {}, "gatt_services": {}}
        self.thread = ThreadPoolExecutor(1)

    # What Windows offers

    async def radio(self):
        self.done.append("radio" if self.connection_status == BluetoothConnectionStatus.CONNECTED else "CALLED AN ABSENT IPHONE")
        await asyncio.sleep(0)

    async def get_gatt_services_for_uuid_async(self, uuid, mode):
        assert mode.name == "UNCACHED"
        await self.radio()
        speaker = self.speakers.get(uuid)
        if speaker and "services" in speaker.fails:
            return result(*speaker.fails["services"], services=None)
        if not speaker or not speaker.offers:
            return result(services=[])
        self.services.append(Opened(speaker))
        return result(services=self.services[-1:])

    def add_connection_status_changed(self, handler):
        return self._add("connection_status", handler)

    def remove_connection_status_changed(self, token):
        del self.events["connection_status"][token]

    def add_gatt_services_changed(self, handler):
        return self._add("gatt_services", handler)

    def remove_gatt_services_changed(self, token):
        del self.events["gatt_services"][token]

    def _add(self, event, handler):
        token = object()
        self.events[event][token] = handler
        return token

    def close(self):
        self.closed += 1
        self.done.append("closed")

    # What the iPhone does

    def happens(self, event):
        for handler in list(self.events[event].values()):
            self.thread.submit(handler, self, None)

    def leave(self):
        self.connection_status = BluetoothConnectionStatus.DISCONNECTED
        self.happens("connection_status")

    def come_back(self):
        self.connection_status = BluetoothConnectionStatus.CONNECTED
        self.happens("connection_status")

    def is_free(self):
        """Nothing that the PC has opened is still open."""
        handlers = [*self.events.values(), *(part.handlers for speaker in self.speakers.values() for part in speaker.parts.values())]
        return self.closed and all(service.closed for service in self.services) and not any(handlers)


class Base(unittest.IsolatedAsyncioTestCase):
    """self.phone is the only iPhone that Windows knows."""

    def make(self):
        raise NotImplementedError

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.addAsyncCleanup(self.end_threads)  # one of them may still be reading the settings
        self.home = Path(tmp.name)
        patches = [mock.patch.dict(os.environ, {"MIRRORHAND_HOME": str(self.home)}),
                   mock.patch.object(gatt, "BluetoothLEDevice", SimpleNamespace(from_id_async=self.find, from_bluetooth_address_async=self.find))]
        patches += [mock.patch.object(gatt, name, value) for name, value in
                    (("POLL", 0.01), ("PAUSES", (0.0, 0.02, 0.05)), ("CLOSE_TIME", 0.1), ("SETTLE", 0.0), ("TURN", 0.2))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.phone, self.asked_for = self.make(), []
        self.addCleanup(lambda: self.phone.thread.shutdown())
        self.log = io.StringIO()
        handler = logging.StreamHandler(self.log)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)

    async def end_threads(self):
        await asyncio.get_running_loop().shutdown_default_executor()

    async def find(self, id):
        self.asked_for.append(id)
        return self.phone

    async def until(self, condition, what="did not happen"):
        end = time.monotonic() + 20  # on a busy PC everything takes longer
        while not condition():
            self.assertLess(time.monotonic(), end, f"{what}\n{self.log.getvalue()}")
            await asyncio.sleep(0.002)

    async def quiet(self):
        """Long enough for everything that is on its way."""
        await asyncio.sleep(0.08)
