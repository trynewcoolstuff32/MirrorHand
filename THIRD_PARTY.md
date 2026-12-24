# Third-party components

This repository contains the project's own code (FSL-1.1-MIT), the parts named under [Code and ideas taken from other projects](#code-and-ideas-taken-from-other-projects), and patches for UxPlay (GPL-3.0-or-later, see [Separate programs](#separate-programs)). The demo in `docs/` shows the Google app and search results; those belong to their owners. The components below are not part of the repository. An installer is not published yet. It will bring those along that MirrorHand needs to run, with their license texts in its folders `licenses` and `uxplay\licenses`. The table says how you get them without it.

| Component | License | How it gets onto your PC |
| --- | --- | --- |
| [UxPlay](https://github.com/FDH2/UxPlay), changed by the patches in `uxplay/` | GPL-3.0-or-later; parts of `lib/` LGPL-2.1-or-later; llhttp MIT | `build.cmd` clones and builds it from its own repository |
| GStreamer, FFmpeg, libplist, OpenSSL and other MSYS2 packages | LGPL, GPL-3.0-or-later (FFmpeg), Apache-2.0 and others, see [MSYS2](https://packages.msys2.org) | `build.cmd` installs them with `pacman` |
| Runtime of [MinGW-w64](https://www.mingw-w64.org), standard library of [Rust](https://www.rust-lang.org) | ZPL-2.1 and others; MIT or Apache-2.0 | the compilers put pieces of them into `uxplay.exe` and `MirrorHand.exe` |
| [Python](https://www.python.org) 3.13 | PSF-2.0 and others | from python.org |
| [pywinrt](https://github.com/pywinrt/pywinrt) (`winrt-*` packages) | MIT | `pip install -r requirements.txt` |
| [NumPy](https://numpy.org) with OpenBLAS and the runtime of GCC | BSD-3-Clause and others; GCC GPL-3.0-or-later with its Runtime Library Exception | `pip install -r requirements.txt` |
| `msvcp140.dll` and `vcruntime140.dll` by Microsoft | Distributable Code of Visual Studio, see [below](#files-by-microsoft) | the first comes with NumPy, the second with Python |
| [Pillow](https://python-pillow.org) | MIT-CMU | `pip install -r requirements.txt` |
| [typing_extensions](https://github.com/python/typing_extensions) | PSF-2.0 | comes with pywinrt |
| [windows](https://github.com/microsoft/windows-rs) and `windows-numerics` with their parts | MIT or Apache-2.0 | compiled into `mirrorhand.exe` by `cargo build` |
| [Serde](https://serde.rs) and `serde_json` with `itoa`, `memchr` and `zmij` | MIT or Apache-2.0; memchr MIT or Unlicense; zmij MIT | compiled into `mirrorhand.exe` by `cargo build` |
| `proc-macro2`, `quote`, `syn`, `unicode-ident` | MIT or Apache-2.0; unicode-ident also Unicode-3.0 | only while building the window: they write code for Serde and `windows` and are not in `mirrorhand.exe` |
| [Ruff](https://github.com/astral-sh/ruff) | MIT | only for development: `pip install -r requirements-dev.txt` |
| [Coverage.py](https://github.com/coveragepy/coveragepy) | Apache-2.0 | only for development: `pip install -r requirements-dev.txt` |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | Inno Setup License | only for building the installer |
| Windows.Media.Ocr | part of Windows | built into Windows |

## Code and ideas taken from other projects

- **[IceScreen Touch](https://github.com/shinplaster/IceScreenTouch)**, Copyright (c) 2026 Shin-plaster: the touch screen part of the Bluetooth device description and the request for short connection intervals in `mirrorhand/bluetooth.py`, the idea to use the touch screen with iOS Zoom, and the fast decoder options in `mirrorhand/airplay.py`. Measured there and used in `app/src/touch.rs`: how long iOS wants a touch to last, and that a finger which wiggles before it lifts does not throw the page.
- **[Brevdue](https://github.com/Ruvan72/brevdue)**, Copyright (c) 2026 Ruvan Fernando: that Windows answers a question about a Bluetooth device at once if it is asked again, in `mirrorhand/bluetooth.py`.
- **[Native](https://github.com/lucasjussen/native)**, Copyright (c) 2026 Lucas Jussen: asking the iPhone itself whether a connection is still alive, in `mirrorhand/bluetooth.py`.
- **[ScreenCorners](https://github.com/kylebshr/ScreenCorners)**, Copyright (c) 2020 Kyle Bashour: the corner radii of the displays in `mirrorhand/devices.py`.
- **[Fenpo](https://github.com/Milvasoft/fenpo)**, Copyright (c) 2026 Milvasoft: the recorded Bluetooth packets of an iPhone 13 in `tests/fixtures/map_session.jsonl`, with invented names, numbers and texts. Measured there and used in `mirrorhand/obex.py`, `mirrorhand/rfcomm.py` and `mirrorhand/messages.py`: which requests an iPhone answers, in which order, and how long it takes.
- **[Brevdue](https://github.com/Ruvan72/brevdue)**, Copyright (c) 2026 Ruvan Fernando: how an iPhone gives its contacts away, that Phone Link by Microsoft keeps others from the messages, and what becomes of a message to several people. Used in `mirrorhand/contacts.py`, `mirrorhand/messages.py` and `mirrorhand/doctor.py`.
- **[Fenpo](https://github.com/Milvasoft/fenpo)**, Copyright (c) 2026 Milvasoft, as of commit 85591c8: what an iPhone has sent over the Apple Media Service, in `tests/fixtures/ams.jsonl`, with invented titles. Measured there and used in `mirrorhand/media.py`: which buttons are left when nothing plays, and that the iPhone reports several quick steps of the volume only once.
- **[iphone-companion](https://github.com/312arjun/iphone-companion)**, Copyright (c) 2026 Arjun, as of commit e65bb75: that an iPhone drops commands which come together, hence the lock in `mirrorhand/gatt.py` and the pause between two steps of the volume in `mirrorhand/media.py`. `mirrorhand/codes.py`, which finds one-time codes, is based on its `otp.py`, with more languages. `tests/test_codes.py` has its test cases.

Version 1 had a mouse too. Its parts from these projects are only in the history of this repository:

- **[iphone-use](https://github.com/xhoantran/iphone-use)**, Copyright (c) 2026 NewWave AI: the absolute pointer in the device description.
- **[phoneuse](https://github.com/lxe/phoneuse)**, Copyright (c) 2026 Aleksey Smolenchuk, read in the copy that comes with [phoneuse-windows](https://github.com/Azulitoquintero/phoneuse-windows), Copyright (c) 2026 Azulitoquintero and Copyright (c) 2026 Saqib Shaikh (TypeOver): how iOS reacts to the absolute pointer, the waiting times for a tap, and dragging with both mice.

All of them are licensed as follows:

> MIT License
>
> Copyright (c) 2026 Shin-plaster
>
> Copyright (c) 2026 NewWave AI
>
> Copyright (c) 2026 Azulitoquintero (phoneuse-windows: PhoneHid y la adaptación a Windows)
>
> Copyright (c) 2026 Aleksey Smolenchuk (phoneuse)
>
> Copyright (c) 2026 Saqib Shaikh (TypeOver, base de PhoneHid)
>
> Copyright (c) 2020 Kyle Bashour
>
> Copyright (c) 2026 Milvasoft
>
> Copyright (c) 2026 Ruvan Fernando
>
> Copyright (c) 2026 Arjun
> Copyright (c) 2026 Ruvan Fernando
>
> Copyright (c) 2026 Lucas Jussen
>
> Copyright (c) 2015 - present Microsoft Corporation
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

### Skills

The 27 skills in `mirrorhand/starter` are based on [mirroir-skills](https://github.com/jfarcand/mirroir-skills), Copyright 2026 Jean-Francois Arcand, as of commit 4507120, licensed under the Apache License, Version 2.0. All of them were changed: rewritten in the format and with the steps of MirrorHand, with names in German too. Each file names the one it is based on. These skills stay under the same license, a copy is in [`mirrorhand/starter/LICENSE.txt`](mirrorhand/starter/LICENSE.txt). The original has no NOTICE file.

### Keyboard layouts

The tables in `mirrorhand/keymap.py` and `tests/apple.py` come from the keyboard data of [Unicode CLDR, version 42](https://github.com/unicode-org/cldr/tree/release-42/keyboards/osx), changed into another form. U.S. International comes from [VS Code](https://github.com/microsoft/vscode), Copyright (c) 2015 - present Microsoft Corporation, under the MIT License above. VS Code and [xkeyboard-config](https://gitlab.freedesktop.org/xkeyboard-config/xkeyboard-config) (MIT and similar) were also used to check the tables. [ADR 26](docs/adr/0026-keyboard-layouts.md#sources) says which for which layout.

CLDR is licensed as follows:

> COPYRIGHT AND PERMISSION NOTICE
>
> Copyright © 1991-2022 Unicode, Inc. All rights reserved.
> Distributed under the Terms of Use in https://www.unicode.org/copyright.html.
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of the Unicode data files and any associated documentation (the "Data Files") or Unicode software and any associated documentation (the "Software") to deal in the Data Files or Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, and/or sell copies of the Data Files or Software, and to permit persons to whom the Data Files or Software are furnished to do so, provided that either
> (a) this copyright and permission notice appear with all copies of the Data Files or Software, or
> (b) this copyright and permission notice appear in associated Documentation.
>
> THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF THIRD PARTY RIGHTS. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES, OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA FILES OR SOFTWARE.
>
> Except as contained in this notice, the name of a copyright holder shall not be used in advertising or otherwise to promote the sale, use or other dealings in these Data Files or Software without prior written authorization of the copyright holder.

## Files by Microsoft

NumPy comes with a copy of `msvcp140.dll` (14.40.33810) and Python with `vcruntime140.dll`. NumPy has given its copy a longer name; the content still carries a valid signature of Microsoft. NumPy's own license file does not mention it.

[Microsoft lets](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution) people with a licensed Visual Studio pass these files on, unmodified and together with their own program. The license of Python, `licenses\Python.txt` in the installed folder, names what everybody who passes them on must observe:

- The notices of Microsoft in the files stay as they are.
- Nothing suggests that Microsoft has made or recommended the program.
- The files run only on systems by Microsoft.
- They are not part of a harmful program.

MirrorHand observes these four. Two things are open, read on 2026-12-23: we have not read the full terms of Visual Studio, and the pages of Microsoft do not say whether they also cover a file that somebody else has packed first, here NumPy.

## Name and logo

The name MirrorHand and the logo are not covered by the license of the code. [brand/README.md](brand/README.md) says what you may do with them.

## Separate programs

UxPlay runs as a separate program. This project starts it and reads its pictures from a pipe of Windows; it does not link to UxPlay's code.

`mirrorhand.exe` contains the crates named above under the MIT License. Their notices: Copyright (c) Microsoft Corporation (windows), Copyright (c) 2015 Andrew Gallant (memchr); Serde, itoa and zmij by David Tolnay and Erick Tryzelaar carry no copyright line. Whoever passes the exe on passes this file on with it.

Whoever passes on the installer, or another bundle with `uxplay.exe` or the MSYS2 libraries, must include their license texts and offer their source code (GPL-3.0 section 6, LGPL-2.1 sections 4 and 6). [RELEASE.md](docs/RELEASE.md#sources) says how the project will do that. In the installed folder, `uxplay\source\LIBRARIES.md` will name version, license and source of each library.

What such a bundle contains, beyond the licenses of the code:

- UxPlay has code for FairPlay, a technique of Apple. Its makers write that the legal status of that part is unclear.
- FFmpeg decodes the sound (AAC-ELD) and, on PCs whose graphics card cannot do it, the picture (H.264). Patents can apply to both formats. The licenses of UxPlay, GStreamer and FFmpeg do not cover the patents of others.

The scripts `uxplay/build.sh` and `uxplay/bundle.py` and the patches belong to the source of UxPlay in the sense of the GPL. The scripts are therefore available under both licenses, as their first line says, and the patches under GPL-3.0-or-later.
