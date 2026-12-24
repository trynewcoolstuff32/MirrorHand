# SPDX-License-Identifier: FSL-1.1-MIT
"""No test uses the radio: Player takes the place of a real iPhone. fixtures/ams.jsonl is what one has sent, with invented titles, see THIRD_PARTY.md."""

import asyncio
import contextlib
import io
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import gatt_double  # first: it skips these tests if winrt is missing

# isort: split
from mirrorhand import gatt, media, store
from mirrorhand.gatt import Line
from mirrorhand.media import AMS, BATTERY, BUTTONS, COMMAND, LEVEL, UPDATE, WHOLE, Battery, Media, Playing
from mirrorhand.model import PhoneError
from tests.gatt_double import ERROR, ID, OK

SONG = {(0, 0): "Musik", (0, 1): "1,1.0,12.5", (0, 2): "0.5", (2, 0): "Die Nachbarn", (2, 1): "Am See", (2, 2): "Guten Morgen", (2, 3): "200.25"}


class Player(gatt_double.Speaker):
    """An iPhone that speaks AMS as Apple describes it, in packets of so many bytes."""

    NAMES = {COMMAND: "buttons", UPDATE: "music", WHOLE: ""}

    def __init__(self, phone, song=None, buttons=bytes(range(11))):
        super().__init__(phone)
        phone.speakers[AMS] = self
        self.values = {value: text.encode() for value, text in (SONG if song is None else song).items()}
        self.buttons, self.packet, self.wanted, self.asked, self.pressed = buttons, 100, [], None, []

    def subscribed(self, uuid):
        if uuid == COMMAND:
            self.send(COMMAND, self.buttons)

    def tell(self, *values):
        for value in values or self.wanted:
            data = self.values.get(value, b"")
            self.send(UPDATE, bytes([*value, len(data) > self.packet]) + data[:self.packet])

    def write(self, uuid, data):
        if uuid == UPDATE:
            self.wanted += (new := [(data[0], attribute) for attribute in data[1:]])
            self.tell(*new)
        elif uuid == WHOLE:
            self.asked = tuple(data)
        else:
            self.pressed.append(data[0])
        return (OK,)

    def read(self, uuid):
        value = self.values.get(self.asked, b"")
        return (0, value) if value else (0xA2, None)

    def play(self, **song):
        names = {"app": (0, 0), "state": (0, 1), "volume": (0, 2), "artist": (2, 0), "album": (2, 1), "title": (2, 2), "duration": (2, 3)}
        self.values |= {names[name]: text.encode() for name, text in song.items()}
        self.tell(*(names[name] for name in song))


class Gauge(gatt_double.Speaker):
    NAMES = {LEVEL: "battery"}

    def __init__(self, phone, level=40):
        super().__init__(phone)
        phone.speakers[BATTERY] = self
        self.level = bytes([level])

    def read(self, uuid):
        return 0, self.level

    def change(self, level):
        self.level = bytes([level])
        self.send(LEVEL, self.level)


class Base(gatt_double.Base):
    def make(self):
        phone = gatt_double.Phone()
        self.player, self.gauge = Player(phone), Gauge(phone)
        return phone

    async def start(self):
        self.heard, self.levels, self.current = [], [], ID
        self.media = Media(self.heard.append)
        self.task = asyncio.create_task(Line(lambda: self.current, self.media, Battery(self.levels.append)).watch())
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task
        self.assertTrue(self.phone.is_free())
        self.assertNotIn("Traceback", self.log.getvalue())

    async def shown(self, **expected):
        """Waits until this is told, and returns it."""
        await self.until(lambda: self.heard and all(getattr(self.heard[-1], name) == value for name, value in expected.items()), f"{expected}")
        return self.heard[-1]


class Listening(Base):
    async def test_what_is_playing(self):
        await self.start()
        now = await self.shown(title="Guten Morgen")
        self.assertEqual((now.app, now.artist, now.album, now.duration, now.rate, now.playing, now.volume),
                         ("Musik", "Die Nachbarn", "Am See", 200.25, 1.0, True, 0.5))
        self.assertEqual(now.buttons, tuple(BUTTONS))
        self.assertAlmostEqual(now.at, time.time(), delta=20)
        self.assertEqual(len(self.heard), 1)  # seven packets, one report

    async def test_the_position_goes_on(self):
        await self.start()
        first = await self.shown(title="Guten Morgen")
        self.assertGreaterEqual(first.position, 12.5)
        await asyncio.sleep(0.1)
        later = self.media.playing()
        self.assertAlmostEqual(later.position - first.position, later.at - first.at, delta=0.01)
        with mock.patch.object(time, "time", return_value=time.time() + 1000):
            self.assertEqual(self.media.playing().position, 200.25)  # never beyond the end
        self.player.play(state="1,2.0,50")
        fast = await self.shown(rate=2.0)
        with mock.patch.object(time, "time", return_value=fast.at + 10):
            self.assertAlmostEqual(self.media.playing().position, fast.position + 20, delta=0.01)
        self.player.play(state="0,1.0,60.5")  # paused: it stands still, whatever the rate says
        await self.shown(playing=False, rate=0.0, position=60.5)

    async def test_a_radio_station_has_no_end(self):
        self.player.values |= {(2, 3): b"", (0, 1): b"1,1.0,5000"}
        await self.start()
        now = await self.shown(title="Guten Morgen", duration=0.0)
        self.assertGreaterEqual(now.position, 5000)

    async def test_a_long_title_is_asked_for(self):
        title = "Am Morgen früh " * 12
        self.player.values[2, 2] = title.encode()
        await self.start()
        await self.shown(title=title.strip(), artist="Die Nachbarn")
        self.assertEqual(self.player.asked, (2, 2))

    async def test_endless_titles_are_cut(self):
        self.player.values |= {(2, 2): b"x" * 500, (2, 0): "Zwei\nZeilen \u202eund mehr".encode()}
        await self.start()
        await self.shown(title="x" * 200 + "…", artist="Zwei Zeilen und mehr")

    async def test_the_rest_of_the_last_title_does_not_replace_the_next_one(self):
        self.player.values[2, 2] = b"the first " * 20
        usual, slow = self.player.write, self.phone.radio

        def write(uuid, data):
            if uuid == WHOLE:
                self.player.play(title="the second")
            return usual(uuid, data)

        self.player.write, self.player.read = write, lambda uuid: (0, b"the first " * 20)

        async def radio():
            await slow()
            await asyncio.sleep(0.02)  # the next title arrives before the rest of the last one

        self.phone.radio = radio
        await self.start()
        await self.shown(title="the second")
        await self.quiet()
        self.assertFalse([now for now in self.heard if now.title == ("the first " * 20).strip()])

    async def test_a_long_title_that_is_gone(self):
        self.player.values[2, 2] = b"y" * 120
        self.player.read = lambda uuid: (0xA2, None)
        await self.start()
        await self.shown(title="y" * 100)

    async def test_nothing_is_playing(self):
        self.player.values, self.player.buttons = {}, bytes([6, 5])
        await self.start()
        now = await self.shown(buttons=("louder", "quieter"))
        self.assertEqual((now.title, now.playing, now.position, now.duration, now.volume), ("", False, 0.0, 0.0, None))

    async def test_nonsense(self):
        self.player.values |= {(0, 1): b"1,nan,inf", (0, 2): b"7", (2, 3): b"-inf"}
        await self.start()
        now = await self.shown(title="Guten Morgen")
        self.assertEqual((now.playing, now.rate, now.position, now.duration, now.volume), (True, 0.0, 0.0, 0.0, 1.0))
        self.assertTrue(json.dumps(vars(now), allow_nan=False))
        for data in b"", b"\2\2", b"\1\2\0" + b"9", b"\7\7\0x":
            self.player.send(UPDATE, data)
        self.player.play(volume="loud", state="1")
        await self.shown(volume=0.0, position=0.0)

    async def test_the_same_again_is_no_news(self):
        await self.start()
        await self.shown(title="Guten Morgen")
        self.player.tell()
        await self.quiet()
        await self.quiet()
        self.assertEqual(len(self.heard), 1)

    async def test_the_end(self):
        await self.start()
        await self.shown(title="Guten Morgen")
        self.phone.leave()
        await self.shown(title="", at=0.0, buttons=())
        self.assertEqual((self.media.playing(), self.levels[-1]), (Playing(), None))
        self.phone.come_back()
        await self.shown(title="Guten Morgen")

    async def test_switched_off(self):
        """Then nothing at all is asked of the iPhone, so that the person has a way back if this disturbs anything."""
        store.save("settings.json", {"media": False})
        await self.start()
        await self.quiet()
        self.media.over()  # there was no session
        self.assertEqual((self.heard, self.levels, self.asked_for, self.phone.done), ([], [], [], []))
        with self.assertRaisesRegex(PhoneError, "NO_MEDIA it is switched off in the settings"):
            await self.media.press("play")
        store.save("settings.json", {})
        await self.shown(title="Guten Morgen")
        await self.until(lambda: self.levels == [40])
        store.save("settings.json", {"media": False})
        await self.until(self.phone.is_free)
        self.assertEqual((self.heard[-1], self.levels[-1]), (Playing(), None))

    async def test_an_iphone_that_does_not_want_to_tell(self):
        usual = self.player.write
        self.player.write = lambda uuid, data: (ERROR, 0xA1)
        await self.start()
        await self.until(lambda: self.media.problem)
        self.assertEqual(str(self.media.problem), "NO_MEDIA it does not say what it plays")
        self.player.write = usual
        await self.shown(title="Guten Morgen")

    async def test_no_title_in_the_log(self):
        store.save("settings.json", {"notices": True})

        def fails(playing):
            raise ValueError(playing.title, playing)

        task = asyncio.create_task(Line(lambda: ID, Media(fails)).watch())
        await self.until(lambda: "music: the listener failed with ValueError" in self.log.getvalue())
        task.cancel()
        await asyncio.wait({task})
        self.assertTrue(self.phone.is_free())
        said = f"{self.log.getvalue()}{Playing(app='Musik', title='Guten Morgen', artist='Die Nachbarn', album='Am See')!r}"
        for secret in "Musik", "Morgen", "Nachbarn", "See":
            self.assertNotIn(secret, said)
        self.assertEqual({path.name for path in self.home.iterdir()} - {"settings.json"}, set())


class Pressing(Base):
    async def test_every_button(self):
        await self.start()
        await self.shown(title="Guten Morgen")
        for button in BUTTONS:
            await self.media.press(button)
        self.assertEqual(self.player.pressed, [0, 1, 2, 3, 4, 5, 6, 9, 10])

    async def test_volume_goes_step_by_step(self):
        """Two programs at once, and an iPhone that forgets what comes together."""
        await self.start()
        await self.shown(title="Guten Morgen")
        began = time.monotonic()
        await asyncio.gather(self.media.press("louder", 5), self.media.press("quieter", 3))
        self.assertEqual(self.player.pressed, [5] * 5 + [6] * 3)
        self.assertGreater(time.monotonic() - began, 6 * media.STEP * 0.8)

    async def test_no_such_button(self):
        await self.start()
        await self.shown(title="Guten Morgen")
        for button, times in ("eject", 1), ("next", 2), ("louder", 0), ("louder", 17), ("louder", True), ("louder", "2"), ("louder", 1.0):
            with self.assertRaisesRegex(PhoneError, "BAD_REQUEST «button» must be one of play, .*, and «times» 1, or up to 16 for louder and quieter"):
                await self.media.press(button, times)
        self.assertEqual(self.player.pressed, [])

    async def test_a_button_that_is_not_there(self):
        self.player.buttons = bytes([5, 6])
        await self.start()
        await self.shown(title="Guten Morgen")
        with self.assertRaisesRegex(PhoneError, "NO_MEDIA the iPhone does not take «next» now"):
            await self.media.press("next")
        self.assertEqual(self.player.pressed, [])

    async def test_an_iphone_that_has_not_said_its_buttons(self):
        self.player.subscribed = lambda uuid: None
        await self.start()
        await self.shown(title="Guten Morgen", buttons=())
        await self.media.press("next")
        self.assertEqual(self.player.pressed, [3])

    async def test_the_iphone_refuses(self):
        await self.start()
        await self.shown(title="Guten Morgen")
        self.player.write = lambda uuid, data: (ERROR, 0xA0)
        with self.assertRaisesRegex(PhoneError, "NO_MEDIA the iPhone does not take «play»"):
            await self.media.press("play")

    async def test_without_an_iphone(self):
        self.phone.leave()
        await self.start()
        await self.until(lambda: self.media.problem)
        with self.assertRaisesRegex(PhoneError, "NO_MEDIA the iPhone is not connected over Bluetooth"):
            await self.media.press("play")


class Power(Base):
    async def test_the_level_and_its_changes(self):
        await self.start()
        await self.until(lambda: self.levels)
        self.gauge.change(41)
        await self.until(lambda: self.levels == [40, 41])
        for nonsense in b"", b"\xff":
            self.gauge.send(LEVEL, nonsense)
        await self.quiet()
        self.phone.leave()
        await self.until(lambda: self.levels == [40, 41, None])

    async def test_music_goes_on_without_it(self):
        self.gauge.offers = False
        await self.start()
        await self.shown(title="Guten Morgen")
        await self.until(lambda: "battery: NO_BATTERY the iPhone does not offer its battery level to this PC" in self.log.getvalue())
        self.assertEqual({*self.levels}, {None})


class Recorded(gatt_double.Base):
    """What a real iPhone has sent, packet by packet."""

    def make(self):
        return gatt_double.Phone()

    async def test_the_recording(self):
        lines = [json.loads(line) for line in (ROOT / "tests/fixtures/ams.jsonl").read_text("utf-8").splitlines()]
        player, heard = Player(self.phone, {}), []
        player.subscribed = lambda uuid: None
        player.tell = lambda *values: None
        listener = Media(heard.append)
        task = asyncio.create_task(Line(lambda: ID, listener).watch())
        self.addCleanup(task.cancel)
        await self.until(lambda: len(player.written) == 2)
        # With the same registrations as the program that made the recording, except for the queue, which nobody needs
        self.assertEqual(player.written, [bytes.fromhex(line["hex"]) for line in lines if "Entity Update" in line["source"] and line["kind"] == "write"][::2])
        parts, states = {"AMS Remote Command": COMMAND, "AMS Entity Update": UPDATE}, {}
        for line in lines:
            if line["kind"] == "notify":
                player.send(parts[line["source"]], bytes.fromhex(line["hex"]))
                await asyncio.sleep(0.01)  # the times of the recording do not matter
                states[line["ms"]] = listener.playing()
        first, paused, second = states[958], states[9220], states[16001]
        self.assertEqual((first.app, first.title, first.artist, first.duration, first.volume, first.playing),
                         ("YouTube Music", "Gece Yolculuğu", "Kara Bulut", 128.381, 0.375, True))
        self.assertEqual(first.buttons, ("play", "pause", "toggle", "next", "previous", "louder", "quieter", "forward", "back"))
        self.assertEqual((paused.playing, paused.position), (False, 38.365))
        self.assertEqual((second.title[:29], second.artist, second.duration), ("Kara Bulut - Gece Yolculuğu (", "Örnek Sanatçı", 224.901))
        self.assertEqual((states[738].title, states[725].buttons, listener.playing().volume), ("", ("louder", "quieter"), 0.4375))


class Check(Base):
    async def check(self, *args, **options):
        said = []
        works = await media.check(*args, say=said.append, seconds=0.1, **options)
        return works, "\n".join(said)

    async def test_everything_works(self):
        self.player.values[2, 2] = b"Guten Morgen, liebe Leute" * 6
        works, said = await self.check([ID])
        self.assertTrue(works, said)
        for line in ("  ok      buttons that it takes now, by number: 0 1 2 3 4 5 6 7 8 9 10", "  ok      entity 2, attribute 0, flags 0: 12 bytes",
                     "  ok      entity 2, attribute 2, flags 1: 100 bytes", "  ok      asked for the whole of entity 2, attribute 2: 150 bytes",
                     "Result: reports about music work", "  ok      read its level: 1 byte, a valid percentage", "Result: reports about the battery work"):
            self.assertIn(line, said.splitlines())
        for secret in "Musik", "Morgen", "Nachbarn", "See", "40", "12.5":
            self.assertNotIn(secret, said)
        self.assertEqual((self.player.pressed, self.phone.is_free()), ([], True))

    async def test_nothing_was_played(self):
        self.player.values, self.player.tell, self.player.subscribed = {}, lambda *values: None, lambda uuid: None
        works, said = await self.check([ID])
        self.assertFalse(works)
        self.assertIn("by number: it has not said", said)
        self.assertIn("FAILED  it says nothing about music: play something on the iPhone and try again", said)
        self.assertIn("Result: reports about the battery work", said)

    async def test_the_whole_of_an_empty_value(self):
        self.player.values = {}
        self.assertIn("asked for the whole of entity 0, attribute 0: nothing there", (await self.check([ID]))[1])

    async def test_no_level(self):
        self.gauge.level = b"\xff"
        works, said = await self.check([ID])
        self.assertFalse(works)
        self.assertIn("FAILED  no usable answer: 1 bytes", said)
        self.gauge.read = lambda uuid: (0xA2, None)
        self.assertIn("FAILED  no usable answer: 0 bytes", (await self.check([ID]))[1])

    async def test_no_iphone(self):
        with mock.patch.object(gatt, "paired", return_value=[]):
            works, said = await self.check()
        self.assertFalse(works)
        self.assertIn("connect the iPhone with this PC over Bluetooth first", said)


class Program(unittest.TestCase):
    def test_usage(self):
        done = subprocess.run([sys.executable, "-m", "mirrorhand.media"], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((done.returncode, done.stdout), (2, "Usage: python -m mirrorhand.media --check [Bluetooth id]\n"), done.stderr)

    def test_no_text_in_what_is_printed_by_mistake(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            print(Playing(title="Guten Morgen", duration=3.0))
        self.assertNotIn("Morgen", out.getvalue())


if __name__ == "__main__":
    unittest.main()
