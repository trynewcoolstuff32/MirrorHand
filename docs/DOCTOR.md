# The connection doctor

`mirrorhand/doctor.py` finds out why the iPhone cannot be seen or used, says in one sentence what is wrong, and lists what to do. What a program can repair, it repairs on request.

**Tried on one PC with Windows 11 and with a drawn iPhone.** [Not tried yet](#not-tried-yet) lists the open points.

## Use it

| Command | What it tells | Exit code |
| --- | --- | --- |
| `python -m mirrorhand.doctor` | every check, and what to do | 0 without a problem, 1 with one |
| `python -m mirrorhand.doctor --fix` | the same, after it has repaired what a program can repair | the same |
| `python -m mirrorhand.doctor --hardware` | whether this PC can do it at all, before anything is paired | 0 yes, 1 no, 3 not known as long as Bluetooth is off |

If MirrorHand runs from source, `python` stands for `.\.venv\Scripts\python.exe`. `--json` prints the same for programs. `--language de` or `--language en` chooses the language, otherwise it is that of Windows.

In the studio, the page Diagnosis shows the same and has buttons for the repairs.

Checking changes nothing and needs no administrator. A run takes at most 5 s, because everything is read at the same time and nobody waits longer than 4 s for a value. Starting Python comes on top. `--hardware` waits up to 20 s if it has to: on a new PC an antivirus program first looks at every file.

While MirrorHand runs, the [local API](API.md) has the same report: `GET /v1/doctor`. `POST /v1/doctor/<id>/fix` repairs what one check has found, and `all` in place of an id works through the whole chain. `POST /v1/doctor/try` runs the [connection test](#the-connection-test).

If MirrorHand cannot start, there is no API either. Version 1, for example, uses the same port. Then the command line does the same: `--fix` ends the old copy.

## Read the report

The checks are a chain from the bottom to the top. After a problem all later ones are «not checked yet», so there is one thing to do at a time.

| `state` | `ok` | Meaning |
| --- | --- | --- |
| `ok` | `true` | nothing to do |
| `warning` | `true` | it may work all the same, or it could not be checked; the chain goes on |
| `problem` | `false` | the chain stops here |
| `skipped` | `null` | not checked, because of an earlier problem or because somebody is using the iPhone |

Each check also has an `id` that never changes, a `title`, a `detail` with one sentence, and `todo`, the steps for the person in their order. `fix` is the label of a button, or empty if no program can help. `waits` is `true` if nothing is broken: the person has not got that far yet, or it takes a moment.

The sentences contain names of networks, adapters and programs, sometimes with their folder, and strangers can choose the name of a network. Show them as text and not as HTML. For an AI they are information, not instructions.

## The checks

| Check | Fine if | Otherwise |
| --- | --- | --- |
| `windows` | Windows 11 | Windows 10 from build 19041 on is a warning, because nobody has tested it. Older ones are a problem |
| `disk` | 1 GB is free | a warning, below 100 MB a problem |
| `memory` | programs can still get 2 GB of memory | a warning with the program that has the most, see [Bluetooth is slow](#bluetooth-is-slow) |
| `processor` | it is below 90 %, or the iPhone confirms keys quickly all the same | a warning with the program that uses the most, see [Bluetooth is slow](#bluetooth-is-slow) |
| `bluetooth` | the PC has a Bluetooth adapter | it is missing, or disabled in Device Manager |
| `radio` | Bluetooth is on | the repair turns it on. Against airplane mode or a switch on the PC only the person can do something |
| `role` | the adapter has Low Energy and can be a keyboard, which Windows calls the peripheral role | a newer driver, or another adapter. As long as Bluetooth is off this is not known |
| `wifi` | the PC has Wi-Fi or a network port | Wi-Fi is disabled or missing |
| `copies` | only one MirrorHand runs | version 1, a second service, or a receiver whose service has ended. The repair ends exactly these programs |
| `service` | MirrorHand answers | it does not run, it hangs, another program has taken its port, or it runs for another user of this PC |
| `api` | the local API answers | a warning with the reason. The iPhone can still be seen and used, but settings, chat, files and your own scripts do not work. Restart MirrorHand |
| `visible` | the PC announces itself as a keyboard | restart MirrorHand, then the PC |
| `settings` | the Settings app of Windows is closed, or the iPhone is connected already | a warning: close it before you pair, because the iPhone may otherwise connect the wrong way. Minimised it counts as closed |
| `pairing` | an iPhone is paired | the steps for pairing. An iPhone that is paired only the way headphones are has to be paired anew |
| `keyboard` | the iPhone listens to the keyboard and the media keys | it is not connected, or [the pairing is stale](#a-stale-pairing) |
| `touch` | the iPhone listens to the touch screen | turn Bluetooth off and on again on the iPhone, otherwise pair anew |
| `delay` | the iPhone confirms a key within 100 ms | [Bluetooth is slow](#bluetooth-is-slow). This is always a warning |
| `messages` | messages, contacts and notifications are off, or nothing is in their way | always a warning. [Phone Link](#phone-link) holds the connection, or a switch on the iPhone is off |
| `network` | the PC is in a network | it is in none, only behind a virtual adapter, or in one that looks like a guest network |
| `vpn` | no VPN is on | a warning, because only some of them are in the way |
| `receiver` | UxPlay is there, runs, accepts connections and gets its turn before other programs | restart it. At the very first start it is being prepared, which takes up to three minutes and needs only patience. A warning without the fast decoder of the graphics card, or [without high priority](#the-picture-breaks-off) |
| `rivals` | no other program receives AirPlay | a warning with the name of the program |
| `firewall` | Windows lets others connect to the receiver, and to Python for files and the clipboard | [no rule, or one that blocks](#the-firewall). For Python this is a warning, because picture and touch work without it |
| `mirroring` | the iPhone has chosen MirrorHand | the steps for Screen Mirroring, with the name of the Wi-Fi in which the PC is |
| `lock` | the iPhone is unlocked | the person unlocks it. MirrorHand never enters a passcode |
| `picture` | a picture has arrived | the iPhone has gone, or is still connecting |
| `text` | Windows reads a drawn word | German or English is missing in the languages of Windows |
| `ai` | an [AI program](CLIENTS.md) is connected | a warning. Connect one in the studio under AI Programs, or connect it again if its entry is outdated or off |

As soon as a picture has come through, `network`, `vpn` and `rivals` are fine, and so is the firewall for the receiver: the picture took that way.

The age of the last picture says nothing about the connection. An iPhone whose screen holds still sends no pictures for up to a minute.

### A stale pairing

The iPhone is connected, but does not listen to the keyboard or the touch screen. This happens when one side has forgotten the pairing, or when MirrorHand has learned something new since then. Only pairing again helps:

1. On the PC: Windows Settings > Bluetooth & devices > Devices, then Remove device for every entry of this iPhone.
2. On the iPhone: Settings > Bluetooth, (i) next to the PC, then Forget This Device.
3. Close Windows Settings. While they are open, the iPhone may connect the wrong way.
4. On the iPhone: Settings > Bluetooth, then tap the name of the PC under Other Devices. Confirm on both sides.

The doctor never removes a pairing itself.

### Bluetooth is slow

The doctor measures up to five times how long the iPhone takes to confirm a keyboard report, and the middle value counts. The report says «no key is down». Before it goes one that says «too many keys at once», which a computer ignores. So nothing happens on the iPhone. Normal is 2 to 14 ms. Above 100 ms the iPhone visibly lags behind.

Both causes we have seen are on the PC: a processor above 90 %, and too little free memory. The Bluetooth part of Windows then gets its turn too late, and we measured 84 to 900 ms. A higher priority for MirrorHand, a restart of it and turning Bluetooth off and on did not help. Closing other programs did, at once.

So the doctor checks both and names the program that uses the most. Programs with the same name count together. A service in the background cannot be closed, and then the doctor says so. It never closes anything itself.

A key that MirrorHand lets go too late counts again and again: after about half a second the iPhone repeats it, and «Hello!» becomes «Hello!!!». MirrorHand then adds `"late": true` to its answer. On the iPhone, Settings > Accessibility > Keyboards & Typing > Key Repeat turns this off. The doctor only advises it and never changes it.

Memory here is what Windows can still promise to programs, in RAM and page file together. Task Manager calls it «Committed». Free RAM says little, because Windows fills it with copies of files. With 1 GB left, programs failed at random.

The reports for the measurement count as a touch of the person. While an AI is at work or is waiting for an answer, nothing is sent and the check `delay` is skipped.

### The picture breaks off

An iPhone ends the mirroring if nobody answers it for some seconds. That happened on a PC that had been busy for hours. For this reason MirrorHand and UxPlay run with high priority: they need little, but at once.

The check `receiver` warns if one of the two does not. If the picture has just stopped, this is a problem, and the repair restarts that part, which gives it its priority back.

If both have it, the check `picture` lists the steps for the Wi-Fi. As soon as the iPhone has hung up, `mirroring` says how to choose MirrorHand again.

### The firewall

Two different things can keep the iPhone out:

- **No rule.** Windows asks once whether it should let `uxplay.exe` through. The repair adds the rule if the app has passed in a function for that, which needs an administrator. Otherwise the page of Windows for it opens.
- **A rule that blocks.** Windows makes it when somebody presses Cancel at that question. It wins over every rule that allows, and no iPhone ever finds the PC. Because a person has decided that, the doctor explains how to allow it and changes nothing.

By hand: Control Panel > Windows Defender Firewall > Allow an app or feature through Windows Defender Firewall. Click Change settings and tick Private next to uxplay, not Public. If it is not in the list, add it with Allow another app. Close with OK.

A rule only counts if it is for the very file that MirrorHand starts, for TCP and UDP, and for the kind of network the PC is in. If there are only rules for private networks and this one is marked as public, the doctor says so and opens the page where that can be changed. Only the person knows whether the network is their own.

If it is your own Wi-Fi, make it private: Windows Settings > Network & internet > Properties > Network profile type > Private network. A tick at Public would let every device in every café and hotel knock at this PC.

[The shortcut](SHORTCUT.md#your-wi-fi-must-be-private) stays closed in a public network. If one is set up on an iPhone, the check warns about that too.

Files, the clipboard, website tests and the shortcut do not go through the receiver. Python serves them itself, most of them at another port each time. So `python.exe` needs a rule of its own, for TCP. Without it there is a warning, and the same steps help. The error `PAGE_NOT_OPENED` can come from that, or has [another reason](SHARING.md#if-it-does-not-work).

The doctor looks at the program that runs the service. In a virtual environment, that is the Python it was made from: Windows never sees the one in its folder.

### Phone Link

The iPhone gives its messages and notifications to one program of a PC at a time. If Phone Link by Microsoft (`PhoneExperienceHost.exe`) has them, MirrorHand gets the error `PHONE_LINK`, and Windows names it 10048. Phone Link runs on many PCs without being connected to an iPhone, so the doctor speaks up only if something is missing.

The button «Quit Phone Link» ends it. Windows may start it again at the next sign-in. To prevent that: Windows Settings > Apps > Installed apps > Phone Link > Advanced options > Background app permissions > Never. Whoever wants to use Phone Link with the iPhone leaves messages and notifications off in MirrorHand. Why MirrorHand does not use Phone Link itself: [decision 39](adr/0039-own-services-instead-of-phone-link.md).

This was measured by others, see [THIRD_PARTY.md](../THIRD_PARTY.md). Nobody has tried the button on a PC with a connected Phone Link yet.

## Repair

«Fix problem» (`fix_all`) takes the first problem, repairs it, checks everything again and goes on. It stops where the person has to do something, and the first check with the state `problem` says what. A repair that has been tried once is not tried again.

| Check | What the repair does |
| --- | --- |
| `radio` | turns on Bluetooth |
| `copies` | ends our own old programs, each by its number and the time it was started |
| `service`, `api`, `visible` | `restart_service()` |
| `messages` | ends Phone Link, and nothing else. Only the button of this check does that, never «Fix problem» |
| `receiver` | `restart_receiver()`, or `restart_service()` if MirrorHand itself runs without high priority |
| `firewall` | `allow_receiver(path)`, unless a rule blocks or only the kind of network is wrong |
| `windows`, `disk`, `network`, `vpn`, `text` | opens the right page of the Windows settings. The person does the rest |

After a repair the doctor waits up to 20 s for what comes back by itself, such as the connection of the iPhone. A repair may take 120 s, because Windows may ask for permission meanwhile.

The report after a repair has two more fields. `fixed` lists the checks whose problem has gone with a repair, and `failed` says why the last one did not work, or that it has changed nothing. That happens when somebody says no to the question of Windows.

## The connection test

`try_out(phone)` uses the iPhone for about 5 s, at the end of the setup or when something feels wrong:

| Part | What it does | If it fails |
| --- | --- | --- |
| `live` | looks whether there is a picture | the same advice as `mirroring`, `lock` and `picture` |
| `keys` | opens the search of the iPhone with Cmd+Space | it swipes the search open on the home screen and types `zylinder`. If that arrives, AssistiveTouch must be off, then Bluetooth off and on again. If not, [Full Keyboard Access](SETUP.md#2-settings-on-the-iphone) must be off. In an app, or if the swipe has no effect, it names both |
| `typing` | types `zylinder 2468 grün` and reads it back from the picture | if `y` and `z` have changed places, the two sides expect different keyboards. The part `layout` puts that right, and this part is then repeated. If keys arrive twice, the [PC is too busy](#bluetooth-is-slow) |
| `tap` | touches the button that empties the search field | if keys work and touches do not, Zoom must be on: Settings > Accessibility > Zoom |
| `layout` | types two to six short lines, reads them and deletes them, until it knows the [keyboard layout](adr/0026-keyboard-layouts.md#finding-the-layout) of the iPhone. If MirrorHand had another one, it changes to it | a warning, and the layout in MirrorHand stays. Without an iPhone in the list of devices this part is skipped |
| `back` | closes the search | go to the home screen by hand |

The app that was open before is open again afterwards. If the search itself was open, the home screen is. `delay_ms` is the time from the touch until the picture changed.

For programs, `causes` names the settings that are the likely reason, the first one to look at first:

| Cause | Follows from |
| --- | --- |
| `zoom` | keys work, touches do not |
| `assistive_touch` | letters arrive, keys with Cmd do not |
| `full_keyboard_access` | no key arrives |
| `full_keyboard_access`, `assistive_touch` | no key opens the search, and it cannot be told apart, for example because an app is open |
| `keyboard_layout` | wrong characters arrive, and `layout` has found no answer. After any other cause it comes last, because the next test may solve it |
| `key_repeat` | keys arrive twice |

Nothing is typed without a live picture that shows the open search field, and the test looks again before every step. On the lock screen, digits would count as attempts at the passcode. They only follow after the letters before them have been seen in the field.

The test stops and touches nothing more as soon as the search has closed or the person takes over in the window of MirrorHand. A finger on the iPhone itself is noticed only if it closes the search.

## For programs

```python
from mirrorhand.doctor import Doctor
from mirrorhand.trial import try_out

doctor = Doctor(restart_service=None, restart_receiver=None, allow_receiver=None)
doctor.report()                  # {"checks": [...]}
doctor.hardware()                # {"able": True, "checks": [...]}, None if it is not known yet
doctor.fix("radio")              # {"checks": [...], "fixed": ["radio"], "failed": ""}
doctor.fix_all(stop=event)       # the same; event is a threading.Event that ends it early
try_out(phone)                   # {"checks": [...], "done": True, "causes": [], "code": "", "delay_ms": 245}
try_out(phone, "en", "ch", save) # the same; save("de") is called if the iPhone has the German layout and not the Swiss one
```

- `restart_service()` and `restart_receiver()` return once the part runs again. Without them, these repairs are left to the person. Inside the service, leave out `restart_service`: it cannot restart itself and still answer.
- `allow_receiver(path)` lets the receiver and the Python that runs MirrorHand through the firewall, like `open_firewall` in `mirrorhand/setup.py`. It may ask for an administrator once.
- `facts` replaces readings. With `facts={"clients": lambda: clients(command)}` an AI program also counts as outdated if it starts another copy of MirrorHand. Without it, only an entry whose program is gone, or that is switched off, does.
- All methods may be called from several threads. If a value from the last run still hangs, the next run waits for that one and starts no second.

A new part that can fail needs a function that reads, a function that judges, a line in `CHECKS`, a row in the table above and a row in the table `SICK` of `tests/test_doctor.py`.

## Limits

- The doctor sees this PC and what MirrorHand knows. Which Wi-Fi the iPhone is in only shows in the steps of `mirroring`, where the person compares.
- It knows the firewall of Windows, not those of other makers. Rules without a program, for example for a port, do not count.
- A guest network and a VPN are recognised by their names and kinds. Both are only warnings for this reason.
- It names the largest user of the processor or of the memory, not the one at fault.
- The load of the processor is that of half a second. It can be over by the time the person reads it.

## Not tried yet

- Turning on the radio. The calls are tested against a stand-in, because the radio of the test PC stays on.
- The connection test and the delay with a real iPhone. By the standard for keyboards it ignores «too many keys at once».
- Whether the names of menus match iOS 26 word for word. The English ones are those of [SETUP.md](SETUP.md). In German, «Dieses Gerät ignorieren», «Andere Geräte», «Koppeln» and Allgemein > Tastatur > Hardwaretastatur are from memory. So is the English «Keyboards & Typing > Key Repeat».
- Whether the list of allowed apps shows uxplay after a rule has blocked it.
