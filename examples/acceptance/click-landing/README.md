# Native single-click landing

Use an unlocked, disposable macOS primary display. The test operator must own the foreground. No user tabs, accounts or business windows: the collector starts an offline fixture in a separate temporary Chrome profile and exits it on cleanup. Do not use a debug host, remote browser API, DOM readback, or images written to disk. The operator coordinating the normal MCP connection must release its lease before either stdio arm starts; never kill a competing lock holder.

## What is measured

The blue A and magenta B buttons independently display cumulative trusted left-button **mousedown, mouseup and click** counts. Each row also displays six black/white bits (least significant first). The narrow band under the hovered button turns white. The collector identifies both panels and their striped key on every returned PNG, decodes each set of bits, and rejects ambiguous colors or geometry. There are no fixture API calls, reloads, event injection from JavaScript, or target pre-clicks. No counter can reach 64 in the bounded plan.

For each crossing, observe → move to **source** → verify pixel hover, unchanged counters and physical pointer → click the **other** side from the latest image → compare both panels’ counters. Targets are located again on each fresh image. A → A and B → B at the end are positive controls, not cross-target evidence. A move’s receipt and position are kept separately from its scored click. The hash, row disposition, both coordinate spaces, RPC/verification times and clean-close result are saved, not the photos or protocol IDs. Physical pointer coordinates after a click are diagnostic only: event-counter changes determine landing.

## Run

Python needs Pillow and NumPy; Chrome must already be installed. Run from the repository root. Pin the SHA independently for **each authorized binary**, and choose a new output name; existing output files are never resumed. Use the exact same collector, fixture, sizes and transport for both arms.

~~~sh
python3 -B scripts/click-landing/test_pixels.py
python3 -B scripts/click-landing/collect.py --live --arm baseline \
  --binary target/release/kss-computer-use --sha256 "$BASELINE_SHA" \
  --output docs/benchmarks/click-landing/baseline.json
~~~

Use the isolated candidate binary, its own SHA, `--arm candidate` and a different output file for the other arm. Stop after authority loss, ambiguous/unavailable frames, partial or unknown dispatch, no counter evidence, or failed cleanup; preserve that run. Never reissue a scored click as recovery. A known, fully evidenced wrong-side event is a measured failure; the next planned trial starts with its own fresh observation and independent source move.
