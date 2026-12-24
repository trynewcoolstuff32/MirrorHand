# Security

## Report a hole

Please do not describe it in an issue, because everybody can read those. Use the private form of GitHub instead:

1. Open [Report a vulnerability](https://github.com/trynewcoolstuff32/MirrorHand/security/advisories/new). You need a GitHub account.
2. Say what somebody could do with the hole, what they need for it (the same Wi-Fi, a program on the PC, a web page), and how to repeat it.
3. Name the version, or the commit if you run MirrorHand from source.

Only you and the maintainer can read the report. Leave out private things all the same: keys from `.mirrorhand`, names, numbers and pictures of your screen.

If the form is not there, open an issue that says only that you want to report a hole.

One person maintains MirrorHand, so there is no promised time for an answer. Fixes go into the newest version only.

## What counts

- A device in the Wi-Fi, or a web page, gets the picture, a file or the clipboard, or can touch the iPhone.
- An AI gets around a question or your Pause, in another way than the known ones.
- An update that is not signed by this project is installed.

## What we know already

- A program that runs under your Windows account can read the key in `api.json` and use the iPhone.
- Files, the clipboard and website tests cross the Wi-Fi without encryption.
- The questions and the masking overlook things. [docs/PRIVACY.md](docs/PRIVACY.md) says how often and which ones. A new example is welcome as a normal issue, without private content.
