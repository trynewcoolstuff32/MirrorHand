# SPDX-License-Identifier: FSL-1.1-MIT
"""Two real programs for the tests of the AI programs.

without arguments    a small MCP server on stdio, in the place of mirrorhand/mcp.py. The real Claude Code starts it
count FILE N         writes settings the way Claude Code does: takes the lock, reads, changes, replaces the file. N times
"""

import json
import os
import sys
import time
from pathlib import Path


def serve():
    sys.stdin.reconfigure(encoding="utf-8")
    tools = [{"name": "look", "description": "Reads the screen", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
             {"name": "act", "description": "Taps", "inputSchema": {"type": "object"}, "annotations": {"destructiveHint": True}}]
    for line in sys.stdin:
        asked = json.loads(line)
        if "id" not in asked:
            continue  # a notification gets no answer
        answer = {"jsonrpc": "2.0", "id": asked["id"]}
        if asked["method"] == "initialize":
            answer["result"] = {"protocolVersion": asked["params"]["protocolVersion"], "capabilities": {"tools": {}},
                                "serverInfo": {"name": "mirrorhand", "version": "0"}}
        elif asked["method"] == "tools/list":
            answer["result"] = {"tools": tools}
        else:
            answer["error"] = {"code": -32601, "message": "unknown method"}
        print(json.dumps(answer), flush=True)


def count(file, times):
    lock = Path(f"{file}.lock")
    for _ in range(times):
        while True:
            try:
                lock.mkdir()
                break
            except OSError:
                time.sleep(0.001)
        settings = json.loads(file.read_text("utf-8"))
        settings["count"] += 1
        fresh = Path(f"{file}.tmp")
        fresh.write_text(json.dumps(settings, indent=2), "utf-8")
        while True:  # Windows refuses while somebody reads the file
            try:
                os.replace(fresh, file)
                break
            except PermissionError:
                time.sleep(0.001)
        lock.rmdir()
        time.sleep(0.002)  # the real ones do not write all the time either


if __name__ == "__main__":
    if sys.argv[1:]:
        count(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        serve()
