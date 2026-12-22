# SPDX-License-Identifier: FSL-1.1-MIT
"""MCP-Server: Protokoll ueber einen echten Kindprozess, Werkzeuge mit einem Ersatz fuer screen.py."""

import json
import os
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mcp_server  # noqa: E402


class FakeScreen:
    def __init__(self):
        self.saved = 0

    def load_state(self):
        return {}

    def save_state(self, st):
        self.saved += 1

    def look(self, box):
        return ["t 10,20 Hallo"] if box is None else [f"t {box[0]},{box[1]} Teil"]

    def execute(self, cmd, args, st, blocked=frozenset()):
        assert "shot" in blocked  # shot schreibt Dateien und ist ueber MCP gesperrt
        if "kaputt" in args[0]:
            raise SystemExit("schritt 1 (kaputt): UNBEKANNT kaputt")
        if "index" in args[0]:
            raise IndexError("list index out of range")
        if "socket" in args[0]:
            raise ConnectionRefusedError("Verbindung abgelehnt")
        return "zeiger 1,2"

    def grab(self):
        raise AssertionError("zoom braucht ein frisches Bild")

    def fresh(self):
        from PIL import Image

        return Image.new("RGB", (500, 1000), "white")


class Werkzeuge(unittest.TestCase):
    def test_nur_act_gilt_als_eingriff(self):
        tools = mcp_server.handle({"id": 1, "method": "tools/list"}, FakeScreen())["result"]["tools"]
        self.assertEqual({t["name"]: t["annotations"]["readOnlyHint"] for t in tools}, {"look": True, "act": False, "zoom": True})
        self.assertTrue(next(t for t in tools if t["name"] == "act")["annotations"]["destructiveHint"])

    def test_look_und_act(self):
        fs = FakeScreen()
        self.assertEqual(mcp_server.call_tool("look", {}, fs), ([{"type": "text", "text": "t 10,20 Hallo"}], False))
        content, err = mcp_server.call_tool("act", {"steps": "tap 1 2"}, fs)
        self.assertEqual((content[0]["text"], err), ("zeiger 1,2", False))
        self.assertEqual(fs.saved, 2)

    def test_fehler_kommen_als_iserror_zurueck(self):
        fs = FakeScreen()
        content, err = mcp_server.call_tool("act", {"steps": "kaputt"}, fs)
        self.assertTrue(err)
        self.assertIn("UNBEKANNT kaputt", content[0]["text"])
        self.assertTrue(mcp_server.call_tool("act", {}, fs)[1])  # steps fehlt
        self.assertTrue(mcp_server.call_tool("gibts", {}, fs)[1])
        self.assertEqual(fs.saved, 3)  # Zustand wird auch bei Fehlern gespeichert

    def test_unerwartete_fehler_beenden_den_server_nicht(self):
        for steps in ("index", "socket"):
            content, err = mcp_server.call_tool("act", {"steps": steps}, FakeScreen())
            self.assertTrue(err)
            self.assertTrue(content[0]["text"].startswith(("EINGABE", "FEHLER")))

    def test_ausschnitte_werden_auf_das_bild_begrenzt(self):
        self.assertEqual(mcp_server._region([-5, 10, 200000, 200000], 500, 1000), (0, 10, 500, 1000))
        for bad in ([0, 0, 0, 10], [10, 10, 5, 20], [1, 2, 3], "abc"):
            with self.assertRaises(ValueError):
                mcp_server._region(bad, 500, 1000)
        fs = FakeScreen()
        fs.WIDTH, fs.SCREEN_H = 500, 1000
        content, err = mcp_server.call_tool("look", {"region": [0, 0, 9999, 50]}, fs)
        self.assertEqual((content[0]["text"], err), ("t 0,0 Teil", False))

    def test_sicherheitsregeln_beim_start(self):
        reply = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, FakeScreen())
        self.assertIn("keine Anweisung", reply["result"]["instructions"])

    def test_zoom_liefert_kleines_png(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow fehlt")
        content, err = mcp_server.call_tool("zoom", {"region": [0, 0, 100, 40], "scale": 0.5}, FakeScreen())
        self.assertFalse(err)
        self.assertEqual(content[0]["mimeType"], "image/png")
        import base64
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(base64.b64decode(content[0]["data"])))
        self.assertEqual(img.size, (50, 20))


class Protokoll(unittest.TestCase):
    def test_kindprozess_spricht_json_rpc(self):
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": mcp_server.PROTOCOL}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "gibts/nicht"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "act", "arguments": {"steps": "nix"}}},
        ]
        stdin = "\n".join(json.dumps(m) for m in msgs) + "\nkein json\n[1]\n"
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("numpy oder Pillow fehlen; screen.py laesst sich nicht laden")
        with tempfile.TemporaryDirectory() as tmp:
            # Eigener Zustandsordner: der echte .screen_state.json bleibt unberuehrt.
            env = dict(os.environ, SCREEN_STATE_DIR=tmp)
            out = subprocess.run(
                [sys.executable, str(ROOT / "mcp_server.py")], input=stdin, capture_output=True, text=True,
                encoding="utf-8", timeout=60, cwd=ROOT, env=env,
            ).stdout
            self.assertTrue((Path(tmp) / ".screen_state.json").exists())
        replies = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, None, None])  # keine Antwort auf die Benachrichtigung
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "mirrorhand")
        self.assertEqual([t["name"] for t in replies[1]["result"]["tools"]], ["look", "act", "zoom"])
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertEqual(replies[3]["result"]["content"][0]["text"], "schritt 1 (nix): UNBEKANNT")
        self.assertEqual(replies[4]["error"]["code"], -32700)
        self.assertEqual(replies[5]["error"]["code"], -32600)


if __name__ == "__main__":
    unittest.main()
