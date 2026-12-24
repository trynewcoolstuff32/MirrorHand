# SPDX-License-Identifier: FSL-1.1-MIT
"""An iPhone in the list of devices.py, for tests that need one there."""

import time

from mirrorhand import devices


def met(channel, key, name="", model=""):
    """It has connected over "bluetooth" or has shown its screen over "airplay". Returns it as devices.known() does."""
    devices.in_use([key]) if channel == "bluetooth" else devices.in_use([], (key, name, model), began=time.time())
    data = devices._read()
    found = next(d for d in data["devices"] if key.endswith(d["keys"].get(channel, "nobody")))
    return devices._public(data, found)
