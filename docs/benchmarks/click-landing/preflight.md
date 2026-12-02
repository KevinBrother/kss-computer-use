# Native click landing: preflight ledger

- The original connected MCP reported macOS/aarch64, available, release (debug assertions off), primary-only. For a matched transport, its owner temporarily released that connection. Both scored arms use direct stdio, one verified release process per arm. Only the dedicated local kiosk and its temporary profile are used. No screenshots were persisted.
- [First attempt](baseline.json): ownership changed between initial observe request and receipt. No frame classified and no input issued. Session closed/released.
- A fresh, observation-free guard diagnostic sampled ownership 20 times at roughly 250 ms intervals; the isolated foreground remained owned in that diagnostic. [Second attempt](baseline-scored.json): first frame lacked the A marker; stopped before any move or click. Session closed/released. Its filename is historical: **this is not a scored trial**.
- Read-only pixel calibration: an initial probe selected a text block instead of an image and stopped (no input, session closed). A fresh read-only probe selected the PNG by type. It saw the fixture and revealed that a broad blue mask could pick up unrelated blue pixels. Independent swatches in the 1365×768 image: A = (23,69,187), B = (179,49,123). The locked classifier uses ±18 per channel, panel aspect/fill + paired spacing, striped identity keys, black/white patches for all six binary counters, and a hover-band check. Startup now allows a fixed 1.5 s for the kiosk to paint, before the timed input. The four synthetic pixel tests include an outlying nonfixture blue pixel, missing key and ambiguous bit.
- [Scored baseline](baseline-r3.json) is a fresh run, not part of a resumed click stream; the two prechecks submitted zero inputs and did not enter its denominator. Complete scored runs use these source SHA-256s:

| Component | SHA-256 |
|---|---|
| Collector | `86721cc70cb1fd35d32007bd32e75c7d45f27ecfcabb1e74e41d96d435f2d745` |
| Pixel analyzer | `75445107272395d3ef80da1076ce383611c2528964470ca3b83bc26372ca040d` |
| HTML fixture | `fb2cadd33067637c504f01385ec4f4986def7453a8e3f50017488ddc85f5b17a` |
| Reused owner/geometry guard | `0f0ce54737671e0c3494285edc41674c174584e5f1801c725db7bf00eae6df82` |
| Reused stdio host | `7f3ac7b68b65f5a79e0bf7a854ffee8d701573ef1ce661e6981a147292799a83` |

The archived collector version is git commit `467aab2fddde`. Later code conservatively stops on partial, split or extra triplets and no longer labels a target-only partial result as a wrong pad. This does not change any scored row: each observed delta was a full triplet on one pad only. The archived JSON keeps the observed counters unchanged; run `python3 -B scripts/click-landing-report/report.py docs/benchmarks/click-landing/*.json` to recompute independently.
