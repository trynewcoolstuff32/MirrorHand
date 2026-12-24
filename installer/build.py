# SPDX-License-Identifier: FSL-1.1-MIT
"""Builds the installer from this repository, one file with everything in it:

    python installer/build.py                       builds the window from app/ and packs everything as small as possible
    python installer/build.py <mirrorhand.exe>      with this window, which was built from the same app/
    python installer/build.py --try ...             packed quickly, only for a try: MirrorHand-Try-<version>.exe
    python installer/build.py --lock                writes the installed versions into requirements.lock, with the hashes from PyPI

    installer/out/MirrorHand/                       the folder as it will lie on the PC of the person
    installer/out/MirrorHand-Setup-<version>.exe

Needs this Python (3.13, 64 bit) with requirements.lock installed, MSYS2, Rust and Inno Setup 7. The packages
come from this Python as they are, so the installer contains what was tested here. How to make a release: docs/RELEASE.md
"""

import fnmatch
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installer"), str(ROOT / "uxplay")]

import bundle  # noqa: E402
import picture  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

import mirrorhand  # noqa: E402

OUT = ROOT / "installer" / "out"
QUICK = {"Packing": "lzma2/fast", "Dictionary": 1024}
# The last version of 3.13 that python.org offers for Windows. The hash is from its download page.
PYTHON = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
PYTHON_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
# Parts of the packages that nobody uses here: tests, headers, Fortran, AVIF pictures, Tk.
UNUSED = ("*/tests/*", "*.pyi", "*.lib", "*.h", "*__pycache__*", "numpy/f2py/*", "numpy/_core/_*_tests.*", "numpy/_core/_simd.*",
          "numpy/_core/include/*", "PIL/_avif.*", "PIL/_imagingtk.*", "../*")
# Windows does not bring these along. This PC may have them from another program, a new one has not.
NOT_WINDOWS = re.compile(r"(msvcp|vcruntime|concrt|vcomp|mfc|atl)\d+", re.I)


def run(*args, **options):
    return subprocess.run([str(a) for a in args], check=True, **options)


def download(url, sha256, folder):
    file = folder / url.rsplit("/", 1)[1]
    if not file.exists():
        folder.mkdir(parents=True, exist_ok=True)
        run("curl.exe", "--fail", "--location", "--proto", "=https", "--output", file, url)
    if hashlib.sha256(file.read_bytes()).hexdigest() != sha256:
        file.unlink()
        raise SystemExit(f"{file.name} is not the file with the known hash.")
    return file


def requirements():
    """The packages from the list of this repository, and those that they need."""
    found, todo = {}, [line for line in (ROOT / "requirements.txt").read_text().splitlines() if line.strip()]
    while todo:
        package = importlib.metadata.distribution(re.match(r"[\w.-]+", todo.pop())[0])
        if package.name not in found:
            found[package.name] = package
            todo += [r for r in package.requires or () if "extra ==" not in r]
    return found


def lock():
    lines = ["# What the installer contains: exact versions, and the hashes that PyPI publishes. Written by installer/build.py --lock"]
    for name, package in sorted(requirements().items()):
        page = run("curl.exe", "--fail", "--silent", "--show-error", "--proto", "=https", f"https://pypi.org/pypi/{name}/{package.version}/json",
                   stdout=subprocess.PIPE)
        kind = re.search(r"^Tag: (\S+)", package.read_text("WHEEL"), re.M)[1]
        sha256 = next(file["digests"]["sha256"] for file in json.loads(page.stdout)["urls"] if file["filename"].endswith(f"-{kind}.whl"))
        lines.append(f"{name}=={package.version} --hash=sha256:{sha256}")
    (ROOT / "requirements.lock").write_text("\n".join(lines) + "\n", encoding="utf-8")


def check_packages():
    locked = dict(re.findall(r"^(\S+)==(\S+) ", (ROOT / "requirements.lock").read_text(encoding="utf-8"), re.M))
    if other := sorted({name for name, _ in locked.items() ^ {name: package.version for name, package in requirements().items()}.items()}):
        raise SystemExit(f"Not as in requirements.lock: {', '.join(other)}. To get those versions: pip install --require-hashes -r requirements.lock. "
                         "If the installed ones are meant and tested: python installer/build.py --lock")


def copy_python(tree):
    folder, licenses = tree / "python", tree / "licenses"
    with zipfile.ZipFile(download(PYTHON, PYTHON_SHA256, OUT / "downloads")) as archive:
        archive.extractall(folder)
    (folder / "pythonw.exe").unlink()  # the rule of the firewall names python.exe
    licenses.mkdir()
    (folder / "LICENSE.txt").rename(licenses / "Python.txt")
    # With this file, Python looks for modules only here: neither the environment nor the working folder can put others in their place.
    next(folder.glob("python*._pth")).write_text("python313.zip\n.\npackages\n..\n", encoding="ascii")
    for name, package in requirements().items():
        for file in package.files:
            path = file.as_posix()
            if ".dist-info/licenses/" in path:
                target = licenses / name / path.split(".dist-info/licenses/")[1]
            elif ".dist-info/" in path or any(fnmatch.fnmatch(path, pattern) for pattern in UNUSED):
                continue
            else:
                target = folder / "packages" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file.locate(), target)


def copy_repository(tree):
    listed = run("git", "-C", ROOT, "ls-files", "-z", "mirrorhand", "vscode", "LICENSE", "THIRD_PARTY.md", stdout=subprocess.PIPE).stdout
    for name in filter(None, listed.decode("utf-8").split("\0")):
        if not name.startswith("vscode/test/"):
            target = tree / (name if "/" in name else f"licenses/{name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)


def compile_python(tree):
    """Makes the first start faster and keeps Python from writing into the installed folder. The names in there start at that folder."""
    for folder in "mirrorhand", "python/packages":
        run(tree / "python/python.exe", "-m", "compileall", "-q", "-j0", "--invalidation-mode", "unchecked-hash", "-s", tree, tree / folder)


def cargo(app, *args, **options):
    """The program names its source files in error messages, with the home folder of whoever builds it. That part becomes a ~."""
    path = f"{bundle.UCRT / 'bin'};{os.environ['PATH']}"
    env = os.environ | {"PATH": path, "CARGO_ENCODED_RUSTFLAGS": f"--remap-path-prefix={Path.home()}=~"}
    return run(shutil.which("cargo", path=path), *args, "--locked", "--manifest-path", app / "Cargo.toml", env=env, **options)


def compiled_in(parts):
    """The license texts of what the window contains: {name: files}. Rust's own library, the start code of MinGW-w64, and these parts."""
    rust = bundle.UCRT / "share/doc/rustc"
    terms = (rust / "COPYRIGHT-library.html").read_text(encoding="utf-8")
    texts = {"rust": [rust / "COPYRIGHT-library.html", *(p for p in (rust / "licenses").iterdir() if p.stem in terms)],
             "mingw-w64": list((bundle.UCRT / "share/licenses/crt").glob("COPYING.MinGW-w64-runtime.txt"))}
    for part in parts:
        folder = Path(part["manifest_path"]).parent
        texts[folder.name] = [p for p in folder.iterdir() if re.match(r"licen[sc]e|copy|unlicense", p.name, re.I)]
    if without := [name for name, files in texts.items() if not files]:
        raise SystemExit(f"No license text for {', '.join(without)}.")
    return texts


def build_window(app):
    cargo(app, "build", "--release", "--target-dir", OUT / "app")
    return OUT / "app/release/mirrorhand.exe"


def copy_licenses(app, tree):
    parts = json.loads(cargo(app, "metadata", "--format-version", "1", stdout=subprocess.PIPE).stdout)["packages"]
    for name, files in compiled_in(part for part in parts if part["source"]).items():  # the window itself comes from nowhere
        (tree / "licenses/MirrorHand" / name).mkdir(parents=True)
        for file in files:
            shutil.copy2(file, tree / "licenses/MirrorHand" / name)


def copy_window(tree, exe):
    shutil.copy2(exe or build_window(ROOT / "app"), tree / "MirrorHand.exe")
    copy_licenses(ROOT / "app", tree)
    shutil.copy2(ROOT / "brand/mirrorhand.ico", tree / "MirrorHand.ico")


def copy_receiver(tree):
    done, made_from = ROOT / "uxplay/out/uxplay.exe", (ROOT / "uxplay/build.sh", *(ROOT / "uxplay").glob("*.patch"))
    if not done.exists() or done.stat().st_mtime < max(p.stat().st_mtime for p in made_from):
        run(bundle.UCRT.parent / "usr/bin/bash.exe", "-l", ROOT / "uxplay/build.sh", env=os.environ | {"MSYSTEM": "UCRT64", "CHERE_INVOKING": "1"})
    bundle.collect(tree / "uxplay")


def missing_libraries(tree):
    """Libraries that a new Windows would not find."""
    programs = [p for p in tree.rglob("*") if p.suffix.lower() in (".exe", ".dll", ".pyd")]
    there, system = {p.name.lower() for p in programs}, Path(os.environ["SYSTEMROOT"]) / "System32"
    wanted = {(name.lower(), file.name) for file, libraries in bundle.imports(programs).items() for name in libraries}
    return sorted(f"{file} needs {name}" for name, file in wanted if name not in there and not name.startswith(("api-ms-win-", "ext-ms-"))
                  and (NOT_WINDOWS.match(name) or not (system / name).exists()))


def private_paths(tree):
    """Files with the home folder of whoever builds this, in Windows or in MSYS2. It contains a name."""
    marks = [form.encode(code) for home in (str(Path.home()), str(bundle.UCRT.parent / "home") + "\\")
             for form in (home, home.replace("\\", "/"), home.replace("\\", "\\\\")) for code in ("utf-8", "utf-16-le")]
    return sorted(str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file() and any(mark in p.read_bytes() for mark in marks))


def compiler():
    """Where Inno Setup lies, for one user or for all of them."""
    places = [Path(os.environ[name]) / folder for name, folder in (("LOCALAPPDATA", "Programs"), ("ProgramFiles", ""), ("ProgramFiles(x86)", ""))]
    return next((p for p in (place / "Inno Setup 7/ISCC.exe" for place in places) if p.exists()), None)


def compile_setup(tree, out, version, **values):
    if not compiler():
        raise SystemExit("Inno Setup 7 is missing: winget install JRSoftware.InnoSetup.7")
    with Image.open(tree / "MirrorHand.ico") as icon:
        ImageOps.expand(icon.convert("RGBA"), icon.width // 6).save(out / "icon.png")  # Inno Setup puts it into the corner without a margin
    for language in picture.QUESTIONS:
        picture.draw(language).save(out / f"questions-{language}.png")
    values |= {"Tree": tree, "Out": out, "Version": version}
    run(compiler(), "/Q", *(f"/D{name}={value}" for name, value in values.items()), ROOT / "installer/MirrorHand.iss")
    return out / f"{values.get('SetupName', f'MirrorHand-Setup-{version}')}.exe"


def sizes(tree):
    for part in sorted(tree.iterdir()):
        files = [p for p in part.rglob("*") if p.is_file()] if part.is_dir() else [part]
        print(f"{sum(p.stat().st_size for p in files) / 1e6:8.1f} MB  {len(files):5} files  {part.name}")


def main(*args):
    if "--lock" in args:
        return lock()
    quick, exe = "--try" in args, next((a for a in args if a != "--try"), None)
    tree, version = OUT / "MirrorHand", mirrorhand.__version__
    (OUT / f"MirrorHand-Setup-{version}.exe").unlink(missing_ok=True)  # if this build is refused, nobody shall sign the one before instead
    check_packages()
    shutil.rmtree(tree, ignore_errors=True)
    tree.mkdir(parents=True)
    copy_python(tree)
    copy_repository(tree)
    compile_python(tree)
    copy_window(tree, exe)
    copy_receiver(tree)
    sizes(tree)
    wrong = "\n".join(missing_libraries(tree) + [f"{name} contains the home folder of this PC" for name in private_paths(tree)])
    if wrong and not quick:
        raise SystemExit(f"Not packed:\n{wrong}")
    setup = compile_setup(tree, OUT, version, **(QUICK | {"SetupName": f"MirrorHand-Try-{version}"} if quick else {}))  # sign.ps1 refuses this name
    print(f"{setup.stat().st_size / 1e6:8.1f} MB  {setup}")
    if wrong:
        print(f"Only for this PC:\n{wrong}")


if __name__ == "__main__":
    main(*sys.argv[1:])
