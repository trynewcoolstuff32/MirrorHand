# SPDX-License-Identifier: FSL-1.1-MIT
"""The only door to the iPhone: a port of this PC for the person's window, for AI agents and for skills.

A person always wins. If they touch the iPhone while an AI is at work, its gesture stops at once and everything it
sends fails with HUMAN_IN_CONTROL until the person lets it go on. One JSON object per line, one answer per line.

Only keys that follow a paste of the person wait until that has ended: whoever presses Ctrl+V and Enter means both, one after the other.
"""

import asyncio
import contextlib
import hmac
import itertools
import json
import logging
import math
import time

from mirrorhand.link import ACTIONS, HUMAN, PORT, shown
from mirrorhand.model import PhoneError

log = logging.getLogger("control")

AT_WORK = 20.0  # s after its last command an AI still counts as at work: it thinks between two steps
YIELD = 1.5  # s without a touch of the person before an AI that has just begun may start
FORGET = 60.0  # s after which a person who has stopped no longer blocks, unless an AI is waiting
SILENT_FINGER = 1.0  # s; the window repeats the position of a resting finger, so silence means it has crashed
KEEPS = 10.0  # s for which keys wait behind a paste at most. After that they end it, like a touch
MAX_LINE = 1 << 20
KNOCK = 5.0  # s for the first line, which has to show the key, once it has begun. Until then a connection may be silent: the window waits for a touch
STRANGERS = 16  # connections that have not shown the key yet. One more, and the oldest has to go
QUIET = {"text": "", "step": "", "what": ""}
SHORT, WHOLE = 300, 4000  # letters of a question; the second for one that has to be read to its end, such as a message with all who get it
CMD, COPY = 0x88, (0x06, 0x1B)  # both Cmd keys as bits; C and X
ANOTHER = "another iPhone is in use now, and what you wanted to do was meant for the one before: look, then decide"


def _number(msg, key, low, high, default=None):
    v = msg.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ValueError(f"{key} must be a number from {low:g} to {high:g}")
    return v


class Client:
    """One connection. Fingers and keys it holds are let go when it ends."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.fingers, self.keys = {}, False  # id -> time of its last sign of life
        self.gesture = None  # the task that moves the iPhone for it
        self.iphone = None  # the one that the steps of an AI are meant for, as in Control
        self.watching = self.inputs = self.whole = False  # whole: this window shows a question to its end, however long it is
        self.activity = False

    def tell(self, message):
        self.writer.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8", "replace"))  # half an emoji becomes a «?»

    def slow(self):
        return self.writer.transport.get_write_buffer_size() > MAX_LINE

    def gone(self):
        return self.reader.at_eof() or self.writer.transport.is_closing()  # closed in order, or its program was killed


def _stop(gesture):
    """Only once: a second time would interrupt the lifting of its finger."""
    if gesture and not gesture.cancelling():
        gesture.cancel()


class Control:
    def __init__(self, hands, token, status=dict, clock=time.monotonic, more=None, touch=lambda: False):
        """more: command -> function(message) for what only the person may do and what does not touch the iPhone, such as «quit».
        touch: a function that says whether the iPhone knows the touch screen."""
        self.hands, self.token, self.status, self.clock, self.more, self.touch = hands, token.encode(), status, clock, more or {}, touch
        self.clients, self.strangers = set(), []
        self.lock = asyncio.Lock()  # one gesture at a time
        self.running = None  # the task of an AI's gesture; a person cancels it
        self.connected, self.why_not = False, ""  # why the iPhone is not connected, if that is known
        self.battery = None  # percent of the iPhone in use, if it is known
        self.iphone = 0  # another number for each iPhone that has come into use
        self.seen = {}  # name of an AI -> the one that it has looked at. For its next line: some have a new one for each step
        self.sure = asyncio.Event()  # not set: another one is in the picture now, and it is being found out whether it can be touched
        self.sure.set()
        self.ai, self.ai_time = "", -1e9
        self.doing = QUIET  # text: a sentence of a program; step and what: «tap», «Wi-Fi», for a window that speaks the person's language
        self.touched = -1e9  # when the person did something
        self.idle_pause, self.used = 0.0, self.clock()  # s without anybody after which an AI has to be let in again, 0 for never; the last time
        self.blocked = self.refused = False  # refused: an AI waits for the person
        self.held = ""  # who has said «pause»: the person, or a part of MirrorHand that keeps every AI out while it runs
        self.behind, self.paster, self.keeps = None, None, 0.0  # keys that wait: [(client, cmd, message)], for whom, and until when. None: no paste runs
        self.before = False  # whether a touch of the person had blocked every AI already when that part said it
        self.question = None
        self.numbers = itertools.count(1)
        self.last_state = None

    # State

    def _ai_at_work(self):
        return bool(self.ai) and (self.running is not None or self.clock() - self.ai_time < AT_WORK)  # a long text takes longer

    def state(self):
        at_work = self._ai_at_work()
        word = "offline" if not self.connected else "approval" if self.question else "human" if self.blocked else "ai" if at_work else "ready"
        ask = {k: self.question[k] for k in ("id", "text", "yes", "no", "box", "whole", "to", "body") if k in self.question} if self.question else None
        who = self.ai if self.blocked or self.question or at_work else ""
        return {"state": word, "who": who, **(self.doing if at_work else QUIET), "ask": ask, "bluetooth": self.connected,
                "touch": self.connected and self.touch(), "battery": self.battery, "paused": self.blocked}

    def changed(self):
        state = self.state()
        if state != self.last_state:
            self.last_state = state
            self._broadcast({"event": "state", **state}, lambda c: c.watching)

    def set_connected(self, connected, why_not=""):
        self.connected, self.why_not = connected, why_not
        self.changed()

    async def other_iphone(self):
        """What was meant for one iPhone does not go on at another one, whether it comes from an AI or from the person. By now the radio takes nothing any
        more, so this is quick. Afterwards nothing is under way or waits for its turn, and no finger counts as down. An AI has to look first, see _agent()."""
        self.iphone += 1
        self._drop_keys()
        for client in self.clients:
            _stop(client.gesture)
        if self.question and not self.question["answer"].done():
            self.question["answer"].set_exception(PhoneError("CHANGED", ANOTHER))
        async with self.lock:
            for client in self.clients:
                client.fingers, client.keys = {}, False
            self.hands.forget()

    def tell(self, event, **fields):
        """News of another part of the program for everybody who watches. Only from the event loop."""
        self._broadcast({"event": event, **fields}, lambda c: c.watching)

    def _broadcast(self, message, wanted):
        for c in [c for c in self.clients if wanted(c)]:
            c.writer.transport.abort() if c.slow() else c.tell(message)

    # Who may

    def _person(self):
        """A person takes over: stop the AI's gesture, then let the person's own command through."""
        if self._ai_at_work() and not self.blocked:
            self.blocked = True
            self.refused = self.running is not None
        self.touched = self.used = self.clock()
        _stop(self.running)
        self.changed()

    async def _agent(self, client, who, anew=False):
        """Whether an AI may go on. It has seen one iPhone, and at another one its next step would touch whatever is in that place. anew: it is about
        to look, and what comes after that is meant for the one that is here now."""
        idle = 0 < self.idle_pause < self.clock() - self.used
        self._forget()
        if self.blocked or idle:
            why = "the person is using the iPhone" if self.blocked else f"it has rested for {self.idle_pause / 60:.0f} min, so the person decides"
            self.ai, self.blocked, self.refused = who, True, True
            self.changed()
            raise PhoneError("HUMAN_IN_CONTROL", f"{why}; go on after they press Resume")
        while (left := self.touched + YIELD - self.clock()) > 0:
            await asyncio.sleep(left)
        if anew:
            client.iphone = self.seen[who] = self.iphone
        if client.iphone != self.iphone:
            raise PhoneError("CHANGED", ANOTHER)
        self.ai, self.ai_time = who, self.clock()
        self.used = self.ai_time

    def _forget(self):
        """A touch of long ago blocks nobody any more, unless an AI has asked the person to let it go on."""
        if self.blocked and not (self.refused or self.held) and self.clock() - self.touched > FORGET:
            self.blocked = False

    # Commands

    async def handle(self, client, msg):
        cmd, who = msg.pop("cmd", None), msg.pop("who", "")
        if who != HUMAN:
            who = shown(who or "") or "AI"
        if client.iphone is None:
            client.iphone = self.seen.get(who, self.iphone)
        if cmd in ACTIONS:
            return await self._act(client, cmd, who, msg)
        work = {"status": self._status, "watch": self._watch, "activity": self._activity, "ask": self._ask,
                "answer": self._answer, "pause": self._pause, "resume": self._resume}.get(cmd)
        if work:
            return await work(client, who, msg)
        if cmd not in self.more:
            raise ValueError(f"unknown command: {cmd}")
        self._only_the_person(who)
        result = await asyncio.to_thread(self.more[cmd], msg)  # may take a while and must not hold up a gesture
        return result if isinstance(result, dict) else {}

    async def _act(self, client, cmd, who, msg):
        iphone = self.iphone
        await self.sure.wait()
        if not self.connected:
            raise PhoneError("NO_BLUETOOTH", self.why_not or "the iPhone is not connected: check Bluetooth on the iPhone")
        if who == HUMAN:
            if cmd in ("keys", "key", "type") and self.behind is not None and not self.blocked and self.clock() < self.keeps:
                self.behind.append((client, cmd, msg))
                return {}  # at once: the window waits for each answer before it says that MirrorHand has gone
            self._drop_keys()
            return await self._by_hand(client, cmd, msg, iphone)
        await self._agent(client, who)
        async with self.lock:
            await self._agent(client, who)  # the person may have taken over while this one waited
            self._still(iphone, cmd)
            self.running = client.gesture = asyncio.ensure_future(self._move(client, cmd, who, msg))
            self.hands.begin()
            try:
                answer = {**await self.running, "landed": self.hands.landed}
                return {**answer, "late": True} if self.hands.late else answer
            except (PhoneError, OSError) as e:
                if self.hands.gone_out:
                    raise PhoneError("UNKNOWN_RESULT", f"the connection broke in the middle of «{cmd}»: look at the screen before you repeat it") from e
                raise
            except asyncio.CancelledError:
                self._explain(self.running, iphone, cmd)
                raise
            finally:
                self.running = None
                self.ai_time = self.used = self.clock()

    async def _by_hand(self, client, cmd, msg, iphone):
        self._person()
        async with self.lock:
            self._still(iphone, cmd)
            client.gesture = asyncio.ensure_future(self._move(client, cmd, HUMAN, msg))
            try:
                return await client.gesture
            except asyncio.CancelledError:
                self._explain(client.gesture, iphone, cmd)
                raise

    def _drop_keys(self):
        """The person does something else now, so what they have pressed before no longer belongs there: an Enter would send half a message."""
        if self.behind:
            self.behind.clear()

    async def _catch_up(self):
        """The paste is there. Now come the keys that were pressed meanwhile, and those that are pressed until all of them are through."""
        self.keeps = math.inf
        while self.behind:
            client, cmd, msg = self.behind.pop(0)
            if not client.gone():
                with contextlib.suppress(PhoneError, OSError, KeyError, TypeError, ValueError, OverflowError):  # its answer has gone out already
                    await self._by_hand(client, cmd, msg, self.iphone)

    def _still(self, iphone, cmd):
        """Raises if this command was meant for another iPhone than the one that would get it now."""
        if iphone != self.iphone or not self.sure.is_set():
            raise PhoneError("UNKNOWN_RESULT", f"another iPhone came into use before «{cmd}» was over: look at the screen before you go on") from None

    def _explain(self, gesture, iphone, cmd):
        """Raises why this gesture was stopped, if it was not its own program that did it."""
        if gesture.cancelled():
            self._still(iphone, cmd)
        if gesture.cancelled() and self.blocked:
            raise PhoneError("HUMAN_IN_CONTROL", "the person took over in the middle of this step") from None

    async def _move(self, client, cmd, who, msg):
        if client.gone():  # while it waited for its turn
            raise PhoneError("STOPPED", "nobody waits for this any more")
        h = self.hands
        self._broadcast({"event": "input", "who": who, "t": self.clock(), "cmd": cmd, **msg}, lambda c: c.inputs)
        if cmd == "finger":
            n, phase = msg.get("id", 1), msg.get("phase")
            await h.finger(n, phase, *([] if phase == "up" else [msg["x"], msg["y"]]))
            if n in h.fingers:
                client.fingers[n] = self.clock()
            else:
                client.fingers.pop(n, None)
        elif cmd == "keys":
            mods, down = _number(msg, "mods", 0, 255, 0), [c for c in msg.get("down", []) if 0 < c < 256]
            await h.keys(mods, down)
            client.keys = bool(h.held)
            if who == HUMAN and mods & CMD and not mods & ~CMD and down and down[-1] in COPY:
                self.tell("copies")
        elif cmd == "touch":
            hold = {"hold": _number(msg, "hold", 0, 5, 0)} if "hold" in msg else {}
            await h.tap(msg["x"], msg["y"], times=int(_number(msg, "times", 1, 3, 1)), **hold)
        elif cmd == "path":
            await h.path([(x, y) for x, y in msg["points"]], _number(msg, "pause", 0.004, 1, 0.012), _number(msg, "rest", 0, 5, 0))
        elif cmd == "swipe":
            n = max(2, round(_number(msg, "ms", 50, 3000, 300) / 12))
            x1, y1, x2, y2 = (float(msg[k]) for k in ("x1", "y1", "x2", "y2"))
            await h.path([(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)])
        elif cmd == "pinch":
            await h.pinch(msg["x"], msg["y"], msg.get("out", True) is True)
        elif cmd == "type" and "reports" in msg:  # keys by their place: nobody knows yet which characters the iPhone makes of them
            await h.press([*((mods, code) for mods, code in (bytes([*pair]) for pair in msg["reports"])), (0, 0)])
        elif cmd == "type":
            together = int(_number(msg, "together", 0, 6, 0))
            return {"skipped": await h.type(str(msg["text"]), msg.get("whole") is True, msg.get("careful") is True, together)}
        elif cmd == "key":
            await h.key(str(msg["combo"]), int(_number(msg, "repeat", 1, 50, 1)))
        else:
            await h.consumer(msg["usage"])
        if who != HUMAN:  # a live finger of the person does not wait: the next place is on its way already
            await h.arrived()
        return {}

    async def _status(self, client, who, msg):
        return {**self.state(), **self.status()}

    async def _watch(self, client, who, msg):
        self.changed()  # the others get it now, this one as its first line
        client.watching, client.inputs, client.whole = True, bool(msg.get("inputs")), msg.get("whole") is True
        client.tell({"event": "state", **self.state()})

    async def _activity(self, client, who, msg):
        """What an AI is about to do, for the person who watches. Without anything it has finished. Refused while the person uses the
        iPhone, even if the AI only wants to look: they may be typing a password. anew: see _agent()."""
        if who == HUMAN:
            return {}
        if any(msg.get(k) for k in QUIET):
            await self._agent(client, who, msg.get("anew") is True)
        else:
            client.iphone = None
        self.doing = {k: str(msg.get(k) or "")[:120] for k in QUIET}
        client.activity = any(self.doing.values())
        self.ai, self.ai_time = who, self.clock() if client.activity else -1e9
        self.changed()
        return {}

    async def _ask(self, client, who, msg):
        """Ask the person and wait for the answer. box: what it is about on the screen, as [left, top, right, bottom] from 0 to 1.
        whole: the person has to be able to read all of it before they say yes. Without a window that shows it to its end, nobody is asked.
        to, body: the same once more in parts, for a message: who gets it, and what it says. A window may show these in place of the text."""
        box = [float(v) for v in msg.get("box") or ()]
        if box and not (len(box) == 4 and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
            raise ValueError("box must be left, top, right, bottom from 0 to 1")
        if self.question:
            raise PhoneError("BUSY", "the person is still being asked something else")
        text, whole = str(msg["text"]), msg.get("whole") is True
        parts = {k: str(msg[k]) for k in ("to", "body") if whole and msg.get(k)}
        if whole and max(map(len, (text, *parts.values()))) > WHOLE:
            raise ValueError(f"a question has at most {WHOLE} letters")
        if whole and not any(c.watching and c.whole and not c.gone() for c in self.clients):
            raise PhoneError("NOT_SHOWN", "no window of MirrorHand is open that shows a long question to its end, so nobody was asked")
        self.ai, self.ai_time = who, self.clock()
        answer = asyncio.get_running_loop().create_future()
        self.question = {"id": next(self.numbers), "text": text if whole else text[:SHORT], "yes": str(msg.get("yes", "Yes"))[:40],
                         "no": str(msg.get("no", "No"))[:40], "box": box or None, "answer": answer, "client": client,
                         **({"whole": True} if whole else {}), **parts}
        self.changed()
        try:
            return {"answer": "yes" if await asyncio.wait_for(answer, _number(msg, "seconds", 1, 600, 60)) else "no"}
        except TimeoutError:
            return {"answer": "nobody"}
        finally:
            self.question, self.ai_time = None, self.clock()  # the AI goes on, however long the person has thought about it
            self.changed()

    async def _answer(self, client, who, msg):
        self._only_the_person(who)
        q = self.question
        if not q or q["id"] != msg.get("id") or q["answer"].done():
            raise PhoneError("TOO_LATE", "this question is no longer open")
        if q.get("whole") and msg.get("yes") is True and msg.get("whole") is not True:
            raise PhoneError("NOT_SHOWN", "a yes counts only from a window that has shown this question to its end")
        self.used = self.clock()
        q["answer"].set_result(msg.get("yes") is True)
        return {}

    async def _pause(self, client, who, msg):
        """by: the name of a part that keeps every AI out while it runs. It takes that back with «resume over», but never what was there before."""
        by = msg.get("by")
        if by is None:
            self.held = HUMAN
        elif not self.held:
            self.held, self.before = str(by), self.blocked
        self.blocked = True
        _stop(self.running)
        self.changed()
        return {}

    async def _resume(self, client, who, msg):
        """The answer is the state before. Without «begin» and «over» the person lets every AI go on.
        begin: they have just started something that is no AI. It need not wait until their last touch is long ago, but only if nobody else is at
        work, and a pause stays.
        over: the name of something that was not an AI and has ended, for example a skill. If only a touch of the person has stopped it, nobody
        waits for them any more. After «pause» they decide themselves. What had blocked every AI before a part said «pause» goes on.
        idle: there is no picture, so no AI is at work, even if one was a moment ago. One that has to wait for the person goes on waiting.
        keys: with «begin», what the person types from now on waits until «over» from the same connection. There, false means that nothing was
        pasted: then these keys are forgotten. So are those that have waited for too long. -> "forgotten": how many"""
        self._only_the_person(who)
        begin, over, before = msg.get("begin") is True, msg.get("over"), self.state()
        if msg.get("idle") is True:
            if before["state"] == "ai" and self.running is None:
                self.ai_time = -1e9
                self.changed()
            return {**{name: before[name] for name in ("state", "who")}, "forgotten": 0}
        if over is not None and over == self.ai:
            self.ai_time = -1e9  # it has ended, so the next key of the person interrupts nobody
        if before["state"] == "ready" if begin else over is None or over == (self.held or self.ai):
            if over is None:
                self.touched = -1e9
            stays = over is not None and over == self.held and self.before
            self.blocked, self.refused, self.held, self.before = stays, stays and self.refused, "", False
            self._forget()
            self.used = self.clock()
            self.changed()
            if begin and msg.get("keys") is True and self.paster is None:
                self.behind, self.paster, self.keeps = [], client, self.clock() + KEEPS
                for c in [c for c in self.clients if c.keys]:  # that they let go of it would wait as well, and the iPhone repeats what is held
                    await self._let_go(c, [], True)
                    c.keys = False
        forgotten = 0
        if over is not None and client is self.paster:
            if msg.get("keys") is not False and not self.blocked and self.clock() < self.keeps:
                await self._catch_up()
            forgotten, self.behind, self.paster = len(self.behind), None, None
        return {**{name: before[name] for name in ("state", "who")}, "forgotten": forgotten}

    def _only_the_person(self, who):
        if who != HUMAN:
            raise PhoneError("NOT_ALLOWED", "only the person can do that")

    # Connections

    async def serve(self, port=PORT):
        """Listens on this PC only. Taking the port first keeps a second copy from touching Bluetooth."""
        return await asyncio.start_server(self._client, "127.0.0.1", port, limit=MAX_LINE)

    async def _client(self, reader, writer):
        client = Client(reader, writer)
        self.clients.add(client)
        self.strangers.append(client)
        if len(self.strangers) > STRANGERS:
            self.strangers.pop(0).writer.transport.abort()
        try:
            while line := await self._line(client):
                msg = self._request(line)
                if msg is None:
                    break
                if client in self.strangers:
                    self.strangers.remove(client)
                answer = await self._answer_to(client, msg)
                if answer is not None:
                    client.tell(answer)
                await writer.drain()
        except (ValueError, ConnectionError, TimeoutError):  # a line without end, or the other side has gone
            pass
        finally:
            if client in self.strangers:
                self.strangers.remove(client)
            await self._leave(client)
            self.clients.discard(client)
            writer.close()

    async def close(self):
        """Hang up on everybody, also in the middle of a long text, and wait until what they hold on the iPhone is let go."""
        for client in self.clients:
            client.writer.close()
        self._forget_the_gone()  # watch_over may be the part that has ended because of a mistake
        while self.clients:
            await asyncio.sleep(0.01)

    async def _line(self, client):
        if client not in self.strangers:
            return await client.reader.readline()
        first = await client.reader.read(1)
        async with asyncio.timeout(KNOCK):
            return first and first + await client.reader.readline()

    def _request(self, line):
        """A web page can send text to this port, but it cannot read the token from the file."""
        with contextlib.suppress(ValueError):
            msg = json.loads(line)
            if isinstance(msg, dict) and hmac.compare_digest(str(msg.pop("token", "")).encode(), self.token):
                return msg
        log.warning("a request without the right token, connection closed")
        return None

    async def _answer_to(self, client, msg):
        try:
            result = await self.handle(client, msg)
            return None if result is None else {"ok": True, **result}
        except PhoneError as e:
            return {"ok": False, "code": e.code, "detail": e.detail}
        except (KeyError, TypeError, ValueError, OverflowError) as e:
            return {"ok": False, "code": "BAD_COMMAND", "detail": f"missing: {e}" if isinstance(e, KeyError) else str(e)}
        except OSError as e:
            log.warning("the report did not go out: %s", e)
            return {"ok": False, "code": "NO_BLUETOOTH", "detail": "the iPhone did not take the command"}

    async def _leave(self, client):
        if client is self.paster:
            self.behind = self.paster = None
        if client.activity:
            self.doing, self.ai_time = QUIET, -1e9
            self.changed()
        await self._let_go(client, list(client.fingers), client.keys)

    async def _let_go(self, client, fingers, keys):
        if fingers or keys:
            with contextlib.suppress(PhoneError, OSError):
                async with self.lock:
                    if fingers:
                        await self.hands.lift(*fingers)
                    if keys:
                        await self.hands.let_go()
        for n in fingers:  # not before: if MirrorHand ends while the watch waits for its turn, somebody still has to lift them
            client.fingers.pop(n, None)

    async def watch_over(self, every=0.25):
        """Runs as long as the service: lifts forgotten fingers, and notices when an AI has finished or its program was ended."""
        while True:
            await asyncio.sleep(every)
            now = self.clock()
            self._forget_the_gone()
            for c in list(self.clients):
                await self._let_go(c, [n for n, t in c.fingers.items() if now - t > SILENT_FINGER], False)
            self._forget()
            self.changed()

    def _forget_the_gone(self):
        for c in self.clients:
            if c.gone():  # who stops an AI does not want the rest of its text either
                _stop(c.gesture)
        if (q := self.question) and q["client"].gone() and not q["answer"].done():
            q["answer"].set_result(False)  # the person would allow something that nobody does any more
