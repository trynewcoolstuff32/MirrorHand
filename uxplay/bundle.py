# SPDX-License-Identifier: FSL-1.1-MIT OR GPL-3.0-or-later
"""Puts uxplay.exe together with everything it needs, so that it runs on a PC without MSYS2.

    bundle.py [folder]      default: the folder of this file. Needs MSYS2 and the result of build.sh in out/.

    bin/                    uxplay.exe, two tools of GStreamer for checks, the libraries
    lib/gstreamer-1.0/      the plugins; GStreamer looks for them there, starting from its own library in bin/
    source/                 the source of UxPlay, our patches and scripts, and where the source of each library is
    licenses/

FFmpeg decodes the sound of the iPhone (AAC-ELD). The one of MSYS2 also contains encoders for dozens of formats, and Windows does not load it
without their libraries: 101 files with 137 MB. They get stand-ins with the same function names, each of which only returns 0. FFmpeg
calls them when somebody encodes with x264 and the like, and nobody does that here.
"""

import re
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
MSYS = Path("C:/msys64")
UCRT = MSYS / "ucrt64"
TOOLS = "gst-inspect-1.0.exe", "gst-launch-1.0.exe"  # the first one tells whether there is a fast decoder, the second one is for tests
PLUGINS = ("app", "audioconvert", "audioparsers", "audioresample", "autodetect", "coreelements", "d3d11", "gdp", "level", "playback",
           "typefindfunctions", "videoconvertscale", "videoparsersbad", "volume", "wasapi2")
DECODERS = "avcodec-", "avutil-", "swresample-"  # the parts of FFmpeg that do work here
# MSYS2 leaves out the license text of some packages. These carry the same one.
SAME_TEXT = {"GPL-3.0-or-later": "libgcc/COPYING3", "GPL-2.0-or-later": "libdvdcss/COPYING", "LGPL-2.1-or-later": "glib2/COPYING"}


def run(tool, *args, cwd=None):
    env = {"PATH": str(UCRT / "bin"), "SystemRoot": "C:/Windows", "TEMP": str(cwd or HERE)}
    return subprocess.run([str(UCRT / "bin" / tool), *map(str, args)], cwd=cwd, env=env, check=True, capture_output=True, text=True,
                          encoding="mbcs").stdout  # these tools repeat the names of files in the old character set of Windows


def imports(files):
    """{file: {library: names of the functions it wants from there}}"""
    found, names = {}, set()
    for line in run("objdump.exe", "-p", *files).splitlines():
        if m := re.match(r"(.+):\s+file format", line):
            libraries = found.setdefault(Path(m[1]), {})
        elif m := re.match(r"\s+DLL Name: (\S+)", line):
            names = libraries.setdefault(m[1], set())
        elif m := re.match(r"\s+[0-9a-f]+\s+(?:<none>|[0-9a-f]+)\s+[0-9a-f]+\s+([A-Za-z_]\w*)$", line):
            names.add(m[1])
    return found


def closure(files, only=""):
    """These files and every library of MSYS2 they need, or those whose names start like this. What is not there comes from Windows."""
    done, todo = set(), set(files)
    while todo:
        done |= todo
        todo = {UCRT / "bin" / name for libraries in imports(todo).values() for name in libraries if name.startswith(only)}
        todo = {p for p in todo if p.exists()} - done
    return done


def stand_ins(wanted, folder, work):
    """A library for each entry of wanted {name: names of its functions}."""
    (work / "none.c").write_text("long long none(void) { return 0; }\n", encoding="ascii")
    run("gcc.exe", "-O2", "-c", "none.c", cwd=work)

    def make(name):
        functions = "".join(f"  {n}=none\n" for n in sorted(wanted[name]))
        (work / f"{name}.def").write_text(f'LIBRARY "{name}"\nEXPORTS\n{functions}', encoding="ascii")
        run("gcc.exe", "-shared", "-nostdlib", "-s", "-Wl,-e,0,--no-insert-timestamp", "-o", name, "none.o", f"{name}.def", cwd=work)
        (work / name).rename(folder / name)  # the linker derives an address from the path after -o: this way, every build gives the same file

    with ThreadPoolExecutor() as pool:
        list(pool.map(make, wanted))


def packages(files):
    """The MSYS2 package of each file: {package: {VERSION, BASE, LICENSE, URL}}"""
    names, found = {p.relative_to(UCRT).as_posix() for p in files}, {}
    for entry in (MSYS / "var/lib/pacman/local").glob("mingw-w64-ucrt-x86_64-*/files"):
        owned = {line.removeprefix("ucrt64/") for line in entry.read_text(encoding="utf-8").splitlines()}
        if owned & names:
            names -= owned
            about = dict(re.findall(r"%(\w+)%\n(.*?)\n\n", entry.with_name("desc").read_text(encoding="utf-8") + "\n\n", re.S))
            found[about["NAME"].removeprefix("mingw-w64-ucrt-x86_64-")] = about
    if names:
        raise SystemExit(f"No package of MSYS2 contains {', '.join(sorted(names))}.")
    return found


def papers(parts, target):
    """License texts, and for every library the place of its source."""
    texts, rows = UCRT / "share/licenses", []
    for name, about in sorted(parts.items()):
        terms = about["LICENSE"].replace("spdx:", "").replace("\n", " AND ")
        shutil.copytree(texts / name, target / "licenses" / name) if (texts / name).is_dir() else [
            (target / "licenses" / f"{name}-{term}.txt").write_bytes((texts / SAME_TEXT[term]).read_bytes()) for term in terms.split(" AND ")]
        rows.append(f"| [{name}]({about['URL']}) | {about['VERSION']} | {terms} | "
                    f"https://repo.msys2.org/mingw/sources/{about['BASE']}-{about['VERSION']}.src.tar.zst |\n")
    (target / "source/LIBRARIES.md").write_text(
        "# Libraries next to uxplay.exe\n\nThey come unchanged from [MSYS2](https://www.msys2.org), except for the stand-ins explained in bundle.py. "
        "Each source archive holds the original source, the patches of MSYS2 and the build script.\n\n"
        "| Library | Version | License | Source |\n| --- | --- | --- | --- |\n" + "".join(rows), encoding="utf-8")


def collect(target):
    """Fills the folder target, which must be empty or missing."""
    exe, folder = HERE / "out/uxplay.exe", UCRT / "lib/gstreamer-1.0"
    if not exe.exists():
        raise SystemExit(f"{exe} is missing. Run build.cmd first.")
    plugins, libav = {folder / f"libgst{name}.dll" for name in PLUGINS}, folder / "libgstlibav.dll"
    files = closure({exe, *plugins, *(UCRT / "bin" / tool for tool in TOOLS)})
    ffmpeg = closure({libav}, DECODERS)
    files, wanted = files | ffmpeg, {}
    for libraries in imports(ffmpeg).values():
        for name, functions in libraries.items():
            if (UCRT / "bin" / name).exists() and UCRT / "bin" / name not in files:
                wanted.setdefault(name, set()).update(functions)
    for name in ("bin", "lib/gstreamer-1.0", "source", "licenses", "work"):
        (target / name).mkdir(parents=True)
    for p in files:
        shutil.copy2(p, target / ("lib/gstreamer-1.0" if p.parent == folder else "bin"))
    stand_ins(wanted, target / "bin", target / "work")
    shutil.rmtree(target / "work")
    papers(packages(files - {exe} | {UCRT / "lib/crt2.o"}), target)  # every program contains this piece of MinGW-w64
    for p in (HERE / "build.sh", HERE / "bundle.py", *HERE.glob("*.patch"), HERE / "out/uxplay.tar.gz"):
        shutil.copy2(p, target / "source")
    with tarfile.open(HERE / "out/uxplay.tar.gz") as source:
        (target / "licenses/uxplay.txt").write_bytes(source.extractfile("uxplay/LICENSE").read())


def main(target=HERE):
    """Replaces an older bundle. While it runs, Windows does not let go of its files, and it stays as it is."""
    new, parts = target / "new", ("bin", "lib", "source", "licenses")
    shutil.rmtree(new, ignore_errors=True)
    collect(new)
    try:
        if (target / "bin").exists():
            (target / "bin").rename(new / "old")
    except PermissionError:
        raise SystemExit("uxplay.exe is running. Quit MirrorHand and try again.") from None
    for name in parts:
        shutil.rmtree(target / name, ignore_errors=True)
        (new / name).rename(target / name)
    shutil.rmtree(new)


if __name__ == "__main__":
    main(*(Path(a).resolve() for a in sys.argv[1:2]))
