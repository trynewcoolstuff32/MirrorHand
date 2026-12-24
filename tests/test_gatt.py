# SPDX-License-Identifier: FSL-1.1-MIT
"""Several services on one connection. What concerns a single one is tested with a real protocol in test_notices.py and test_media.py."""

import asyncio
import contextlib
import io
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import gatt_double  # first: it skips these tests if winrt is missing

# isort: split
from winrt.windows.devices.bluetooth import BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCharacteristic,
    GattCharacteristicsResult,
    GattDeviceService,
    GattDeviceServicesResult,
    GattReadClientCharacteristicConfigurationDescriptorResult,
    GattReadResult,
    GattValueChangedEventArgs,
    GattWriteResult,
)

from mirrorhand import gatt, store
from mirrorhand.gatt import ANCS, Line
from mirrorhand.model import PhoneError
from tests.gatt_double import AWAY, ERROR, ID, OK

SERVICES = [uuid.UUID(int=n) for n in (1, 2)]
SAYS, TAKES = uuid.UUID(int=10), uuid.UUID(int=11)


class Clock(gatt_double.Speaker):
    """A service that says something, and one part that can be written and read."""

    NAMES = {SAYS: "clock", TAKES: ""}

    def __init__(self, phone, uuid):
        super().__init__(phone)
        phone.speakers[uuid] = self
        self.says, self.error, self.value = b"tick", 0, b""

    def subscribed(self, uuid):
        self.send(uuid, self.says)

    def write(self, uuid, data):
        self.value = data
        return (ERROR, self.error) if self.error else (OK,)

    def read(self, uuid):
        return self.error, self.value


class Wall(gatt.Service):
    """The other side: remembers what it has heard."""

    parts, listens, code = (SAYS, TAKES), ((SAYS, "the time"),), "NO_TIME"

    def __init__(self, n):
        super().__init__()
        self.uuid, self.short, self.name, self.offer = SERVICES[n], f"C{n}", f"clock {n}", f"clock {n}"
        self.key, self.heard, self.channel, self.sessions = f"clock{n}", [], None, 0
        self.mistake = None

    def wanted(self, settings):
        return settings.get(self.key) is not False

    def begin(self, channel):
        self.channel, self.sessions = channel, self.sessions + 1
        return SimpleNamespace(hear=lambda part, data: self.heard.append((part, data)), run=self.run)

    async def run(self):
        while not self.mistake:
            await asyncio.sleep(0.002)
        error, self.mistake = self.mistake, None
        raise error

    def over(self):
        self.channel = None


class Several(gatt_double.Base):
    def make(self):
        phone = gatt_double.Phone()
        self.clocks = [Clock(phone, uuid) for uuid in SERVICES]
        return phone

    async def start(self):
        self.current = ID
        self.walls = [Wall(0), Wall(1)]
        self.task = asyncio.create_task(Line(lambda: self.current, *self.walls).watch())
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task
        self.assertTrue(self.phone.is_free())
        self.assertNotIn("CALLED AN ABSENT IPHONE", self.phone.done)
        self.assertNotIn("Traceback", self.log.getvalue())

    async def both(self, sessions=1):
        await self.until(lambda: all(w.heard and w.sessions >= sessions for w in self.walls))

    async def test_one_connection_for_all(self):
        await self.start()
        await self.both()
        self.assertEqual((self.asked_for, [w.heard for w in self.walls]), ([ID], [[(SAYS, b"tick")]] * 2))
        self.assertEqual([len(events) for events in self.phone.events.values()], [1, 1])

    async def test_one_after_the_other_is_opened(self):
        await self.start()
        await self.both()
        opening = [d for d in self.phone.done if d != "radio"]
        self.assertEqual(opening, ["SHARED_READ_AND_WRITE", "NOTIFY clock"] * 2)

    async def test_one_that_is_refused_does_not_hold_up_the_other(self):
        self.clocks[0].offers = False
        await self.start()
        await self.until(lambda: self.walls[0].sessions >= 4)
        self.assertEqual((len(self.asked_for), self.walls[1].sessions, self.walls[1].problem), (1, 1, None))
        self.assertEqual(str(self.walls[0].problem), "NO_TIME the iPhone does not offer clock 0 to this PC")
        self.assertEqual(self.log.getvalue().count("does not offer"), 1)
        self.clocks[0].offers = True
        await self.until(lambda: self.walls[0].heard)
        self.assertIsNone(self.walls[0].problem)
        self.assertEqual(len(self.asked_for), 1)

    async def test_one_that_hangs_does_not_hold_up_the_other(self):
        """Such as the notifications, while the iPhone asks the person whether this PC may have them."""
        part = self.clocks[0].parts[SAYS]
        part.write_client_characteristic_configuration_descriptor_with_result_async = lambda value: asyncio.sleep(60)
        await self.start()
        await self.until(lambda: self.walls[1].heard)
        self.assertEqual((self.walls[0].heard, self.walls[0].sessions, len(self.asked_for)), ([], 1, 1))

    async def test_if_all_are_refused_the_connection_is_made_anew(self):
        for clock in self.clocks:
            clock.fails["parts"] = (AWAY,)
        await self.start()
        await self.until(lambda: len(self.asked_for) > 2)
        for clock in self.clocks:
            clock.fails.clear()
        await self.both()

    async def test_the_person_switches_one_off_and_on(self):
        await self.start()
        await self.both()
        store.save("settings.json", {"clock0": False})
        await self.until(lambda: self.walls[0].channel is None)
        await self.until(lambda: "NONE clock" in self.phone.done)
        self.assertEqual((self.walls[1].sessions, self.phone.closed), (1, 0))
        self.clocks[1].send(SAYS, b"tock")
        await self.until(lambda: (SAYS, b"tock") in self.walls[1].heard)
        store.save("settings.json", {})
        await self.until(lambda: self.walls[0].sessions == 2)
        self.assertEqual(len(self.asked_for), 1)
        store.save("settings.json", {"clock0": False, "clock1": False})
        await self.until(self.phone.is_free)

    async def test_an_echo_of_a_late_opening_does_not_end_the_others(self):
        """The iPhone may report changed services whenever one of them is opened."""
        with mock.patch.object(gatt, "SETTLE", 0.3):
            await self.late()
            await asyncio.sleep(0.5)
        self.assertEqual((self.walls[1].sessions, len(self.asked_for)), (1, 1))

    async def late(self):
        """Opens one after the other has been in use. At the same moment, the iPhone reports changed services."""
        store.save("settings.json", {"clock0": False})
        await self.start()
        await self.until(lambda: self.walls[1].heard)
        usual = self.clocks[0].subscribe

        def subscribe(uuid, value):
            self.clocks[0].subscribe = usual
            self.phone.happens("gatt_services")
            return usual(uuid, value)
        self.clocks[0].subscribe = subscribe
        store.save("settings.json", {})
        await self.until(lambda: self.walls[0].heard)

    async def lost(self, **answer):
        """The iPhone knows nothing of the older subscription any more. Nobody would notice, only nothing would ever come again."""
        part = self.clocks[1].parts[SAYS]
        with mock.patch.object(part, "read_client_characteristic_configuration_descriptor_async", mock.AsyncMock(**answer)), \
                mock.patch.object(gatt, "SETTLE", 0.1):
            await self.late()
            await self.until(lambda: self.walls[1].sessions > 1)
        self.assertGreater(len(self.asked_for), 1)
        await self.until(lambda: part.handlers)

    async def test_a_true_report_during_a_late_opening_is_not_lost(self):
        await self.lost(return_value=gatt_double.result(client_characteristic_configuration_descriptor=gatt_double.Subscription.NONE))

    async def test_a_subscription_that_the_iphone_does_not_find_any_more(self):
        await self.lost(return_value=gatt_double.result(ERROR, 0x01))

    async def test_a_subscription_that_windows_has_closed(self):
        await self.lost(side_effect=OSError(22, "closed", None, -2147483629))

    async def test_if_all_answer_as_before_nothing_is_asked_again(self):
        """Each report is checked once."""
        with mock.patch.object(gatt, "SETTLE", 0.1):
            await self.late()
            await asyncio.sleep(0.2)
            asked = len(self.phone.done)
            await self.quiet()
        self.assertEqual(len(self.phone.done), asked)

    async def test_a_mistake_in_one_is_named_without_its_words(self):
        await self.start()
        await self.both()
        self.walls[0].mistake = ValueError("the secret title")
        await self.until(lambda: self.walls[0].sessions == 2)
        self.assertIn("clock 0: NO_TIME MirrorHand has made a mistake: ValueError", self.log.getvalue())
        self.assertNotIn("secret", self.log.getvalue())
        self.assertEqual(self.walls[1].sessions, 1)

    async def test_all_begin_anew_when_the_iphone_comes_back(self):
        await self.start()
        await self.both()
        self.phone.leave()
        await self.until(lambda: all(w.problem for w in self.walls))
        self.assertEqual({str(w.problem) for w in self.walls}, {"NO_TIME the iPhone is not connected over Bluetooth"})
        self.assertEqual(self.log.getvalue().count("is not connected"), 1)
        for wall in self.walls:
            wall.heard.clear()
        self.phone.come_back()
        await self.both(2)

    async def test_writes_and_reads(self):
        await self.start()
        await self.both()
        channel, clock = self.walls[0].channel, self.clocks[0]
        self.assertTrue(await channel.write(TAKES, b"hello"))
        self.assertEqual((clock.written, await channel.read(TAKES)), ([b"hello"], b"hello"))
        clock.error = 0xA2  # one of Apple's own
        self.assertEqual((await channel.write(TAKES, b"x"), await channel.read(TAKES)), (False, None))
        clock.error = 0x0E
        for work, why in (channel.write(TAKES, b"x"), "it takes no commands"), (channel.read(TAKES), "it does not say what is there"):
            with self.assertRaisesRegex(PhoneError, f"NO_TIME {why}: PROTOCOL_ERROR 0x0E"):
                await work
        self.phone.connection_status = None
        with self.assertRaisesRegex(PhoneError, "NO_TIME the iPhone is not connected"):
            await channel.read(TAKES)

    async def test_commands_go_one_after_the_other(self):
        """Also those for different services: an iPhone forgets some that come together."""
        await self.start()
        await self.both()
        await asyncio.gather(*(wall.channel.write(TAKES, bytes([n])) for n in range(5) for wall in self.walls))
        self.assertEqual([clock.written for clock in self.clocks], [[bytes([n]) for n in range(5)]] * 2)

    async def test_an_iphone_that_never_answers_a_command(self):
        await self.start()
        await self.both()
        channel = self.walls[0].channel
        self.clocks[0].parts[TAKES].write_value_with_result_async = lambda *data: asyncio.sleep(60)
        with mock.patch.object(gatt, "ANSWER_TIME", 0.05), self.assertRaisesRegex(PhoneError, "NO_TIME no answer in time"):
            await channel.write(TAKES, b"x")
        self.assertTrue(await self.walls[1].channel.write(TAKES, b"x"))

    async def test_nothing_is_written_before_it_is_open(self):
        channel = gatt.Channel(gatt.Radio(ID), Wall(0))
        with self.assertRaisesRegex(PhoneError, "NO_TIME the iPhone is just being connected"):
            await channel.write(TAKES, b"x")

    def test_a_service_has_to_say_what_a_session_is(self):
        service = gatt.Service()
        self.assertTrue(service.wanted({}))
        with self.assertRaises(NotImplementedError):
            service.begin(None)


class Paired(unittest.TestCase):
    def test_finds_the_paired_iphones_in_the_registry(self):
        other = "{0000180f-0000-1000-8000-00805f9b34fb}_"
        names = [f"{{{ANCS}}}_021122334455", other + "021122334455", f"{{{str(ANCS).upper()}}}_Dev_VID&01004c_PID&0001_REV&0100_021122334456"]
        with mock.patch.multiple(gatt.winreg, OpenKey=mock.MagicMock(), QueryInfoKey=lambda key: (3, 0, 0), EnumKey=lambda key, i: names[i]):
            self.assertEqual(gatt.paired(), ["021122334455", "021122334456"])
        with mock.patch.object(gatt.winreg, "OpenKey", side_effect=FileNotFoundError):
            self.assertEqual(gatt.paired(), [])
        self.assertIsInstance(gatt.paired(), list)  # the real registry

    def test_the_program(self):
        tries = mock.AsyncMock(return_value=True)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual((gatt.main("media", tries, []), gatt.main("media", tries, ["--check"])), (2, 0))
        self.assertEqual(out.getvalue(), "Usage: python -m mirrorhand.media --check [Bluetooth id]\n")


class Names(unittest.TestCase):
    def test_the_stand_ins_have_the_names_of_the_windows_classes(self):
        """Otherwise the tests would be green and the program would stop at the first real iPhone."""
        for stand_in, real, extra in ((gatt_double.Phone, BluetoothLEDevice, ("connection_status", "from_id_async", "from_bluetooth_address_async")),
                                      (gatt_double.Opened, GattDeviceService, ()), (gatt_double.Part, GattCharacteristic, ("uuid",))):
            own = {"radio", "happens", "leave", "come_back", "is_free"}
            for name in {n for n in vars(stand_in) if not n.startswith("_")} - own | set(extra):
                self.assertTrue(hasattr(real, name), f"{real.__name__}.{name}")
        for real, names in ((GattDeviceServicesResult, ("status", "protocol_error", "services")), (GattValueChangedEventArgs, ("characteristic_value",)),
                            (GattCharacteristicsResult, ("status", "protocol_error", "characteristics")), (GattWriteResult, ("status", "protocol_error")),
                            (GattReadResult, ("status", "protocol_error", "value")),
                            (GattReadClientCharacteristicConfigurationDescriptorResult, ("status", "client_characteristic_configuration_descriptor"))):
            for name in names:
                self.assertTrue(hasattr(real, name), f"{real.__name__}.{name}")


if __name__ == "__main__":
    unittest.main()
