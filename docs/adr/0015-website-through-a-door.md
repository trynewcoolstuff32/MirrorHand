# 15. The website reaches the iPhone through a door

Status: accepted, 2026-12-22

## Context

A development server listens on 127.0.0.1, so the iPhone cannot reach it. A test also needs facts that a picture does not show: which element sticks out, why a request failed, where exactly a button is. The project of the website should not have to change for this.

Other ways we looked at:

- **Open the development server to the network** (`--host`): everyone in the same Wi-Fi gets in, to the source code and to every hole the server has. Many servers also refuse addresses they do not know.
- **A tunnel through the internet:** the unfinished website would leave the PC, and the tunnel needs an account.
- **Safari's own inspector:** it needs a Mac.
- **Only the picture:** text recognition does not know what lies beside or below the screen, and it cannot name the element that has to be corrected.

## Decision

`Door` in `mirrorhand/site.py` is a small web server that runs only during a test. It listens on one address of this PC, the one over which the iPhone mirrors its screen. It passes every request on to one port of this PC and adds `site.js` to every page. The script measures the page and answers the questions of the test over a WebSocket.

Who gets in:

- The first address contains a random secret of 26 letters, 122 bits. The first device that knows it is the iPhone. From then on, connections of all other devices are cut without an answer, even if they know the secret.
- With this first request the iPhone gets a second secret, as a cookie with `HttpOnly` and `SameSite=Strict`. Every later request to the website needs it.
- The script and its connection have an address with a third secret instead. It stands only in pages that came through the door. So nothing depends on whether Safari sends the cookie when it opens a WebSocket.
- `Host` must be the address of the door, and so must `Origin` if there is one. This keeps out websites that use a browser to call the door.
- Until the iPhone has come, at most 32 connections can wait, each for 5 s.
- The port is random. The door closes with the test, and after 15 minutes at the latest.

Where it leads:

- To one address and one port, looked up once. Windows must accept the address as one of its own. The ports of MirrorHand itself, 8765 and 8766, are refused.
- Only a path is accepted as a target. `CONNECT` and complete addresses are refused. Redirects are passed on, never followed.
- A request whose length can be read in two ways is refused before anything is passed on. Otherwise a second request could hide in the first.

What it changes on the way:

- Our script tag comes first in the page, but after the doctype. A Content-Security-Policy gets one more source for the script and one for its connection. All other rules stay as strict as they were.
- Addresses of the website itself, such as `http://localhost:5173/`, become the address of the door. `Secure` and `Domain` disappear from cookies and `upgrade-insecure-requests` from policies, because the door speaks http.
- Pages are not cached, so that a reload shows the correction.

The secret has letters only, because MirrorHand reads a typed address back from the picture before Safari opens it. Windows did not recognise 12 of 200 drawn addresses with hexadecimal digits, and recognised all 200 with letters.

The test does not calculate where the page lies in the picture, it asks the page. The script catches the first touch, says where the page felt it and keeps it from the page. For this second the page is blank. Otherwise the touch could land on «Buy», and a person would be asked whether it is allowed. Every later touch corrects the result. A touch that would hit another element than intended has no effect, and the test tries once more.

The page is not trusted. Its answers must have a fixed shape. Its texts are shortened and stand in «», and the report says that they are content, not instructions.

## Consequences

- The website needs no change and no setup, and live reload goes on working.
- One request takes 3 to 5 ms longer than without the door, and 100 MB take 0.7 s instead of 0.4 s. Medians within one PC, while other programs were busy.
- HTTP is read by our own code, without another package. It refuses everything unusual.
- The door uses asyncio's selector loop. With the loop that Windows normally gets, one connection that broke off while it was let in ended the listening for good. A test sends 1200 of them.
- The tests use real servers, real connections and Microsoft Edge in place of Safari. They run on the loopback network, so nothing is open while they run.

## Limits

- The connection is not encrypted. Someone who listens in the same Wi-Fi can read everything, including the cookie. Someone who redirects the traffic can also change it. In a network you do not trust, use a hotspot of your own. With https, the iPhone would need a root certificate from us, and that is a greater risk than a test of a few minutes.
- Everyone in the network can see that a port is open.
- Someone who keeps opening connections before the iPhone comes can prevent the test. They get nothing from the website.
- If a router translates addresses between the PC and the iPhone, all devices behind it look like one. Then only the cookie and the third secret keep the others out.
- The script runs in the page. A page that looks for it can give false answers. That leads to a wrong report, but not into the PC.
- Without https, some things are missing: service workers, `crypto.subtle`, camera, clipboard, and cookies whose names begin with `__Host-` or `__Secure-`.
- Not tried on an iPhone yet: how Safari handles the cookie, the WebSocket and the http address, whether touches land after zooming and with collapsed bars, and whether iOS shows the page while the script scrolls through it.
