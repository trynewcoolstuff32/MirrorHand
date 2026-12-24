# SPDX-License-Identifier: FSL-1.1-MIT
"""Asks a small language model that runs on the iPhone itself: for short texts that shall not leave the person's own devices.

    ask("Which of these is a dessert: soup, cake, salad?") -> «Cake.»
    python -m mirrorhand.helper "Which of these is a dessert: soup, cake, salad?"

Off until the person turns it on in settings.json, see docs/SHORTCUT.md:
    {"helper": {"url": "http://192.168.1.20:8080/v1", "model": "…", "key": "…"}}   an app on the iPhone with the interface of OpenAI
    {"helper": {"shortcut": true}}                                                  the shortcut «MirrorHand Ask»
"""

import argparse
import contextlib
import http.client
import ipaddress
import json
import re
import socket
import sys
import time

from mirrorhand import store
from mirrorhand.link import api
from mirrorhand.model import PhoneError

URL = re.compile(r"http://([A-Za-z0-9._-]{1,253})(?::([0-9]{1,5}))?(/[!-~]*)?")
REACH = 5.0  # s until the other side must have taken the connection
MAX_ANSWER = 2**20  # bytes
THOUGHTS = re.compile(r"\s*<think>.*?</think>", re.S)  # small models may write down what they think before they answer


def ask(prompt, seconds=60.0, shortcut=None):
    """-> the answer as plain text. shortcut: function(prompt, seconds) -> answer or None, for the way over the shortcut, such as Bridge.ask."""
    chosen = (store.load("settings.json") or {}).get("helper")
    chosen, seconds = chosen if isinstance(chosen, dict) else {}, min(600.0, max(1.0, seconds))
    if chosen.get("url"):
        answer = _from_app(chosen, prompt, seconds)
    elif chosen.get("shortcut") is True and shortcut:
        answer = shortcut(prompt, seconds)
        if answer is None:
            raise PhoneError("AI_FAILED", "nothing has come through the shortcut: is it set up as in docs/SHORTCUT.md, and is the iPhone unlocked?")
    else:
        raise PhoneError("NO_HELPER", "no model on the iPhone is set up for this, see docs/SHORTCUT.md")
    answer = THOUGHTS.sub("", answer, count=1).strip()
    if not answer:
        raise PhoneError("AI_FAILED", "the model on the iPhone has given an empty answer")
    return answer


def _from_app(chosen, prompt, seconds):
    url = URL.fullmatch(str(chosen["url"]))
    if not url:
        raise PhoneError("NO_HELPER", "«url» in settings.json must look like http://192.168.1.20:8080/v1")
    question = {"messages": [{"role": "user", "content": prompt}], "stream": False}
    if chosen.get("model"):
        question["model"] = str(chosen["model"])
    try:
        status, content = _post(url[1], int(url[2] or 80), f"{(url[3] or '').rstrip('/')}/chat/completions", question, chosen.get("key"), seconds)
    except TimeoutError:
        raise PhoneError("AI_TIMEOUT", f"the app on the iPhone has not answered within {seconds:g} s") from None
    except (OSError, http.client.HTTPException, OverflowError) as e:
        raise PhoneError("AI_FAILED", f"no connection to the app on the iPhone, it has to be open and in front: {e}") from None
    if status != 200:
        raise PhoneError("AI_FAILED", f"the app on the iPhone says {status}: {content[:200].decode('utf-8', 'replace')}")
    try:
        return str(json.loads(content)["choices"][0]["message"]["content"] or "")
    except (ValueError, LookupError, TypeError):
        raise PhoneError("AI_FAILED", "the app on the iPhone does not answer like the interface of OpenAI") from None


def _from_service(prompt, seconds):
    """The shortcut belongs to the MirrorHand that is running."""
    return api("POST /v1/helper", seconds + 2 * REACH, prompt=prompt, seconds=seconds)["text"]


def _post(host, port, path, body, key, seconds):
    """-> status and content. Raises TimeoutError when the time is up. The time counts for all of it, not for each piece."""
    address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    if not ipaddress.ip_address(address).is_private:
        raise PhoneError("NO_HELPER", f"{host} is not in your own network")
    end = time.monotonic() + seconds
    headers = {"Host": f"{host}:{port}", "Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    with contextlib.closing(http.client.HTTPConnection(address, port, timeout=min(REACH, seconds))) as connection:
        connection.connect()
        line = connection.sock
        line.settimeout(seconds)
        connection.request("POST", path, json.dumps(body), headers)
        with connection.getresponse() as answer:
            content = b""
            while not answer.isclosed():  # it closes itself after the last piece
                if (left := end - time.monotonic()) <= 0:
                    raise TimeoutError
                line.settimeout(left)
                content += answer.read1(MAX_ANSWER)
                if len(content) > MAX_ANSWER:
                    raise http.client.HTTPException("far more text than an answer has")
            return answer.status, content


def main():
    options = argparse.ArgumentParser(prog="python -m mirrorhand.helper", description="Asks the language model on your iPhone.")
    options.add_argument("question")
    options.add_argument("--seconds", type=float, default=60.0, help="how long to wait, default 60")
    wish = options.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(ask(wish.question, wish.seconds, _from_service))
    except PhoneError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
