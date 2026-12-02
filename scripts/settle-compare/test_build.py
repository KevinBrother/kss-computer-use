"""Offline checks: no host, OS input, screenshot or model."""
import unittest


class BuildTests(unittest.TestCase):
    def test_changes_only_delay_and_rejects_drift(self):
        from build import early_source
        literal = b'pub const SETTLE_DELAY: Duration = Duration::from_millis(300);'
        source = b'// 300\n' + literal + b'\npub const ALSO: u32 = 300;\n'
        self.assertEqual(early_source(source), source.replace(b'millis(300)', b'millis(0)'))
        for invalid in [source + literal, b'// retired: ' + literal,
                        source.replace(b'millis(300)', b'millis(400)')]:
            with self.assertRaises(ValueError):
                early_source(invalid)
