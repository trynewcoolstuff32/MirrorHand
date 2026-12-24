# 1. Control over Bluetooth, picture over AirPlay

Status: accepted, 2026-12-22 (written down afterwards). Since [decision 9](0009-touch-screen-and-keyboard.md), the PC is a touch screen instead of a mouse.

## Context

An AI agent needs to see an iPhone and to operate it. Apple offers no interface for this on Windows. WebDriverAgent works, but needs a cable, a signed app on the iPhone and a new signature every 7 days with a free account.

## Decision

The PC poses as a Bluetooth LE keyboard and touch screen, in version 1 as a keyboard and mouse. The picture comes through AirPlay screen mirroring. Both are built into every iPhone.

## Consequences

- No app on the iPhone, no jailbreak, no cable.
- The person turns Zoom on and AssistiveTouch off, and pairs once.
- The tool knows only what is visible. It has no access to the structure of an app.

## Limits

- The Bluetooth adapter must support the LE peripheral role.
- PC and iPhone must reach each other in the same network.
- Apps can block or replace the mirrored picture.
