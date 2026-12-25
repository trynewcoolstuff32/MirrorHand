# 34. Connecting again without the person

Status: accepted, 2026-12-25. Tested with a drawn Control Center and real mDNS packets inside one PC, and once on an iPhone 14 Plus (iOS 26) with the button: the picture was back 8 s after the request, at the first try. That it starts without the button after a break of Bluetooth or of the Wi-Fi has not been seen on an iPhone yet.

## Context

The person wants the mirroring to start as soon as the iPhone is near. Bluetooth connects by itself. The mirroring does not: only the iPhone can start it, and no version of iOS up to 27 has an action for it that a shortcut could use. The way is always the same three touches: open the Control Center, «Screen Mirroring», the row of this PC.

Before the mirroring runs, there is no picture. MirrorHand can touch, but it does not see what it touches. A wrong touch in the list would send the picture to a television.

## Decision

`connect.py` learns the way with a picture and repeats it without one. The setting is `auto_connect`, and it is off until the person turns it on.

Learning:

- While the iPhone is mirrored and nothing has moved for 3 s, MirrorHand opens the Control Center and the list, notes both places and closes them again. It chooses nothing in the list.
- After every beginning, the list in which the person has chosen this PC is still open. MirrorHand closes it once, also if it knows the way already or has given up looking for it. The Control Center behind it is closed too, if its tile is where it was before or no place is known yet. In the second case an app with exactly one similar symbol can go home, if the first swipe has closed both. MirrorHand waits 5 s and then looks as usual. The wait is for the iPhone: it did not ask for receivers in 4 of 4 tries when the list was opened again within 4 s, and it did in 5 of 5 after 8 s or more.
- A home screen with a moving widget is never still. So it also counts if for 10 s only the same few places have moved, at most 2 % of the picture.
- The Control Center slides in. One time in five it was read before it stood, and then its symbols lie elsewhere. MirrorHand reads until the symbol has been in the same place twice.
- A row counts with a name or with its symbol, because the text recognition misses some names. Where the next row would be, the picture has to be empty: a row that was not recognised at all would move the others.
- The row that is noted is the one without a picture, because the list stands elsewhere then. See «Where the row is».
- The places count for one set of AirPlay receivers. MirrorHand asks the network who is there (mDNS) and keeps a hash of each name, for up to 10 sets per iPhone. With and without the television there is one look each.
- It asks five times within 0.9 s, and also from a port of its own, because devices answer such a question directly and at once (RFC 6762, 6.7). In one Wi-Fi a television missed 6 of 20 single questions and none of 20 times three. Two questions to everybody, 1 s apart, had missed it 2 of 12 times, and then the set of receivers looked like another one.
- If this PC stands above all others in the list, and there are at most four rows, the same place also counts when some of the others are missing. The list is alphabetical and as high as with four, so the first row stays where it is, and none of the known ones can be in it. If several larger sets are known, this PC has to be the first one in all of them, and a set that is never tried again counts as one where it is not. A television on standby is the reason: on 25 December 2026 it did not answer ten questions within 2 s, and a minute later it answered 54 of 54. MirrorHand did not touch anything then, although it knew the way.
- After three looks without success it stops, until the person turns the switch off and on. A look during which the receivers have changed counts a quarter. The log says at which point each look has ended, without any name.

### Where the row is

The list is a box in the middle of the screen. Measured on an iPhone 14 Plus with iOS 26, in units of 500 to the width:

| | with a picture | without one |
| --- | --- | --- |
| Rows that the box is high | 4 to 7 | 4 to 7 |
| Below the rows | «Stop Mirroring», 60 high | nothing |
| First row, from the top of the box | 140 | 140 |
| From row to row | 57.5 | 57.5 |
| Height of the box | 171 + 57.5 for each row | 113 + 57.5 for each row |

So each row is 29 units further down without a picture. An iPhone of another width has the same list in points. MirrorHand gets the scale from the distance between the title and the rows. If the rows do not have these distances, nothing is noted: a list that looks different may also move in another way.

That a list with fewer than four receivers is as high as one with four was measured with a picture. Without one, a touch at 510 hit the first of two receivers, as calculated.

Checked without a picture: with five receivers, a touch at 481 hit the first row and one at 510 the second, as calculated. With seven, a touch at 509 hit the third.

Repeating starts in one of three ways:

- By itself, only after Bluetooth has come back, and only with a sign that the iPhone is unlocked. The only sign so far is a picture that ran until less than 20 s ago and broke off together with Bluetooth. Only pictures that arrive count, not the word «live»: a PC that wakes up still has that from before. An iPhone locks itself after 30 s at the earliest.
- By itself, when the pictures stop because of the Wi-Fi and Bluetooth stays. The receiver says `lost` then, for 15 s, before it gives up. If the person ends the mirroring, it does not. The last picture must be less than 28 s ago.
- With `POST /v1/connect`, when the person presses a button. Then they are the ones who say that the iPhone is unlocked.
- With the step `connect` of an AI. MirrorHand asks the person first, and «Connect» is the same button. An AI that has lost the picture gets this step as its next move, instead of asking for a hand on the iPhone. Without a known way nobody is asked.

When the iPhone comes home after more than 10 min, it was in a pocket and is locked. Then MirrorHand touches nothing. It sends the event `message`, and the window shows «Your iPhone is here» with a button for `POST /v1/connect`:

- At most once per return, once after a start of MirrorHand, and once after this PC has slept for more than 10 min. A short gap in Bluetooth does not count.
- Only if the button would work: `auto_connect` is on, the receiver waits, this PC is announced and the places for this set of receivers are known. MirrorHand looks 0, 10, 30 and 60 s after Bluetooth is back, because the Wi-Fi takes longer. After this PC has slept it leaves out the first look: Windows may still say that an iPhone is here which has gone. The word «live» from before the sleep counts for nothing then. Nobody hears anything if the iPhone had gone during the sleep, Windows still reported it afterwards, and it comes back between 1 and 10 min later.
- `notify.pc` turns it off.

Before each touch in the list:

- The receivers must be the same as at the look, or some of them if this PC stands above them all. The one of this PC must be announced. MirrorHand checks that before the first touch and again while the list is open. The row must be the same for those that answered the second time, and for all that answered at least once: two televisions can answer in turn, and the iPhone shows both.
- The iPhone asks the network for receivers when the list opens. If that question does not come from its address within 3 s, there is no second touch.

Limits that always hold:

- At most two tries, and none after the list was open: a touch in the same place would hit a row then.
- If the list has not opened three times in a row, the way is forgotten and the next picture shows it anew. Once is not enough: mostly the iPhone is only locked.
- If a touch in the list has led nowhere beside other receivers, this set and those that answered are never tried again until the person turns the switch off and on.
- MirrorHand presses no key on this way. On a locked iPhone, digits could count as a wrong passcode. The one exception is the PIN of its receiver, if the person has pressed the button and the iPhone asks for it ([decision 44](0044-type-the-pin.md)).
- By itself it never interrupts an AI, and what the person has ended stays ended.
- The log has only the kind of an error or how long a connection took, no address and no name of a receiver.

Considered and left out:

- Trying when the iPhone comes home in a pocket: it is locked then, and we do not know what a blind touch does on its Lock Screen.
- Unlocking: only the person does that.
- The question of the iPhone as a sign that it is unlocked: other things on the iPhone ask for AirPlay devices too.
- Doing nothing as soon as there is another receiver: whoever has a television would never get it.

## Consequences

- By itself it helps after a short break, such as a few steps out of reach. After a longer one, the person unlocks the iPhone and presses the button in the notification.
- `connect.json` keeps two places, the height of the screen, the address of the iPhone in this network and the hash of the names. What was learned before the rows were calculated for a list without a picture does not count any more, and the next picture is used to learn it anew.
- The person sees the Control Center open for some seconds after turning the switch on, and once more for each new set of receivers.
- `python -m mirrorhand.connect` shows what this network carries: whether the PC is announced, how many other receivers there are, and whether the question of the iPhone arrives. It names nobody.

## Limits

- The list is in alphabetical order, and the chosen receiver does not move to the top. That was tried with a second receiver whose name comes first.
- When its list opens, iOS 26 asks for `_raop._tcp` and `_airplay-bds._tcp` within 0.2 s, and for `_airplay._tcp` only if it does not know the receivers yet. The Control Center alone asks for none of them. All three count.
- The box was measured on one iPhone and one version of iOS. The other widths are calculated.
- The receiver takes some seconds to notice that the iPhone has gone, UxPlay 15 s by default. If that takes longer than 20 s, nothing happens by itself.
- If the person locks the iPhone with its button in those 20 s, or presses the button on the PC while it is locked, the touches reach the Lock Screen. They are a swipe, at most two touches, and no key.
- A receiver that misses all five questions, or is reached without the Wi-Fi, is not noticed. That matters if it stands above this PC in the list: MirrorHand may know the way without it from another day, and the iPhone may still show it. The questions before the first touch and while the list is open would both have to stay without an answer.
- MirrorHand compares only with the 10 sets it has kept. A new version of `connect.json` starts empty, also without the sets that were never to be tried again: the next picture measures them anew.
- The same holds for receivers that are new in the network and silent, if with them the list has more than four rows: it is higher then, and every row stands elsewhere.
- A connection that breaks off while this PC sleeps leaves one line of UxPlay and no silence before it. MirrorHand reads that line, so the receiver waits again at once after the PC has woken up.
- The symbol of «Screen Mirroring» has to be the only one of its kind on the first page of the Control Center.
