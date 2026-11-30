# In-memory primary screenshot fixture

This measures **owned RGBA8 pixels → published runtime PNG reply**, not time to see a real screen. It constructs the production Rust runtime around an input-free fixture backend. It does not create a native desktop backend, open a real control session, or use an application, display, or network service at measurement time.

| In the timer | Outside the timer |
|---|---|
| One synchronous `Runtime::call("computer_observe", ...)`, zero requested wait. In the old arm the backend uses the same full-resolution PNG encoder as the old primary path; in the new arm it hands owned pixels to the runtime's raw-primary seam. Both include actual production sizing, any runtime decoding/encoding, metadata, session publication/cache and construction of the reply. | Generate/clone source into an owned buffer, construct arguments, open session, OS/native capture, native geometry-query costs, feedback overlay, JSON-RPC/base64/transport, MCP client, model or human decision, and decode/compare the reply in the test. There is no desktop action or settle loop. |

- Each arm uses identical integer-generated pixels for UI text, multi-scale grain/texture (not a photograph), and dense tabular numbers. Each uses 800×600 → 800×600 (no upscale), 1920×1080 → 1365×768 and 3024×1964 → 1183×768 (aspect-ratio-preserving Triangle downscale). Default bound 1366×768; corners have distinct colors, including partial alpha; no external fonts/assets/seeds.
- On **every observation**, not just the last one: decode the complete reply as PNG, check actual dimensions plus both metadata dimension pairs, session/surface/geometry/sequence and fresh observation ID, then compare every RGBA byte to the source or the pinned Triangle reference at the independently specified size. The reference uses the locked image library outside production dispatch; it is a semantic regression oracle, not an independently invented resampling algorithm. The per-case noncryptographic FNV digests identify buffers across arms; equality itself is a direct byte comparison, not a hash comparison.
- Default: 2 discarded warmups then 21 samples per case, one release process per arm, fixed order (small, medium, large; UI, texture, table). Raw nanoseconds and nearest-rank P50/P95 (11th and 20th sorted samples) are retained. These are warm local per-case estimates; fixed order/CPU load and thermal variation limit cross-machine and tail conclusions. Do not sum these numbers with live observe latency or describe them as an end-to-end or cross-OS speedup.

## Original run

The retained evidence lives under [docs/benchmarks/screenshot-fixture](../../docs/benchmarks/screenshot-fixture/) (the JSON contains the raw sample durations). On the original machine the frozen bundles are in `target/screenshot-fixture/before-r1` and `target/screenshot-fixture/after-r1`; run the same `measure` command against either bundle with a new output filename to avoid modifying round 1. These host-local bundles are build artifacts, not required to run from source.

## Reproduce

From the repo root on the same host, use Python 3.12+ and the Rust toolchain/dependencies for this repo. No extra Python packages. The build command snapshots the indicated Git revision (or current product source files with `working`) into a temporary directory, adds the fixture as a release example to **that snapshot only**, and freezes the executable and its provenance in the specified bundle. A working-tree bundle also retains a gzip archive of its exact buildable snapshot, including the fixture example. Stop unrelated heavy builds/measurements before measuring. `working` may not correspond to any commit; compare its source digest against the prior report, not just its HEAD.

```sh
B=scripts/screenshot-fixture/run.py
D=target/screenshot-fixture/repro-01   # choose a fresh name
python3 "$B" build --source 44de8190a28530ee47b90e03f77bc29feb984753 --arm png --bundle "$D/before"
python3 "$B" build --source working --arm raw --bundle "$D/after"
python3 "$B" measure --bundle "$D/before" --output "$D/before.json"
python3 "$B" measure --bundle "$D/after" --output "$D/after.json"
python3 "$B" compare "$D/before.json" "$D/after.json"
```

For an independent second run without rebuilding, reuse those bundles, change both output filenames, and reverse measurement order. A first result/bundle is never overwritten. The comparison checks fixture identity, toolchain, lockfile, host description, raw sample counts/percentiles and output pixel digests before printing the speedups. Building requires lockfile dependencies to be locally available or obtainable via the repo's configured registry. The raw arm fails rather than silently falling back if the new primary dispatch is not actually used. The Windows/Linux topology-provider path and compressed-PNG fallback are separate; this fixture claims neither.
