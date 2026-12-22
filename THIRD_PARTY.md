# Third-party components

This repository contains only the project's own code (FSL-1.1-MIT), except for the MIT-licensed part named under [Code and ideas taken from other projects](#code-and-ideas-taken-from-other-projects). The demo in `docs/` shows the Google app and search results; those belong to their owners. The components below are installed or fetched separately and are not part of the repository.

| Component | License | How it gets onto your PC |
| --- | --- | --- |
| [UxPlay](https://github.com/FDH2/UxPlay) | GPL-3.0-or-later; parts of `lib/` LGPL-2.1-or-later; llhttp MIT | `build.cmd` clones and builds it from its own repository |
| GStreamer, FFmpeg, libplist, OpenSSL 3 and other MSYS2 packages | LGPL, GPL-3.0-or-later (FFmpeg), Apache-2.0 and others, see [MSYS2](https://packages.msys2.org) | `build.cmd` installs them with `pacman` |
| `dns_sd.h` from [mDNSResponder](https://github.com/apple-oss-distributions/mDNSResponder) | BSD-3-Clause | `build.cmd` downloads it at a fixed commit |
| Apple Bonjour Print Services for Windows | Apple software license, no redistribution | installed by you from Apple |
| [pywinrt](https://github.com/pywinrt/pywinrt) (`winrt-*` packages) | MIT | `pip install -r requirements.txt -r requirements-screen.txt` |
| [NumPy](https://numpy.org) | BSD-3-Clause and others | `pip install -r requirements-screen.txt` |
| [Pillow](https://python-pillow.org) | MIT-CMU | `pip install -r requirements-screen.txt` |
| Windows.Media.Ocr | part of Windows | built into Windows |

## Code and ideas taken from other projects

- The touch screen part of the Bluetooth device description in `hid_peripheral.py` follows the layout of [IceScreen Touch](https://github.com/shinplaster/IceScreenTouch), as does the idea to use it with iOS Zoom. IceScreen Touch is licensed as follows:

  > MIT License
  >
  > Copyright (c) 2026 Shin-plaster
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Separate programs

UxPlay runs as a separate program. This project starts it and reads its window; it does not link to UxPlay's code.

If you distribute a bundle that includes `uxplay.exe` or the MSYS2 libraries, you must include their license texts and offer their source code (GPL-3.0 section 6, LGPL-2.1 sections 4 and 6). Do not include Apple's Bonjour installer or `dnssd.dll`.
