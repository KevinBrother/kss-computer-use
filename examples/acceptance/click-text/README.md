# click-text synthetic fixtures

Two self-owned, offline, no-submit fixtures with the same layout: a focused GUARD field on the left,
an empty TARGET field on the right, bold labels, and a random one-off word (e.g. `QRTV-4821`) shown above them.
GUARD latches the first edit: deleting a wrongly entered word does not restore `guard_clean=true`. Only a new trial resets it.
A status line reports `guard_chars / target_chars / target_match / guard_clean` so the result can be read from the screen.

- `dual-field.html` — browser version. Open it in a throwaway browser profile, e.g.
  `open -na "Google Chrome" --args --user-data-dir="$(mktemp -d)" --new-window --app="file://$PWD/dual-field.html"` (from this directory; use a private, disposable profile).
  Reload to get a new word.
- `DualField.swift` — native AppKit version (two `NSTextField`).
  From this directory: `build=$(mktemp -d) && swiftc -O DualField.swift -o "$build/DualField"`; run `"$build/DualField"`.
  `kill -USR1 <pid>` resets (new word, clears fields, focuses GUARD); `kill -TERM <pid>` quits. Signal only the fixture you started. Neither fixture writes field contents to disk.

The fixtures do not know about any tool; the operator sees the screenshot, finds the TARGET box and the word,
clicks the target, and types the word. Success means the entire word (including its first character) is visible in TARGET, GUARD is empty, and the final on-screen indicators read `target_match=true` and `guard_clean=true`.

## Compare two steps with one batch (macOS)

Use **one release binary**, one visual model/route, the same frame bounds, a dedicated unlocked primary display and only the above fixtures. Enable `RPA_COMPUTER_SYNTHETIC_CLICK_TEXT=1` in the **test MCP process**, not system-wide. Require `click_text` in `computer_open.batch_recipes`. A missing marker means stop: do not substitute another host or infer support from `batch` alone. Do not take a desktop that somebody else is using.

For each app run **A B B A**. Reset *outside* the measured interval; the first real observation must show GUARD focused and both fields empty. Run A: use that image to click TARGET; in a separate model turn, verify the new focus from the returned image before issuing native text. Run B: use that initial image for exactly one batch of left click then native text. Do not prime focus in B, replace the first image with a script-selected target, or send Return in either arm. Only the shown fixture word may be used. Keep every failed/stale/obscured trial. If another application takes focus, stop without retrying text. Close only your own fixture/session.

Record per trial: backend/build SHA, app and arm, valid start, full match, GUARD untouched, number of actual action decisions, step calls, explicit observes, images (including the first), RPC duration, and elapsed time from initial frame delivery to delivery of final evidence. Keep final interpretation and setup separate. No screenshots or field contents in the published report. A mock return marked `dispatched` is not a successful GUI test.

For a **protocol-only** control from the repo root:

~~~sh
cargo build --release --locked --bin kss-computer-use
python3 -B scripts/benchmark_click_text.py
~~~

It starts a mock host, measures two steps versus one with the same synthetic payload, and reports step-time and frame counts. It neither runs a model nor exercises UI focus, so it cannot establish end-to-end speed or text correctness.
