# Logo and colours

<p><picture><source media="(prefers-color-scheme: dark)" srcset="logo-dark.svg"><img src="logo.svg" width="350" alt="MirrorHand"></picture></p>

The name MirrorHand and the logo are not covered by the license of the code. You may use both to talk about MirrorHand, but not for a product of your own and not in a way that suggests we stand behind it.

## Files

| File | For |
| --- | --- |
| `symbol.svg`, `symbol-dark.svg` | the symbol on light and on dark ground |
| `logo.svg`, `logo-dark.svg` | symbol and name on light and on dark ground |
| `symbol-mono.svg`, `logo-mono.svg` | one colour: they take the text colour where they are part of a page, and are black otherwise |
| `icon.svg` | a full square for places that do not want transparent parts, such as a profile picture |
| `mirrorhand.ico` | the Windows icon, with 11 sizes from 16 to 256 pixels |
| `social.png` | the picture in a chat or a post that links to GitHub or the website, 1280 x 640 |
| `readme.webp` | the large picture at the top of the README, dark on light pages too |

Do not edit the drawn files themselves. Two scripts make them:

- `draw.py` contains the geometry. It draws the SVG files and the Windows icon, plus the copies in [website](../website).
- `pictures.py` renders the other pictures from the drawing at the top of the [website](../website/index.html). Run it when that drawing changes. It needs Microsoft Edge.

## Website

The folder [website](../website) is the whole site: plain HTML and CSS, without a script or a build. To look at it, open `website/index.html` in a browser.

- The English and the German page have the same sections. Change both. `tests/test_website.py` checks that, along with links, colours, size and wording.
- The download button leads to the latest release. As long as there is none, change one line at the top of `website/style.css`. The button then says "Coming soon, build it yourself today".
- GitHub Pages shows the branch `pages`, which holds only this folder. This command brings a new version there: `git subtree push --prefix website origin pages`.

The branch alone puts nothing online. One setting is missing, and only the owner of the repository can make it:

1. Publish the release with the installer, and push the branch `pages`. The website also links to documents on `main`, so they must be there too.
2. Open [Settings > Pages](https://github.com/trynewcoolstuff32/MirrorHand/settings/pages). Under Branch, choose `pages` and `/ (root)`, then press Save.

The site is then at <https://trynewcoolstuff32.github.io/MirrorHand/>. GitHub needs up to 10 minutes for it. "Unpublish site" on the same page takes it offline again.

## The symbol

Two screens, one in front of the other. The front one is made of glass, so the corner of the one behind shines through: what you touch in front happens behind.

- The symbol fills a square of 10 units. From left to right: line 1, space 2, line 1, space 2, line 1, space 2, line 1.
- So each square measures 7 units with its line, and the front one stands 3 units further right and 3 further down.
- The corner has a radius of 1.5 units along the middle of the line, with smoothing 0.6. That is the corner of the program window.
- Both panes have the same colour. The back one covers 30 %, the front one 72 % of what is behind it.
- At 20, 30, 40, 50 pixels and so on, every edge falls on a whole pixel. For other small sizes, `draw.py` has its own whole numbers in `FITTED`. Use `mirrorhand.ico` there instead of a scaled SVG.
- In the Windows icon the panes let nothing through, so it can be seen on a light and on a dark taskbar.

The letters of the name are drawn for it. Their stems are almost as wide as the line of the symbol, and the dot on the i is a small square with the same corner. The capitals are 6 units high and stand in the middle of the symbol, 3 units to its right.

## Colours

| | On light | Contrast on white | On dark | Contrast on `#0A0E18` |
| --- | --- | --- | --- | --- |
| Front line | `#0055F5` | 5.8 | `#8ABEFF` | 10.0 |
| Back line | `#3D90FF` | 3.2 | `#3D7DF0` | 5.0 |
| Panes | `#D8E9FF` | | `#28406B` | |
| Name, text | `#0A1430` | 18.2 | `#F4F7FD` | 18.0 |
| Smaller text | `#4A5876` | 7.1 | `#A8B5CE` | 9.3 |

Links and buttons have the colour of the front line. White on `#0055F5` has a contrast of 5.8. The back line is for drawings, not for text.

Grounds: white and `#F3F7FE` in light, `#0A0E18` and `#111829` in dark, and the dark blue `#0B1B45` for a section that has to stand out. The square icon goes from `#2E86FF` at the upper left to `#0A3FC4` at the lower right.

## Space and size

- Leave at least 3 units free on all sides, which is a third of the height of the symbol.
- Smallest size: 16 pixels for the symbol, 20 pixels in height for symbol and name together.
- On photos and on strong colours use `symbol-mono.svg` or `logo-mono.svg` in white, or `icon.svg`.

## Please do not

- change the colours, add a shadow or an outline, turn or stretch the logo
- hide the part of the back square that shines through: without it the symbol looks like the usual one for copying
- write the name in another font next to the symbol, or in other letters than MirrorHand
- put the symbol together with the logo of Apple, Anthropic or OpenAI, or draw it on an iPhone as if it belonged to the device
