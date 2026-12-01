# Compatibility

## Supported environments

| | Status |
|---|---|
| Patcher host | Linux, macOS, Windows with Python 3.10+. CI runs Linux. |
| Target Android | Whatever the input's `minSdkVersion` allows (reported by `inspect`). The built-in signer needs minSdk ≥ 24. |
| Antigravity versions | See [SUPPORTED_VERSIONS.md](SUPPORTED_VERSIONS.md). **None is verified yet.** |
| Devices | Phones, tablets, Android desktop mode: untested with the real app. |

## Feature matrix (expected, pending real-APK testing)

| Original feature | Expected on stock Android | Plan |
|---|---|---|
| Install next to the original | Works via `package-identity` | Done |
| Tablet / desktop UI | Unchanged: MobiGravity does not alter layouts | Done (by not touching them) |
| Phone UI | Original setup screens reported as tiny/unscaled | Needs code/resource patches (M3) |
| Sign-in | Unknown; GMS/Credential-Manager sign-in is tied to package + signer | Diagnose; no workaround |
| Agent conversations, Agent Manager, artifacts, MCP, skills, rules, hooks | Unknown: depend on sign-in and backend | Test after sign-in is understood |
| Code editing, file management | Probably app-internal; file access may differ | Test; SAF file-picker integration later |
| Git, terminal, multi-agent tool use | Blocked: depend on the Googlebook Linux VM | Terminal backend (M4) |
| Browser integration | Unknown | Investigate |

"Unknown" is deliberate. These can only be established by running the real app.

## Terminal: options on standard Android

On Googlebook OS the app drives a Linux VM through a privileged integration. On a stock
phone, a third-party app cannot obtain the AVF permissions (see RESEARCH.md), so the
original backend cannot be reproduced. Candidates for an alternative backend:

| Approach | How | Pros | Cons |
|---|---|---|---|
| **SSH to a Linux environment** | Connect over SSH to the user's Android Terminal VM (port-forwarded), a Termux `sshd`, or a remote machine | Real Linux, real git/node/python; no special permissions; same model as desktop remote dev | User must set up sshd; Android Terminal availability varies by device |
| Termux `RUN_COMMAND` | Termux's documented intent API, permission `com.termux.permission.RUN_COMMAND`, user enables `allow-external-apps` | Documented; real packages | Non-interactive (no PTY); depends on Termux |
| Embedded userspace (PRoot + rootfs) | Ship/download a Linux rootfs, run via PRoot | Self-contained | Large; Android 10+ blocks exec from app data (needs binaries packaged as native libs); ptrace overhead |
| Plain `/system/bin/sh` | Toybox shell in the app sandbox | Always available | No git/node/python toolchain; little use for agents |

Recommendation: a `TerminalBackend` abstraction in the MobiGravity runtime, SSH first
(it covers the Android Terminal VM, Termux and remote hosts with one implementation),
Termux `RUN_COMMAND` second. Desktop Linux binaries are not assumed to run on Android.
Where the backend plugs into Antigravity depends on open question 2 in RESEARCH.md.

## Things MobiGravity will not do

Bypass sign-in, licensing, region checks, Play Integrity or any permission check; spoof
Googlebook OS features; redistribute Google's APK or assets.
