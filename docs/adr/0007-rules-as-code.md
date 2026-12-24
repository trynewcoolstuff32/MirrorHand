# 7. Rules as code

Status: accepted, 2026-12-22

## Context

Rules in a text get forgotten. Reviews should look for real errors, not for missing license lines.

## Decision

`check.cmd` runs before every commit: ruff, all tests with branch coverage, and `scripts/rules.py`. The rules cover architecture, privacy, error codes, links, decisions and prose. Tests use real processes, real windows and real files. Bluetooth is the exception: no second device answers in a test, so the reports are caught before they reach the radio.

The goal is 95 % coverage per file. The limits are in `pyproject.toml`. A file below 95 may have a lower limit, and the check fails if that limit does not follow upwards.

After that, a reviewer who did not write the change reads the whole diff. Findings are fixed and reviewed again.

## Consequences

- A new module needs an entry in `LAYERS` and a test file.
- A new error code needs an explanation in AGENTS.md.

## Limits

- The checks do not prove that anything works on an iPhone. That stays a manual test.
