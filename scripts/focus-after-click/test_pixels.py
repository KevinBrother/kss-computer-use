"""Synthetic classifier checks only; never import Quartz or run OCR/input."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

try:
    import numpy
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest('optional NumPy/Pillow not installed') from exc


class Rejected(RuntimeError):
    pass


def need(value, reason):
    if not value:
        raise Rejected(reason)


# Isolate the actual pixel classifier from its macOS guard module. Do not
# replace the shared live_pixels module in sys.modules during test discovery.
def load_classifier():
    shim = ModuleType('live_guard')
    shim.need = need
    shim.Stop = Rejected
    spec = importlib.util.spec_from_file_location(
        'isolated_fixture_pixels', Path(__file__).with_name('live_pixels.py'))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, live_guard=shim):
        spec.loader.exec_module(module)
    return module


class PixelEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pixels = load_classifier()

    def fixture(self, target=(0, 169, 184), app='AppKit'):
        im = Image.new('RGB', (900, 350), 'white')
        im.paste((145, 53, 186), (213, 220, 247, 254))
        left=653 if app=='AppKit' else 641  # marker center spacing 440 vs 428
        im.paste(target, (left, 220, left+34, 254))
        im.paste((255, 243, 176), (30, 40, 330, 92))
        im.paste((235, 129, 46), (30, 320, 48, 338))
        for i in range(1, 12):
            rgb = (50, 183, 78) if i in (1, 3, 7, 9, 10) else (84, 88, 98)
            im.paste(rgb, (30 + i*24, 320, 48 + i*24, 338))
        return im

    def test_intact_markers_produce_both_positions(self):
        with patch.object(self.pixels, 'read_word', return_value='HKMT-2345'):
            state, positions, _ = self.pixels.inspect(self.fixture(), 'AppKit', False, {})
        self.assertEqual(set(positions), {'guard', 'target'})
        self.assertEqual(state['focus'], 'GUARD')

    def assert_refused_before_ocr(self, im):
        with patch.object(self.pixels, 'read_word') as ocr:
            with self.assertRaisesRegex(Rejected, '^target_missing$'):
                self.pixels.inspect(im, 'AppKit', False, {})
            ocr.assert_not_called()

    def test_system_display_p3_encoding_decodes_the_same_complete_frame(self):
        from PIL import ImageCms
        profiles = Path('/System/Library/ColorSync/Profiles')
        if not all((profiles/n).is_file() for n in ('sRGB Profile.icc', 'Display P3.icc')):
            self.skipTest('Apple profile comparison requires system ICC files')
        im = ImageCms.profileToProfile(self.fixture(), str(profiles/'sRGB Profile.icc'),
                                     str(profiles/'Display P3.icc'))
        entry = {}
        with patch.object(self.pixels, 'read_word', return_value='HKMT-2345') as ocr:
            decoded = self.pixels.inspect(im, 'AppKit', False, entry)
            self.assertEqual(decoded, self.pixels.inspect(self.fixture(), 'AppKit', False, {}))
            self.assertEqual(ocr.call_count, 2)
        self.assertEqual(entry['palette_mode'], 'display_p3')

    def test_active_profile_palette_recomputes_from_pinned_offline_icc(self):
        from hashlib import sha256
        from PIL import ImageCms
        src = Path('/System/Library/ColorSync/Profiles/sRGB Profile.icc')
        dst_hash = '719166eee047bbb8b6a834984aaa6e254ecaba8dc2575d9f2951ede1b560e76b'
        installs = Path('/Library/ColorSync/Profiles/Displays')
        dst = next((p for p in installs.glob('*.icc') if sha256(p.read_bytes()).hexdigest()==dst_hash), None)
        if not (src.is_file() and dst):
            self.skipTest('Pinned offline display ICC pair not installed')
        self.assertEqual(sha256(src.read_bytes()).hexdigest(),
                         '2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e')
        im = ImageCms.profileToProfile(self.fixture(app='Chrome'), str(src), str(dst))
        self.assertEqual(im.getpixel((643, 222)), (28, 158, 173))
        entry = {}
        with patch.object(self.pixels, 'read_word', return_value='HKMT-2345'):
            observed = self.pixels.inspect(im, 'Chrome', False, entry)
            self.assertEqual(observed, self.pixels.inspect(self.fixture(app='Chrome'), 'Chrome', False, {}))
        self.assertEqual(entry['palette_mode'], 'display_icc_719166ee')
        mode = self.pixels.PALETTES[entry['palette_mode']]
        for key,xy in dict(guard=(215,222),target=(643,222),anchor=(32,322),
                           on=(56,322),off=(80,322),label=(32,42)).items():
            self.assertEqual(mode[key], im.getpixel(xy))

    def test_color_between_srgb_and_display_modes_not_accepted_by_either(self):
        self.assert_refused_before_ocr(self.fixture(target=(14,164,178)))

    def test_mixed_target_and_status_templates_cannot_be_combined(self):
        im = self.fixture(target=(75, 166, 182))  # status-true is sRGB only
        entry = {}
        with patch.object(self.pixels, 'read_word') as ocr:
            with self.assertRaises(Rejected):
                self.pixels.inspect(im, 'AppKit', False, entry)
            ocr.assert_not_called()
        self.assertEqual(entry['expected_target_patch_rgb'], [75, 166, 182])
        self.assertNotIn('palette_mode', entry)

    def test_ambiguous_two_plausible_complete_interpretations_rejected(self):
        im = self.fixture()
        # Two independently valid GUARD/TARGET pairs, same known long baseline.
        im.paste((166, 53, 186), (213, 220, 247, 254))
        im.paste((113, 59, 180), (293, 220, 327, 254))
        im.paste((75, 166, 182), (733, 220, 767, 254))
        for i in (1, 3, 7, 9, 10):
            im.paste((71, 181, 85), (30+i*24, 320, 48+i*24, 338))
        with patch.object(self.pixels, 'read_word') as ocr:
            with self.assertRaisesRegex(Rejected, '^ambiguous_palette_mode$'):
                self.pixels.inspect(im, 'AppKit', False, {})
            ocr.assert_not_called()

    def quantized(self, app, scale, phase, defect=None):
        # Nominal source rectangle edges independently round to the raster; +/-1
        # pixel erosion models anti-aliased edges not belonging to the color mask.
        src = self.fixture(app=app)
        out = Image.new('RGB', src.size, 'white')
        left = 653 if app=='AppKit' else 641
        boxes = [(30,40,330,92),(213,220,247,254),(left,220,left+34,254)]
        boxes += [(30+24*i,320,48+24*i,338) for i in range(12)]
        for index,(l,t,r,b) in enumerate(boxes):
            color=src.getpixel((l+2,t+2))
            if defect=='missing_last' and index==14: continue
            if defect=='pitch' and index>=4: l+=index-3; r+=index-3
            if defect=='tiny_last' and index==14: l+=6; r-=6; t+=6; b-=6
            if defect=='merged' and index==9: r+=8
            edges = [round(phase+scale*v) for v in (l,t,r,b)]
            erode = int(index!=0)
            out.paste(color,(edges[0]+erode,edges[1]+erode,edges[2]-erode,edges[3]-erode))
        return out

    def test_quantized_rasters_decode_from_first_to_last_without_drift(self):
        for app in ('Chrome','AppKit'):
            for scale,phase in ((1,0),(.93,.2),(.95,.7),(.96,.45)):
                with self.subTest(app=app,scale=scale,phase=phase):
                    with patch.object(self.pixels,'read_word',return_value='HKMT-2345'):
                        expected=self.pixels.inspect(self.fixture(app=app),app,False,{})[0]
                        actual=self.pixels.inspect(self.quantized(app,scale,phase),app,False,{})[0]
                    self.assertEqual(actual,expected)

    def test_quantized_raster_stops_on_wrong_pitch_missing_merged_or_tiny_chip(self):
        for defect in ('pitch','missing_last','merged','tiny_last'):
            with self.subTest(defect=defect), patch.object(self.pixels,'read_word') as ocr:
                with self.assertRaises(Rejected):
                    self.pixels.inspect(self.quantized('AppKit',.96,.45,defect),'AppKit',False,{})
                ocr.assert_not_called()

    def test_center_pixels_alone_do_not_make_a_square_status_chip(self):
        im=self.fixture()
        im.paste('white',(294,320,312,338))
        im.paste((84,88,98),(300,326,305,331))  # original center-only sampler would accept
        with patch.object(self.pixels,'read_word') as ocr:
            with self.assertRaises(Rejected): self.pixels.inspect(im,'AppKit',False,{})
            ocr.assert_not_called()

    def test_chrome_anchor_ignores_focus_border_outside_state_row_even_if_wrapped(self):
        for dy in (0,22,44):
            with self.subTest(dy=dy):
                im=Image.new('RGB',(900,410),'white'); src=self.fixture(app='Chrome')
                im.paste(src); im.paste('white',(30,320,312,338))
                im.paste(src.crop((30,320,312,338)),(30,320+dy))
                im.putpixel((645,192),(235,129,46))  # focused TARGET border near-match
                entry={}
                with patch.object(self.pixels,'read_word',return_value='HKMT-2345'):
                    self.pixels.inspect(im,'Chrome',False,entry)
                self.assertEqual(entry['status_checked'],11)

    def test_chrome_anchor_rejects_second_candidate_in_state_band_and_missing_last(self):
        for defect in ('other_anchor','missing_tail','only_outside_band'):
            im=self.fixture(app='Chrome'); orange=(235,129,46)
            if defect=='other_anchor': im.paste(orange,(30,297,48,315))
            if defect=='only_outside_band':
                im.paste('white',(30,320,48,338)); im.paste(orange,(30,160,48,178))
            if defect=='missing_tail': im.paste('white',(294,320,312,338))
            with self.subTest(defect=defect), patch.object(self.pixels,'read_word') as read:
                with self.assertRaises(Rejected): self.pixels.inspect(im,'Chrome',False,{})
                read.assert_not_called()

    def test_chrome_challenge_excludes_other_window_rows_without_widening_color(self):
        im=self.fixture(app='Chrome')
        # Independent same-color decoration outside the owned token strip.
        im.paste((255,243,176),(400,100,870,130))
        im.paste((255,243,176),(45,190,125,200))
        with patch.object(self.pixels,'read_word',return_value='HKMT-2345') as read:
            self.pixels.inspect(im,'Chrome',False,{})
            read.assert_called_once_with(im,(30,40,330,92))

    def test_chrome_two_adjacent_candidates_inside_token_strip_are_not_one_label(self):
        im=self.fixture(app='Chrome')
        im.paste('white',(30,40,330,92))
        im.paste((255,243,176),(30,40,170,92))
        im.paste((255,243,176),(176,40,316,92))
        with patch.object(self.pixels,'read_word') as read:
            with self.assertRaises(Rejected): self.pixels.inspect(im,'Chrome',False,{})
            read.assert_not_called()

    def test_chrome_challenge_outside_strip_is_never_used_as_fallback(self):
        im=self.fixture(app='Chrome')
        im.paste('white',(30,40,330,92))
        im.paste((255,243,176),(30,158,330,210))
        with patch.object(self.pixels,'read_word') as read:
            with self.assertRaises(Rejected): self.pixels.inspect(im,'Chrome',False,{})
            read.assert_not_called()

    def test_wrong_target_color_in_correct_location_is_not_a_target(self):
        self.assert_refused_before_ocr(self.fixture(target=(250, 0, 250)))

    def test_crop_which_keeps_guard_but_omits_target_is_rejected(self):
        self.assert_refused_before_ocr(self.fixture().crop((0, 0, 550, 350)))
