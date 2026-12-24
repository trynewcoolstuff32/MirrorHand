# Making a release

For the owner of MirrorHand, and for agents that help. Why it works this way: [ADR 21](adr/0021-installer.md).

## Updates are signed

The button «Look for Updates» will only accept a file that was signed with the key of this project. Its public part is `KEY` in `mirrorhand/update.py`. The key itself is not in the repository.

### The key

It lies in `update.key`, in the folder that `MIRRORHAND_RELEASE` names. Windows encrypts it for your account on this PC, so a copy of this file is of no use on another one.

- **Backup.** Do this once, before the first release. The file that it writes is not encrypted: put it onto a USB stick that lies in a safe place, and nowhere else, above all not into a cloud. `restore` takes it back on a new PC.

  ```powershell
  powershell -ExecutionPolicy Bypass -File installer\sign.ps1 backup E:\mirrorhand-key.xml
  ```

- **Loss.** Without the key and without a backup, nobody gets updates through the button any more. Make a new key with `new`, put its public part into `mirrorhand/update.py`, and publish a version that everybody has to download by hand.
- **Theft.** Whoever has the key and can also publish in this GitHub project can start any program on the PCs of all who press the button. Change the password of GitHub first and look through the releases. Then publish a version with a new key, signed with the old one: only this way does the button still find it. Tell people what has happened.

### The PC you build on

The installer contains what lies in `C:\msys64`. Windows lets every signed-in user of the PC change a new folder on `C:`, so another account could put something into MirrorHand. Look at who may do that:

```powershell
icacls C:\msys64
```

Only you, Administrators and SYSTEM should have an `(M)` or `(F)`. If «Authenticated Users» or «Users» have one too, take it away: right-click the folder, Properties > Security > Advanced. Before a release, `pacman -Qkk` compares each file with what MSYS2 has delivered. It names files that were changed; for the 7,812 files of OpenSSL alone it took 45 s.

## Each time

1. Raise the version: three numbers, higher than before, in `mirrorhand/__init__.py`, `vscode/package.json` and `app/Cargo.toml`. Then `cargo check` in `app/` puts it into `Cargo.lock`.
2. Bring the libraries up to date, because some of the fixes in them close security holes:
   - For the receiver: `C:\msys64\usr\bin\bash.exe -lc "pacman -Syu"`, check the files as [above](#the-pc-you-build-on), then `.\build.cmd`.
   - For Python: `requirements.lock` has the exact versions and hashes of the packages that go into the installer. The first command installs newer ones. The second one writes them into the lock file, with the hashes that PyPI publishes. On another PC, `pip install --require-hashes -r requirements.lock` gets the same files.

     ```powershell
     .venv\Scripts\python.exe -m pip install --upgrade -r requirements.txt
     .venv\Scripts\python.exe installer\build.py --lock
     ```

3. Run `.\check.cmd`.
4. Build the installer. It takes 3 to 8 minutes and needs [Inno Setup 7](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup.7`):

   ```powershell
   .venv\Scripts\python.exe installer\build.py
   ```

   A window that is built already can go behind it: `build.py <mirrorhand.exe>`. It must come from the same `app/`. For a try, `--try` packs in a fraction of the time and makes a larger file with another name, which `sign.ps1` refuses.

   It prints the size of each part. If it ends with «Not packed», there is no installer: the lines below say which file contains your user name or needs a library that a new PC does not have.
5. Try `installer\out\MirrorHand-Setup-<version>.exe`, see [Trying it](#trying-it).
6. Sign it. `MIRRORHAND_RELEASE` has to name the folder with the key. This writes `MirrorHand-Setup.sig` next to the installer:

   ```powershell
   powershell -ExecutionPolicy Bypass -File installer\sign.ps1 sign installer\out\MirrorHand-Setup-<version>.exe
   ```

7. Collect the source of the libraries, see [Sources](#sources).
8. The first time: the parts about the installer in `README.md` and `docs/SETUP.md` are comments, from `<!-- release:start` to `release:end -->`. Remove these marks, the `<a name="from-source">` in `docs/SETUP.md`, and the sentences that say an installer will follow. The website has a switch of its own, the first rule in `website/style.css`.
9. On GitHub, make a release with the tag `v<version>` and add four files: the installer, a copy of it named `MirrorHand-Setup.exe`, `MirrorHand-Setup.sig` and the archive with the sources. The copy has the same address in every release, `releases/latest/download/MirrorHand-Setup.exe`. So a button can load it directly, and nobody has to choose between the files of a release. Do not tick «pre-release»: the button only finds full releases.
10. Press «Look for Updates» in an older MirrorHand. It must find, fetch and install the new version.

A wrong release cannot be taken back from those who have it, because MirrorHand refuses older versions. Publish a corrected one with a higher number.

## Trying it

Best on a PC that has never seen MirrorHand, Python or MSYS2. On Windows Pro, the Windows Sandbox is such a PC. It has no Bluetooth, so the keyboard cannot be tried there.

- Download the file with a browser, not from a USB stick. Only then does Windows show its warning, as it will for everybody.
- Install, press «Yes» when Windows asks about the firewall, and mirror the iPhone.
- Install the same file again while MirrorHand runs. Settings and pairing must still be there.
- Remove MirrorHand in the Windows settings. Look for what is left: the folder `%LOCALAPPDATA%\Programs\MirrorHand`, the start menu, the start with Windows, the firewall rules named «MirrorHand».

## What Windows shows

The installer has no code signing certificate. So Windows does not know who made it:

- **Edge and Chrome** may say that the file is not commonly downloaded. The person has to choose «Keep».
- **SmartScreen** shows «Windows protected your PC». The person has to click «More info», then «Run anyway».
- **Smart App Control**, which is on by default on some new PCs with Windows 11, blocks the file without a way around it. The person would have to switch it off, and should not do that for one program.

The warnings end only for a version that many people have installed, and the next version starts again from zero. A certificate helps, because then the good name belongs to the publisher and not to one file. Ways to get one: Microsoft's own signing service (a monthly fee, not open to people in every country), a certificate from a certification authority (a yearly fee, with proof of identity), or the Microsoft Store. Prices and conditions change, so look them up. Nothing of this is set up.

This signature and the one for updates are two things. The one for updates protects those who already have MirrorHand. The certificate would convince Windows on a new PC.

## Sources

The installer contains programs under the GPL and LGPL, above all UxPlay, GStreamer and FFmpeg. Whoever gets the installer has a right to their source code, from the same place and for as long as you offer the installer.

- The source of UxPlay, our patches and the build scripts are inside the installer, in `uxplay\source`.
- For the libraries, `uxplay\source\LIBRARIES.md` names the place of each source archive at MSYS2. Those links are enough only as long as MSYS2 keeps the files. So put the archives next to the installer:

  ```powershell
  mkdir installer\out\sources; cd installer\out\sources
  Select-String '\| (https://repo\S+) \|' ..\MirrorHand\uxplay\source\LIBRARIES.md | ForEach-Object { $_.Matches[0].Groups[1].Value } |
    Sort-Object -Unique | ForEach-Object { curl.exe --fail --location --remote-name $_; if ($LASTEXITCODE) { throw $_ } }
  tar -cf ..\MirrorHand-Sources-<version>.tar *
  ```

  On 2026-12-23 these were 17 archives with 287 MB together, and each address answered. The command itself has only been tried with small files from a web server on the same PC.

Inno Setup is free for every use, also for programs that are sold. Its makers ask companies that earn more than USD 5,000 a year with their program to buy a license, but do not require it (read on 2026-12-22).
