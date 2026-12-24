# SPDX-License-Identifier: FSL-1.1-MIT
"""The keyboard and touch screen on the real Bluetooth stack of Windows, but never visible to a device nearby.

Only the iPhone itself is played here: clients that take reports, and events from a foreign thread.
"""

import asyncio
import importlib.util
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as Fake
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    HAS_WINRT = importlib.util.find_spec("winrt.windows.devices.bluetooth") is not None
except ModuleNotFoundError:
    HAS_WINRT = False

from mirrorhand.hands import CONSUMER, TOP, Hands, touch_report
from mirrorhand.model import PhoneError

if HAS_WINRT:
    from mirrorhand import bluetooth
    from mirrorhand.bluetooth import Bluetooth


def fields(report_map):
    """Reads the description like the iPhone: {report ID: [(usage page, usage, bits, logical maximum, input or output)]}."""
    page = size = count = top = number = 0
    usages, out, i = [], {}, 0
    while i < len(report_map):
        tag, length = report_map[i] & 0xFC, (0, 1, 2, 4)[report_map[i] & 3]
        value = int.from_bytes(report_map[i + 1: i + 1 + length], "little")
        i += 1 + length
        if tag == 0x04:
            page = value
        elif tag == 0x24:
            top = value
        elif tag == 0x74:
            size = value
        elif tag == 0x94:
            count = value
        elif tag == 0x84:
            number = value
        elif tag == 0x08:
            usages.append(value)
        elif tag in (0x80, 0x90):
            padding = value & 1
            for n in range(count):
                usage = None if padding or not usages else usages[min(n, len(usages) - 1)]
                out.setdefault(number, []).append((page, usage, size, top, "in" if tag == 0x80 else "out"))
            usages = []
        elif tag in (0xA0, 0xC0):
            usages = []
    return out


async def rounds():
    """Enough for everything that waits for the event loop only, however busy the PC is."""
    for _ in range(50):
        await asyncio.sleep(0)


class Listener:
    """An iPhone that listens."""

    def __init__(self, name, status=0):
        self.session, self.status, self.got = Fake(device_id=Fake(id=name)), status, []


class Channel:
    def __init__(self, *clients):
        self.subscribed_clients = list(clients)

    async def notify_value_for_subscribed_client_async(self, data, client):
        client.got.append(bytes(data))
        return Fake(status=client.status, protocol_error=7)


@unittest.skipUnless(HAS_WINRT, "winrt is missing: run the tests with the project's own Python")
class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.changes = []
        self.bt = Bluetooth(self.changed)

    def changed(self):
        """As the service does it, but with the first one that comes."""
        self.changes.append(self.bt.here())
        if self.bt.mine is None and self.bt.here():
            self.bt.use(self.bt.here()[0])

    async def connect(self, *names, kinds=("keys", "consumer", "touch"), status=0, answered=True):
        """These iPhones are connected now. The event comes from a foreign thread, as from Windows. answered=False: Windows says nothing about them yet."""
        now = {n: Listener(n, status) for n in names}
        for kind in kinds:
            self.bt.channels[kind] = channel = Channel(*now.values())
            await asyncio.to_thread(self.bt._on_clients(kind), channel, None)
        await (self.answered() if answered else rounds())
        return list(now.values())

    async def answered(self):
        """Windows has said what it knows about these iPhones. On a busy PC that takes its time, and it would be news for the next step."""
        await rounds()
        while busy := [t for t in self.bt.tasks if t.get_coro().__name__ == "_speed_up"]:
            await asyncio.wait(busy)
            await rounds()


class Description(Case):
    async def test_the_fields_lie_where_the_reports_have_them(self):
        found = fields(bluetooth.REPORT_MAP)
        self.assertEqual(sorted(found), [1, 3, 4])
        for kind, (number, size) in bluetooth.SIZES.items():
            with self.subTest(kind):
                self.assertEqual(sum(f[2] for f in found[number] if f[4] == "in"), size * 8)
        x, y = [f for f in found[4] if f[:2] == (1, 0x30)], [f for f in found[4] if f[:2] == (1, 0x31)]
        self.assertEqual([len(x), len(y), {f[3] for f in x + y}], [2, 2, {TOP}])
        self.assertEqual(len([f for f in found[4] if f[:2] == (0x0D, 0x42)]), 2)
        self.assertLessEqual(max(CONSUMER.values()), found[3][0][3])  # else the iPhone would have to be paired again

    async def test_no_mouse(self):
        self.assertNotIn(bytes([0x05, 0x01, 0x09, 0x02, 0xA1, 0x01]), bluetooth.REPORT_MAP)


class RealWindows(Case):
    async def test_the_services_are_accepted(self):
        if await bluetooth.BluetoothAdapter.get_default_async() is None:
            self.skipTest("no Bluetooth on this PC")
        await self.bt.create()
        self.assertEqual(self.bt.device(), None)
        chars = list(self.bt.providers[-1].service.characteristics)
        self.assertEqual([bytes(c.static_value) for c in chars if c.uuid == bluetooth._uuid(0x2A4B)], [bluetooth.REPORT_MAP])
        numbers = [tuple(bytes(d.static_value)) for c in chars for d in c.descriptors if d.uuid == bluetooth._uuid(0x2908)]
        self.assertEqual(sorted(numbers), [(1, 1), (1, 2), (3, 1), (4, 1)])
        status = self.bt.status()
        self.assertEqual((status["keyboard"], status["touch"], status["advertising"]), (0, 0, ["CREATED"] * 2))
        with self.assertRaises(PhoneError) as e:
            await self.bt.send("keys", bytes(8))
        self.assertEqual(e.exception.code, "NO_BLUETOOTH")
        self.bt.stop()

    async def test_full_speed_makes_short_pauses_short(self):
        bluetooth.full_speed()
        loop = asyncio.get_running_loop()
        times = []
        for _ in range(20):
            t = loop.time()
            await asyncio.sleep(0.003)
            times.append(loop.time() - t)
        self.assertLess(sorted(times)[10], 0.012)


class Refusals(Case):
    async def test_no_adapter_and_an_unsuitable_one(self):
        for adapter, code in ((None, "BLUETOOTH_OFF"), (Fake(is_peripheral_role_supported=False), "BLUETOOTH_REFUSED")):
            async def default(adapter=adapter):
                return adapter

            with mock.patch.object(bluetooth, "BluetoothAdapter", Fake(get_default_async=default)), self.assertRaises(PhoneError) as e:
                await self.bt.create()
            self.assertEqual(e.exception.code, code)

    async def test_windows_refuses_a_part(self):
        async def refuse(*_):
            return Fake(error=5)

        async def accept(*_):
            return Fake(error=0, characteristic=Fake(create_descriptor_async=refuse, add_read_requested=lambda _: None))

        with mock.patch.object(bluetooth, "GattServiceProvider", Fake(create_async=refuse)), self.assertRaisesRegex(PhoneError, "service 1812: error 5"):
            await self.bt._service(0x1812)
        with self.assertRaisesRegex(PhoneError, "characteristic 2a4d: error 5"):
            await self.bt._channel(Fake(create_characteristic_async=refuse), 0x2A4D, bluetooth.Can.READ)
        with self.assertRaisesRegex(PhoneError, "report 4: error 5"):
            await self.bt._report(Fake(create_characteristic_async=accept), 4, 1, bluetooth.Can.READ, bytes)

    async def test_only_the_keyboard_is_announced(self):
        seen = []
        self.bt.providers = [Fake(start_advertising_with_parameters=seen.append) for _ in range(2)]
        self.bt.advertise()
        self.assertEqual([(p.is_connectable, p.is_discoverable) for p in seen], [(True, False), (True, True)])


class Sending(Case):
    async def test_a_tap_arrives(self):
        phone, = await self.connect("a")
        await Hands(self.bt.send).tap(100, 200, 0)
        self.assertEqual(phone.got[0], touch_report([(1, 100, 200, True)]))
        self.assertEqual(self.bt.status()["reports"], 3)

    async def test_a_silent_failure_is_an_error(self):
        await self.connect("a", status=1)
        with self.assertRaisesRegex(PhoneError, "NOT_DELIVERED Bluetooth status 1, protocol error 7"):
            await self.bt.send("keys", bytes(8))

    async def test_an_iphone_that_does_not_know_the_touch_screen(self):
        await self.connect("a", kinds=("keys",))
        with self.assertRaises(PhoneError) as e:
            await self.bt.send("touch", bytes(13))
        self.assertEqual((e.exception.code, self.bt.touch()), ("NO_TOUCH", False))
        await self.connect("a")  # paired anew
        self.assertTrue(self.bt.touch())
        self.bt.use(None)
        self.assertFalse(self.bt.touch())

    async def test_two_iphones_never_get_the_same_report(self):
        a, b = await self.connect("a", "b")
        await self.bt.send("keys", bytes([0, 0, 4, 0, 0, 0, 0, 0]))
        self.assertEqual((len(a.got), len(b.got)), (1, 0))
        self.bt.use("b")
        await rounds()
        self.assertEqual(a.got[1:], [bytes(8), bytes(2), bytes(13)])  # no key and no finger stays down
        await self.bt.send("keys", bytes(8))
        self.assertEqual((len(a.got), len(b.got)), (4, 1))
        self.bt.use("b")
        self.bt.use(None)
        await rounds()
        self.assertEqual((len(b.got), self.bt.device(), self.bt.here()), (4, None, ["a", "b"]))

    async def test_nobody_gets_anything_who_was_not_named(self):
        """The picture is still from the first one: a touch meant for it would hit something else on the other."""
        await self.connect("a", "b")
        b, = await self.connect("b")
        self.assertIsNone(self.bt.device())
        with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH"):
            await self.bt.send("keys", bytes(8))
        self.assertEqual(b.got, [])
        await self.connect("b", "a")
        self.assertEqual(self.bt.device(), "a")

    async def test_events_of_services_that_have_ended_do_not_count(self):
        late = self.bt._on_clients("keys")
        self.bt.stop()
        await self.connect("a")
        await asyncio.to_thread(late, Channel(), None)
        await rounds()
        self.assertEqual(self.bt.device(), "a")

    async def test_coming_and_going_is_reported(self):
        await self.connect("a", kinds=("keys",))
        await self.connect(kinds=("keys",))
        self.assertEqual(self.changes, [["a"], []])

    async def test_the_same_news_is_told_once(self):
        """Windows tells it for each kind of report, and Bluetooth that is off is tried again every few seconds."""
        await self.connect("a")
        with self.assertNoLogs("bluetooth", "INFO"):
            await self.connect("a")
        self.assertEqual(self.changes, [["a"]])
        await self.connect()
        with self.assertNoLogs("bluetooth", "INFO"):
            self.bt.stop()
        self.assertEqual(self.changes, [["a"], []])

    async def test_the_address_stays_out_of_the_log(self):
        with self.assertLogs("bluetooth", "INFO") as logs:
            await self.connect("BluetoothLE#00:11:22", kinds=("touch",))
        self.assertNotIn("00:11", " ".join(logs.output))


class Events(Case):
    async def event(self, handler, request):
        done = threading.Event()

        async def get():
            return request

        await asyncio.to_thread(handler, None, Fake(get_deferral=lambda: Fake(complete=done.set), get_request_async=get))
        for _ in range(100):
            if done.is_set():
                return
            await asyncio.sleep(0.01)
        self.fail("Windows still waits for the answer")

    async def test_reading(self):
        got = []
        await self.event(self.bt._on_read(lambda: b"\1\2"), Fake(respond_with_value=lambda b: got.append(bytes(b))))
        self.assertEqual(got, [b"\1\2"])

    async def test_writing(self):
        kept, answered = [], []
        for option, value in ((bluetooth.GattWriteOption.WRITE_WITH_RESPONSE, b"\2"), (bluetooth.GattWriteOption.WRITE_WITHOUT_RESPONSE, None)):
            await self.event(self.bt._on_write(kept.append), Fake(value=value, option=option, respond=lambda: answered.append(1)))
        await self.event(self.bt._on_write(), Fake(value=b"\0", option=bluetooth.GattWriteOption.WRITE_WITHOUT_RESPONSE))
        self.assertEqual((kept, answered), ([b"\2", b""], [1]))

    async def test_a_request_that_is_over_already(self):
        """Seen on a fully busy PC at the start: Windows had answered in the meantime."""
        def late(_):
            raise OSError(0, "committed", None, -2147483618)

        with self.assertLogs("bluetooth", "INFO") as logs:
            await self.event(self.bt._on_read(lambda: b""), Fake(respond_with_value=late))
        self.assertIn("too late", logs.output[0])
        await self.event(self.bt._on_read(lambda: b""), None)

    async def test_short_intervals_are_asked_for_once_per_iphone(self):
        asked, answers = [], bluetooth.BluetoothLEPreferredConnectionParametersRequestStatus

        class Device:
            def __init__(self, name):
                self.name = name

            async def from_id_async(self):
                await asyncio.sleep(0)
                return Device(self)

            connection_status = bluetooth.BluetoothConnectionStatus.CONNECTED

            def add_connection_status_changed(self, _):
                pass

            def request_preferred_connection_parameters(self, _):
                if self.name == "old Windows":
                    raise AttributeError("no such request")
                asked.append(self.name)
                return Fake(status=answers.SUCCESS if self.name == "a" else answers.DEVICE_NOT_AVAILABLE)

            def get_connection_parameters(self):
                return Fake(connection_interval=12, connection_latency=4)

        with mock.patch.object(bluetooth, "BluetoothLEDevice", Device):
            await self.connect("a", kinds=("keys",))
            await self.connect("a", kinds=("keys",))
            self.assertEqual((asked, self.bt.status()["radio"]), (["a"], {"interval_ms": 15.0, "skipped": 4}))
            await self.connect("refuses", "old Windows", kinds=("keys",))
            self.assertEqual((asked, set(self.bt.links)), (["a", "refuses"], {"old Windows", "refuses"}))

    async def test_an_iphone_out_of_reach_does_not_count_as_connected(self):
        """Seen on December 23: the iPhone was away, and Windows went on counting it as listening. Each touch then waited 24 s for nothing."""
        link, asked = bluetooth.BluetoothConnectionStatus, []

        class Device:
            connection_status, changed = link.CONNECTED, None

            async def from_id_async(self):
                return device

            def add_connection_status_changed(self, handler):
                self.changed = handler

            def request_preferred_connection_parameters(self, _):
                asked.append(1)
                return Fake(status=bluetooth.BluetoothLEPreferredConnectionParametersRequestStatus.SUCCESS)

            def get_connection_parameters(self):
                return Fake(connection_interval=12, connection_latency=0)

        async def becomes(status, tell=True):
            device.connection_status = status
            if tell:
                await asyncio.to_thread(device.changed, device, None)
            await rounds()

        device = Device()
        with mock.patch.object(bluetooth, "BluetoothLEDevice", Device):
            phone, = await self.connect("a")
            del self.changes[:]
            await becomes(link.DISCONNECTED)
            self.assertEqual((self.changes, self.bt.status()["keyboard"], self.bt.status()["touch"], self.bt.touch()), ([[]], 0, 0, False))
            with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH"):
                await self.bt.send("touch", bytes(13))
            await becomes(link.CONNECTED)
            await self.bt.send("touch", bytes(13))
            self.assertEqual((self.changes, len(phone.got), self.bt.status()["keyboard"], len(asked)), ([[], ["a"]], 1, 1, 2))
            await becomes(link.DISCONNECTED, tell=False)  # Windows says nothing: the first report that does not arrive shows it
            phone.status = 1
            with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH the iPhone is out of reach"):
                await self.bt.send("keys", bytes(8))
            self.assertIsNone(self.bt.device())
            await self.connect()  # Windows has noticed as well
            self.assertEqual(self.bt.away, set())
            await self.connect("b")  # gone again before Windows has found the device: no event tells that any more
            self.assertEqual((self.bt.status()["keyboard"], self.bt.device()), (0, None))

    async def test_an_iphone_that_goes_while_windows_still_looks_for_it_is_left_alone(self):
        phone, looks = Iphone(), asyncio.Event()

        async def found(_):
            await looks.wait()
            return phone

        with mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=found)):
            for now in ([Listener("a")], []):
                self.bt._on_clients("keys")(Channel(*now), None)
                await rounds()
            looks.set()
            await self.answered()
        self.assertEqual((self.bt.links, phone.asked, phone.changed), ({}, [], None))

    async def test_an_iphone_that_listens_to_the_keys_only_lets_go_of_them(self):
        """Right after it was paired, or if a report was lost on the way."""
        phone, other = await self.connect("a", "b", kinds=("keys",))
        self.bt.use("b")
        await rounds()
        self.assertEqual((phone.got, other.got), ([bytes(8)], []))

    async def test_an_iphone_that_leaves_and_comes_back_within_one_round_counts_again(self):
        """On a busy PC both events wait in the loop. When the list was told, the iPhone still counted as out of reach, and later nobody said a word."""
        phone = Iphone()
        with mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=phone.found)):
            await self.connect("a")
            await phone.becomes(phone.link.DISCONNECTED)
            self.assertEqual(self.bt.here(), [])
            del self.changes[:]
            phone.connection_status = phone.link.CONNECTED
            for now in ([], [Listener("a")]):
                for kind in bluetooth.SIZES:
                    self.bt._on_clients(kind)(Channel(*now), None)
            await rounds()
            self.assertEqual((self.bt.here(), self.changes), (["a"], [["a"]]))


class DeadLine(Case):
    """Windows says «connected», but nothing arrives. Seen when the iPhone had gone, and possible after the PC has slept."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.now, self.phone = 1000.0, Iphone()
        self.bt.clock, self.bt.watched = lambda: self.now, self.now
        self.bt.providers = [Fake(advertisement_status=None, stop_advertising=lambda: None)]
        self.enterContext(mock.patch.object(bluetooth, "ANSWER", 0.01))
        self.enterContext(mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=self.phone.found)))
        self.listener, = await self.connect("a")
        self.bt.watch()
        self.phone.asked.clear()
        self.changes.clear()

    async def after(self, seconds):
        """The service looks after it about once a second."""
        for _ in range(seconds):
            self.now += 1
            self.bt.watch()
        await asyncio.sleep(0.1)

    async def sleep(self):
        self.now += 3600
        self.bt.watch()
        await asyncio.sleep(0.1)

    async def never(self, *_):
        """As winrt does it: whoever cancels a question goes on waiting until Windows has ended it."""
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(3)

    async def test_nobody_is_asked_while_everything_is_as_usual(self):
        for _ in range(100):
            self.now += 1
            self.bt.watch()
        await rounds()
        self.assertEqual((self.phone.asked, self.bt.works()), ([], True))

    async def test_an_iphone_that_answers_after_the_pc_has_slept_stays(self):
        await self.sleep()
        await self.after(20)
        self.assertEqual((self.phone.asked, self.phone.opened, self.phone.closed), (["services"], 2, 2))
        self.assertEqual((self.bt.here(), self.changes, self.bt.works()), (["a"], [], True))

    async def test_one_that_does_not_is_out_of_reach_and_the_services_start_again(self):
        gone = bluetooth.GattCommunicationStatus.UNREACHABLE
        for answer in self.never, {"status": gone, "services": []}, OSError("BluetoothLE#secret"):
            with self.subTest(answer):
                self.phone.other["services"] = answer
                with self.assertLogs("bluetooth", "INFO") as logs:
                    await self.sleep()
                self.assertNotIn("secret", str(logs.output))
                self.assertEqual((self.bt.here(), self.changes, self.bt.works()), ([], [[]], False))
                self.bt.stop()
                self.bt.providers = [Fake(advertisement_status=None, stop_advertising=lambda: None)]
                self.assertTrue(self.bt.works())
                await self.connect("a")
                self.assertEqual(self.bt.here(), ["a"])
                self.changes.clear()

    async def test_windows_may_know_it_by_then(self):
        """Then the iPhone has only gone, and the services stay for when it comes back."""
        async def leaves(phone):
            phone.connection_status = phone.link.DISCONNECTED
            return {"status": bluetooth.GattCommunicationStatus.UNREACHABLE, "services": []}

        self.phone.other["services"] = leaves
        await self.sleep()
        self.assertEqual((self.bt.here(), self.bt.works()), ([], True))

    async def test_if_nobody_comes_back_after_the_sleep_the_services_start_again_once(self):
        await self.phone.becomes(self.phone.link.DISCONNECTED)
        await self.sleep()
        await self.after(5)
        self.assertTrue(self.bt.works())
        await self.after(5)
        self.assertFalse(self.bt.works())
        self.bt.stop()
        self.bt.providers = [Fake(advertisement_status=None, stop_advertising=lambda: None)]
        await self.after(30)
        self.assertTrue(self.bt.works())

    async def test_a_report_that_nobody_takes_does_not_wait_for_a_minute(self):
        for ends in "it does not answer", "Windows notices it":
            with self.subTest(ends):
                self.bt.channels["touch"].notify_value_for_subscribed_client_async = self.never
                touch = asyncio.ensure_future(self.bt.send("touch", bytes(13)))
                await rounds()
                await self.after(1)
                self.assertEqual((touch.done(), self.phone.asked), (False, []), "a busy PC needs a moment too")
                if ends == "it does not answer":
                    self.phone.other["services"] = self.never
                    await self.after(2)
                else:
                    await self.phone.becomes(self.phone.link.DISCONNECTED)
                with self.assertRaisesRegex(PhoneError, "NO_BLUETOOTH the iPhone is out of reach"):
                    await asyncio.wait_for(touch, 1)
                self.assertEqual(self.bt.waiting, {})
                self.bt.stop()
                self.phone.other.clear()
                self.phone.connection_status = self.phone.link.CONNECTED
                await self.connect("a")
                self.phone.asked.clear()

    async def test_whoever_stops_a_gesture_waits_for_its_last_report(self):
        """The finger is lifted next, and that must not come first. But a dead line holds nobody up."""
        for dead in False, True:
            with self.subTest(dead=dead):
                ends, over = asyncio.Event(), []

                async def report(data, client, ends=ends, over=over):
                    try:
                        await ends.wait()
                    except asyncio.CancelledError:
                        await ends.wait()
                        over.append(1)
                        raise

                self.bt.channels["touch"].notify_value_for_subscribed_client_async = report
                touch = asyncio.ensure_future(self.bt.send("touch", bytes(13)))
                await rounds()
                touch.cancel()
                await rounds()
                self.assertFalse(touch.done())
                if dead:
                    await self.phone.becomes(self.phone.link.DISCONNECTED)
                else:
                    ends.set()
                await rounds()
                self.assertEqual((touch.cancelled(), over, self.bt.waiting), (True, [1] * (not dead), {}))
                ends.set()

    async def test_a_report_that_is_only_slow_arrives(self):
        ready = asyncio.Event()

        async def slow(data, client):
            await ready.wait()
            return Fake(status=0)

        self.bt.channels["touch"].notify_value_for_subscribed_client_async = slow
        touch = asyncio.ensure_future(self.bt.send("touch", bytes(13)))
        await rounds()
        await self.after(3)
        ready.set()
        await touch
        self.assertEqual((self.phone.asked, self.bt.here(), self.bt.works()), (["services"], ["a"], True))


class SlowWindows(Case):
    """Now and then Windows needs 40 s for an answer that it gives at once if it is asked once more."""

    async def test_it_is_asked_once_more(self):
        phone, asked = Iphone(), []

        async def found(i):
            asked.append(i)
            if len(asked) == 1:
                await asyncio.Event().wait()
            return phone

        with mock.patch.object(bluetooth, "ANSWER", 0.01), mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=found)):
            await self.connect("a")
            await asyncio.sleep(0.1)
            self.assertEqual((asked, self.bt.models), (["a", "a"], {"a": "iPhone14,8"}))

    async def test_nobody_is_asked_twice_at_the_same_time(self):
        asked, ready = [], asyncio.Event()

        async def found(i):
            asked.append(i)
            await ready.wait()
            return Iphone()

        with mock.patch.object(bluetooth, "ANSWER", 600.0), mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=found)):
            await self.connect("a", "b", answered=False)
            self.bt.watch()
            await rounds()
            both = self.bt.links.copy()
            ready.set()
            await self.answered()
            self.assertEqual((sorted(asked), both), (["a", "b"], {"a": None, "b": None}))
            self.assertTrue(all(self.bt.links.values()))

    async def test_after_a_mistake_the_next_round_asks_again(self):
        """Windows may also refuse once, or know nothing of the iPhone yet. That stands in the log, but not every second."""
        for wrong, name in (OSError(0, "busy: BluetoothLE#secret"), "OSError"), (None, "AttributeError"):
            phone, asked, answers = Iphone(), [], [wrong] * 21

            async def found(i, phone=phone, asked=asked, answers=answers):
                asked.append(i)
                answer = answers.pop() if answers else phone
                if isinstance(answer, Exception):
                    raise answer
                return answer

            with self.subTest(name), mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=found)):
                with self.assertLogs("bluetooth", "INFO") as logs:
                    await self.connect("a", kinds=("keys",))
                    for _ in range(20):
                        self.bt.watch()
                        await rounds()
                self.assertEqual((self.bt.links, self.bt.here(), len(asked)), ({}, ["a"], 21))
                self.assertEqual([line for line in logs.output if "connected" not in line], [f"INFO:bluetooth:the iPhone cannot be watched yet: {name}"])
                self.bt.watch()
                await rounds()
                await phone.becomes(phone.link.DISCONNECTED)
                self.assertEqual((self.bt.here(), len(asked)), ([], 22))
                self.bt.stop()
                await rounds()

    async def test_without_an_answer_the_next_round_asks_again(self):
        """Until then nobody would notice that this iPhone goes."""
        phone, silent = Iphone(), True

        async def found(_):
            if silent:
                await asyncio.Event().wait()
            return phone

        with mock.patch.object(bluetooth, "ANSWER", 0.01), mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=found)):
            await self.connect("a")
            await asyncio.sleep(0.1)
            self.assertEqual((self.bt.links, self.bt.here()), ({}, ["a"]))
            silent = False
            self.bt.watch()
            await asyncio.sleep(0.1)
            self.assertIs(self.bt.links["a"][0], phone)
            await phone.becomes(phone.link.DISCONNECTED)
            self.assertEqual(self.bt.here(), [])


class Iphone:
    """A connected iPhone as Windows shows it: BluetoothLEDevice, the service with its model, and the characteristic, all in one."""
    link = HAS_WINRT and bluetooth.BluetoothConnectionStatus

    def __init__(self, text=b"iPhone14,8", **other):
        self.connection_status, self.changed = self.link.CONNECTED, None
        self.text, self.other = text, other  # name of a question -> another answer, a function instead, or a mistake
        self.asked, self.opened, self.closed = [], 0, 0

    async def found(self, _=None):
        return self

    async def becomes(self, status):
        self.connection_status = status
        await asyncio.to_thread(self.changed, self, None)
        await rounds()

    async def answer(self, question, **usual):
        self.asked.append(question)
        other = self.other.get(question, {})
        if callable(other):
            other = await other(self) or {}
        if isinstance(other, Exception):
            raise other
        return Fake(**{"status": bluetooth.GattCommunicationStatus.SUCCESS, "protocol_error": None, **usual, **other})

    def add_connection_status_changed(self, handler):
        self.changed = handler

    def request_preferred_connection_parameters(self, _):
        self.asked.append("short intervals")
        if "short intervals" in self.other:
            raise self.other["short intervals"]
        return Fake(status=bluetooth.BluetoothLEPreferredConnectionParametersRequestStatus.SUCCESS)

    async def get_gatt_services_for_uuid_async(self, uuid, mode):
        assert (uuid, mode.name) == (bluetooth._uuid(0x180A), "UNCACHED")
        found = await self.answer("services", services=[self])
        self.opened += len(found.services)
        return found

    async def open_async(self, mode):
        assert mode.name == "SHARED_READ_ONLY"
        return (await self.answer("open", status=bluetooth.GattOpenStatus.SUCCESS)).status

    async def get_characteristics_for_uuid_async(self, uuid, mode):
        assert (uuid, mode.name) == (bluetooth._uuid(0x2A24), "UNCACHED")
        return await self.answer("parts", characteristics=[self])

    async def read_value_async(self, mode):
        assert mode.name == "UNCACHED"
        return await self.answer("value", value=self.text)

    def close(self):
        self.closed += 1
        raise OSError("closed already")


class Models(Case):
    """Which iPhone is behind a connection. For Windows, each one is just «iPhone»."""

    ALL = ["short intervals", "services", "open", "parts", "value"]

    async def meet(self, **phones):
        """These iPhones connect. The log has to stay free of their ids and of what they say."""
        self.enterContext(mock.patch.object(bluetooth, "BluetoothLEDevice", Fake(from_id_async=lambda i: phones[i].found())))
        with self.assertLogs("bluetooth", "INFO") as logs:
            await self.connect(*phones, kinds=("keys",))
            await rounds()
        return [line.removeprefix("INFO:bluetooth:") for line in logs.output if "connected" not in line]

    async def test_each_one_says_its_model_and_the_service_hears_of_it(self):
        one, two = Iphone(), Iphone(b"iPad16,3")
        self.assertEqual(await self.meet(one=one, two=two), [])
        self.assertEqual(self.bt.models, {"one": "iPhone14,8", "two": "iPad16,3"})
        self.assertEqual(self.changes, [["one", "two"]] * 3)  # connected, and then once for each model
        self.assertEqual((one.asked, two.asked), (self.ALL, self.ALL))  # the short intervals do not wait
        self.assertEqual((one.opened, one.closed, two.opened, two.closed), (1, 1, 1, 1))

    async def test_it_is_asked_once(self):
        for text, models in ((b"iPhone14,8", {"a": "iPhone14,8"}), (b"", {})):
            with self.subTest(text):
                self.bt, phone = Bluetooth(), Iphone(text)
                await self.meet(a=phone)
                await phone.becomes(phone.link.DISCONNECTED)
                await phone.becomes(phone.link.CONNECTED)
                await self.connect(kinds=("keys",))
                await self.connect("a", kinds=("keys",))
                await rounds()
                self.assertEqual((self.bt.models, phone.asked), (models, [*self.ALL, *["short intervals"] * 2]))

    async def test_whatever_is_wrong_leaves_it_out(self):
        status, opening = bluetooth.GattCommunicationStatus, bluetooth.GattOpenStatus
        for says, phone in (
            ("Bluetooth status UNREACHABLE, protocol error None", Iphone(services={"status": status.UNREACHABLE, "services": []})),
            ("no such service", Iphone(services={"services": []})),
            ("Windows does not open the service: ACCESS_DENIED", Iphone(open={"status": opening.ACCESS_DENIED})),
            ("Bluetooth status ACCESS_DENIED, protocol error None", Iphone(parts={"status": status.ACCESS_DENIED})),
            ("no such characteristic", Iphone(parts={"characteristics": []})),
            ("Bluetooth status PROTOCOL_ERROR, protocol error 5", Iphone(value={"status": status.PROTOCOL_ERROR, "protocol_error": 5})),
            ("OSError in ", Iphone(services=OSError("BluetoothLE#secret"))),
            ("RuntimeError in ", Iphone(parts=RuntimeError("BluetoothLE#secret"))),
            *(("not the name of a model", Iphone(text)) for text in (
                b"", b"iPhone", b"iPhone14", b"iPhone14,8\0", b"iPhone14,8 secret", b"secret iPhone14,8", b"Watch7,5", "iPhone1٤,8".encode(), b"\xff")),
        ):
            with self.subTest(says, text=phone.text):
                self.bt, self.changes = Bluetooth(self.changed), []
                said, = await self.meet(secret=phone)
                self.assertIn(f"the iPhone does not say its model: {says}", said)
                self.assertNotIn("secret", said)
                self.assertEqual((self.bt.models, self.changes, self.bt.device()), ({}, [["secret"]], "secret"))
                self.assertEqual(phone.closed, phone.opened)

    async def test_already_open_and_without_short_intervals_it_says_its_model_too(self):
        phone = Iphone(open={"status": bluetooth.GattOpenStatus.ALREADY_OPENED}, **{"short intervals": AttributeError("Windows 10")})
        self.assertEqual(await self.meet(a=phone), ["no short intervals: Windows 10"])
        self.assertEqual(self.bt.models, {"a": "iPhone14,8"})

    async def test_an_iphone_that_does_not_answer_holds_nothing_up(self):
        limits, usual, start = [], asyncio.timeout, self.bt.loop.time()

        async def never(_):
            await asyncio.Event().wait()

        def timeout(seconds):
            limits.append(usual(seconds))
            return limits[-1]

        phone = Iphone(value=never)
        self.enterContext(mock.patch.object(asyncio, "timeout", timeout))
        self.assertEqual(await self.meet(a=phone), [])
        self.assertIsNotNone(self.bt.links["a"][1])  # it has its short intervals
        await self.bt.send("keys", bytes(8))
        self.assertEqual((self.bt.reports, phone.closed), (1, 0))
        limit, = limits
        self.assertLessEqual(limit.when(), self.bt.loop.time() + 10)
        self.assertGreater(limit.when(), start + 9)
        with self.assertLogs("bluetooth", "INFO") as logs:
            limit.reschedule(0)  # the time is over
            await rounds()
        self.assertEqual((len(logs.output), phone.closed, self.bt.models, self.bt.tasks), (1, 1, {}, set()))
        self.assertIn("does not say its model: TimeoutError", logs.output[0])

    async def test_an_iphone_out_of_reach_is_asked_only_when_it_is_back(self):
        """Windows would call it by itself, next to the connection that the iPhone makes."""
        phone = Iphone()
        phone.connection_status = phone.link.DISCONNECTED
        self.assertEqual(await self.meet(a=phone), ["the iPhone is out of reach"])
        self.assertEqual((phone.asked, self.bt.models), (["short intervals"], {}))
        await phone.becomes(phone.link.CONNECTED)
        self.assertEqual((phone.asked[1:], self.bt.models), (self.ALL, {"a": "iPhone14,8"}))

    async def test_no_more_questions_once_it_has_gone(self):
        async def leaves(phone):
            phone.connection_status = phone.link.DISCONNECTED

        for question, asked in (("services", self.ALL[:3]), ("open", self.ALL[:3]), ("parts", self.ALL[:4])):
            with self.subTest(question):
                self.bt, phone = Bluetooth(), Iphone(**{question: leaves})
                said, = await self.meet(a=phone)
                self.assertIn("it is out of reach", said)
                self.assertEqual((phone.asked, phone.closed, self.bt.models), (asked, 1, {}))


if __name__ == "__main__":
    unittest.main()
