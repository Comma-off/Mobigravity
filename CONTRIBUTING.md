# Contributing

Thanks for helping. A few ground rules keep the project useful and safe to host.

## Hard rules

* **Never commit or attach Google's APK, extracted resources, decompiled code, or icons.**
  Attach `mobigravity inspect --manifest` / `diagnose --json` output instead.
* **No circumvention.** No patches that bypass sign-in, licensing, region checks, Play
  Integrity, SafetyNet or permission checks, or that spoof Googlebook OS system features.
* **No fake functionality.** A feature that is not implemented must say so in the UI and
  docs. Do not stub a call so it "succeeds".
* **No secrets.** Signing keys stay outside the repo (`.gitignore` covers common formats).

## Workflow

1. Open an issue first for anything larger than a fix.
2. `pip install -e '.[test]'` and `pytest` must pass. Add tests for every patch or rule:
   `tests/fixtures.py` builds synthetic APKs; extend it rather than adding binary files.
3. New patch: follow "Adding a patch" in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
   document it in [docs/PATCHES.md](docs/PATCHES.md).
4. Diagnostics: every claim needs a source (link in [docs/RESEARCH.md](docs/RESEARCH.md))
   or must be phrased as unverified.
5. Icon changes: edit `branding/generate.py` and re-run it; do not hand-edit outputs.

## Reporting test results

When you try MobiGravity on a real device, open an issue with: Antigravity version, input
type (single APK / split set), device + Android version, the REPORT.md summary, and what
worked. This is how versions move from *untested* to *supported*.

Code style: standard library first, type hints, small modules, error messages that tell the
user what to do next.

## License

By contributing you agree that your contribution is licensed under the GNU LGPL v3.0 or
later, the project's license. New source files start with
`# SPDX-License-Identifier: LGPL-3.0-or-later`.
