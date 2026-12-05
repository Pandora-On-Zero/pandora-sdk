# pandora-sdk

Everything a program needs to take hands from the 01 Glove: the wire protocol
the 01 Glove app serves, and clients for it. The app owns the gloves: it reads
the receiver, calibrates each glove and turns its sensors into a hand. A
program connects to the running app and receives finished hands (joint
angles, curls, the wrist, the 31-bone skeleton), raw readings when it wants
them, and each glove's status; it can drive the glove's haptics.

| Path | What it is |
| --- | --- |
| [`PROTOCOL.md`](PROTOCOL.md) | The wire protocol, version 2: one WebSocket on localhost. The contract every client follows |
| [`python/`](python/) | `pandora-glove`, the Python client, on PyPI. Pure Python |
| [`examples/`](examples/) | Short programs: a hand's joint angles, haptics on a grip, why no hands arrive, a hand placed on a tracker |

The C and C++ library is released with the app's core on
[Pandora-On-Zero/Pandora-Release](https://github.com/Pandora-On-Zero/Pandora-Release/releases).

```python
import pandora_glove

with pandora_glove.connect() as gloves:
    gloves.subscribe(hands=["right"], rate_hz=50, bones=False)
    for hand in gloves.frames():
        print(hand.angles_deg[1])    # index: MCP, PIP, DIP flexion, MCP abduction
```

The app must be running with its Protocol adapter on (Settings ▸ General ▸
Protocol). Calibrating a glove and its sensor settings happen in the app only,
so every program reading a glove gets the same hand.

## The old Python SDK

This repository was `pandora-sdk-python`, the `pandora-sdk` package, which
also read the receiver without the app and calibrated gloves itself.
`pandora-sdk` is no longer developed; its code is in this repository's
history and its `v*` tags. `pandora-glove` replaces it, and reads through the
app only.

## Branches

`main` is what was released last or is about to be. Work goes on a branch off
`main` and comes back through a pull request; its name's prefix labels it:
`feat/`, `fix/`, `docs/`, `release/` or `hotfix/`.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md). Contributions need the CLA
([CONTRIBUTING.md](CONTRIBUTING.md)).
