# 3. Text recognition by Windows

Status: accepted, 2026-12-22 (written down afterwards)

## Context

A screenshot costs an agent about 700 tokens, the text of the same screen 100 to 300. Text recognition must run on the PC, because the picture shows private content.

## Decision

`Windows.Media.Ocr` reads the picture, enlarged three times and in greyscale. The agent gets text with coordinates.

## Consequences

- Version 1 needed 0.1 to 0.3 s per screen. No download, no network.
- On 2026-12-23, on drawn pages whose text was known, 98.6 to 99.6 % of the words were right. The whole screen took 90 to 180 ms, a strip 6 to 15 ms.
- Greyscale matters: on the worst test page, colored highlights dropped the recognition rate to 71 %, greyscale raised it to 94 %.

## Limits

- Icons without text stay invisible. `zoom` returns a picture for those cases.
- Windows needs an installed language with text recognition.
