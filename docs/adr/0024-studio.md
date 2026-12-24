# 24. Studio: a page of the local API

Status: accepted, 2026-12-23. Tested in Microsoft Edge 159 with an invented iPhone, not on a device.

## Context

Settings, devices, approvals, diagnosis and charts need more room than the window with the iPhone. The goal is the feeling of the system settings of a Mac or an iPad: quiet, quick, and every control where one expects it.

MirrorHand has no build step and few dependencies. Several agents build pages at the same time, so a page has to be small and look right without effort.

The [local API](0017-local-api.md) keeps every web page out. The studio is a web page itself, and shares the browser with all others. What reaches 127.0.0.1 is not only the browser of the person: other accounts of this PC, containers and other pages can send requests as well. A cookie belongs to a host name and goes to every port of it.

## Decision

- **Plain HTML, CSS and JavaScript modules** in `mirrorhand/studio/`, delivered by the local API under `/studio/`. No packages, no build step, nothing from the network. Own controls in one file, own symbols as SVG, the fonts of Windows.
- **A window of Edge without an address bar**, with a browser profile of its own in the folder of MirrorHand. Extensions and other pages of the person do not run there. Without Edge, the usual browser shows the same page.
- **One window at a time.** Edge opens a new one for every request. As soon as it shows its page, MirrorHand closes the one from before, which it finds by the profile. To reuse the old window would be quicker, but its visit may have ended, and then the person could never get in again.
- **A key that works once.** Whoever has the token asks `POST /v1/studio` for an address. It holds a key behind `#`, a part that browsers send to nobody. The key ends with its first use or after 2 min: a PC with all cores busy needed 34 s to open the first window of Edge. The page takes it out of the address and the history at once.
- **Two halves for each visit.** For the key, the page gets a path that nobody can guess, such as `/studio/<43 characters>`, and the browser gets a cookie with `HttpOnly`, `SameSite=Strict` and this path. A request needs both. Another page can make the browser send neither, a program on another port gets no cookie, and the page itself cannot read it.
- **Only its own page.** `Host` must be 127.0.0.1 with the right port, `Origin` must be absent or our own, and `Sec-Fetch-Site` must say `same-origin`. A trick with DNS names fails at the first, a page on another port at the last two.
- **MirrorHand proves itself first.** If it ends while the window stays open, another program can take its port. So before the page uses path and cookie on a new connection, it sends a random number, and the answer must be its HMAC-SHA256 with the path as the key. `Host` is part of it, so nobody can fetch the proof from the real MirrorHand on another port.
- **A visit survives a restart.** The last 16 visits are in `studio.json`, next to `api.json`. An open window goes on by itself when MirrorHand is back. A visit that nobody uses for 30 days ends.
- **Strict rules for content.** The Content Security Policy allows files of the studio only, no scripts or styles in the HTML, and no text that becomes HTML (`require-trusted-types-for 'script'`). Replays of sessions hold texts from the iPhone. They run in a sandbox and cannot reach the API.
- **The state comes over `/v1/events`.** A hidden window closes its connections, because a browser allows 6 of them for one address.
- **The editor of automations changes lines of SKILL.md.** People, AI programs and the studio share one file. The page gives words to each step and fields to the usual ones. Every other line stays as it is, and only MirrorHand decides whether a file can run.
- **What this MirrorHand cannot do has no place in the sidebar.** A page names the request that it needs. The studio asks for it once per connection.
- **The live picture is drawn on a canvas.** An `<img>` shows each picture of such a stream only when the next one begins, so it would always be one behind.

We compared:

| Way | Why not |
| --- | --- |
| Token in the address or in the page | the history, extensions and other pages could get at it |
| Cookie alone | goes to every port of 127.0.0.1, and no proof of who listens |
| Token in a header, kept in the memory of the page | lost with F5, and a script in the page could read it |
| WebView2 inside the Windows app | possible later with the same pages; today the studio would need the app |
| Controls drawn by the Windows app itself | text input, screen readers and charts would have to be built from scratch |
| Electron, Tauri | about 100 MB, or a build step and packages |

## Consequences

- A new page is one file and one line, see [docs/STUDIO.md](../STUDIO.md).
- Everything the studio can do, own programs can do over the API as well.
- The installer has to bring the folder `mirrorhand/studio`.
- The tests drive a real Edge without a window. They click, type and touch, measure the contrast of every text on its real background, and fail if a text is cut off or a control is smaller than 44 px.

## Limits

- A program that runs under the same account can read `api.json` and `studio.json`, and so it can do everything. Windows does not separate programs of the same account.
- While MirrorHand is not running, a program that has taken its port can show a page of its own when the person reloads the window. It learns neither path nor cookie, but it can look like the studio.
- Without Edge, every request opens one more page in the usual browser.
- Other browsers show plainer controls. The studio should work there as well, but the tests run in Edge only.
- Nobody has looked at the window of Edge with its real frame yet. All pictures come from an Edge without a window.
- A run that somebody starts in the studio ends when its window closes. A schedule does not need the window.
- The editor recognises an input with a password or a code by its name, as MirrorHand does. With another name, it shows on the screen while somebody types it.
