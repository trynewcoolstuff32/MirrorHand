# 4. Find the pointer in the picture

Status: Replaced by [0009](0009-touch-screen-and-keyboard.md), 2026-12-23. There is no pointer any more.

## Context

A relative mouse only says «a bit to the right». iOS accelerates the movement and never reports where the pointer is.

## Decision

The tool compares two pictures, one before and one after a move, and finds the pointer in the difference. It learns how far a fast move carries and drives straight to the target when it is sure enough.

## Consequences

- 1.2 s per tap after the first one, 3 s and more for the first.
- 0 of the simulated clicks missed by more than 20 px (500 px wide picture).

## Limits

- The pointer is invisible on dark buttons.
- The picture lags 0.45 to 0.6 s behind. Every look costs that time.
