"""No desktop calls: load geometry helpers against a placeholder Quartz binding."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def geometry_helpers():
    spec = importlib.util.spec_from_file_location('fixture_window_geometry', Path(__file__).with_name('live_guard.py'))
    mod = importlib.util.module_from_spec(spec)
    fake = SimpleNamespace(P=Mock(), cg=object())
    with patch.dict(sys.modules, mac_fixture_guard=fake), patch.object(sys, 'path', list(sys.path)):
        spec.loader.exec_module(mod)
    return mod


class WindowGeometryTests(unittest.TestCase):
    def test_owned_window_must_be_fully_visible_on_primary(self):
        mod = geometry_helpers()
        screen = (0, 0, 1920, 1080)
        self.assertEqual(mod.full_primary((12, 46, 1164, 766), screen), (12, 46, 1164, 766))
        for box, reason in [((-1920, 0, 0, 1080), 'not_primary'),
                            ((-80, 46, 1072, 766), 'partly_off_primary'),
                            ((12, 440, 1164, 1160), 'partly_off_primary')]:
            with self.subTest(box=box), self.assertRaisesRegex(mod.Stop, '^' + reason + '$'):
                mod.full_primary(box, screen)

    def test_position_is_centered_and_small_screens_refuse(self):
        mod = geometry_helpers()
        self.assertEqual(mod.chrome_position((0, 0, 1920, 1080)),
                         ['--window-size=1152,720', '--window-position=384,180'])
        with self.assertRaisesRegex(mod.Stop, 'primary_too_small'):
            mod.chrome_position((0, 0, 1024, 768))
