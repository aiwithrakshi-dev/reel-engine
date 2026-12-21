"""Tests for the asset resolver in engine/assets.py: how a theme's files are found (from the library's asset_index.csv or, without
one, from its folders), which icon or image the n-th one is, the tint, and what the 'icon:ai/3' style references give back.

Run from the repo root:
    python3 -m unittest discover -s tests -v

They need numpy and Pillow. Each test builds a small library of 8 x 8 px PNGs in a temporary folder and points assets.LIB at it, so
the real library (work/assets, synced from Drive) is never touched and nothing is downloaded. Turning an SVG icon into a PNG needs
cairosvg or rsvg-convert, which not every machine has, so both are stubbed.
"""
import csv, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np
from PIL import Image
import assets


class LibraryCase(unittest.TestCase):
    """Gives each test an empty library folder (self.lib) and clears the module's caches around it."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.lib = self.tmp.name
        self._lib = assets.LIB; assets.LIB = self.lib
        assets.rows.cache_clear(); assets.icon.cache_clear()

    def tearDown(self):
        assets.LIB = self._lib
        assets.rows.cache_clear(); assets.icon.cache_clear()
        self.tmp.cleanup()

    def png(self, rel, rgba=(255, 0, 0, 255), size=(8, 8)):
        path = os.path.join(self.lib, *rel.split('/')); os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new('RGBA', size, rgba).save(path)
        return path

    def index(self, rows):
        with open(os.path.join(self.lib, 'asset_index.csv'), 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=['type', 'theme', 'file']); w.writeheader(); w.writerows(rows)
        assets.rows.cache_clear()


class Rows(LibraryCase):
    def test_a_library_without_an_index_has_no_rows_and_holds_nothing(self):
        self.assertEqual(assets.rows(), [])
        self.assertEqual(assets.available(), {})

    def test_rows_are_the_lines_of_the_index_as_dicts(self):
        self.index([{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}])
        self.assertEqual(assets.rows(), [{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}])

    def test_available_counts_the_files_of_each_type_and_theme(self):
        self.index([{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}, {'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/b.png'},
                    {'type': 'icon', 'theme': 'money', 'file': 'icons/money/a.png'}, {'type': 'vector', 'theme': 'tech-bg', 'file': 'vectors/tech-bg/a.jpg'}])
        self.assertEqual(assets.available(), {'icon': {'ai': 2, 'money': 1}, 'vector': {'tech-bg': 1}})


class Files(LibraryCase):
    def test_without_an_index_it_lists_the_theme_folder_sorted(self):
        b, a, c = self.png('icons/ai/b.png'), self.png('icons/ai/a.png'), self.png('icons/ai/c.png')
        self.png('icons/money/z.png')
        self.assertEqual(assets.files('icon', 'ai'), [a, b, c])

    def test_the_folder_is_named_after_the_kind_with_an_s(self):
        v = self.png('vectors/tech-bg/a.png'); self.png('photos/tech-bg/a.png')
        self.assertEqual(assets.files('vector', 'tech-bg'), [v])

    def test_an_unknown_theme_has_no_files(self):
        self.assertEqual(assets.files('icon', 'nothing'), [])

    def test_with_an_index_it_lists_the_rows_of_that_type_and_theme_in_index_order(self):
        self.png('icons/ai/a.png'); self.png('icons/ai/b.png'); self.png('icons/ai/c.png')
        self.index([{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/c.png'}, {'type': 'icon', 'theme': 'money', 'file': 'icons/money/m.png'},
                    {'type': 'photo', 'theme': 'ai', 'file': 'photos/ai/p.png'}, {'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}])
        self.assertEqual(assets.files('icon', 'ai'), [os.path.join(self.lib, 'icons/ai/c.png'), os.path.join(self.lib, 'icons/ai/a.png')])

    def test_the_index_wins_over_what_is_in_the_folder(self):
        self.png('icons/ai/a.png'); self.png('icons/ai/not_in_the_index.png')
        self.index([{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}])
        self.assertEqual(assets.files('icon', 'ai'), [os.path.join(self.lib, 'icons/ai/a.png')])

    def test_a_theme_missing_from_the_index_falls_back_to_its_folder(self):
        p = self.png('icons/social/s.png')
        self.index([{'type': 'icon', 'theme': 'ai', 'file': 'icons/ai/a.png'}])
        self.assertEqual(assets.files('icon', 'social'), [p])


class Icon(LibraryCase):
    def test_a_theme_without_icons_raises_and_says_how_to_pull_the_library(self):
        with self.assertRaises(FileNotFoundError) as cm: assets.icon('ai')
        self.assertIn('no icons for theme "ai"', str(cm.exception)); self.assertIn('magnific_library.py pull', str(cm.exception))

    def test_it_is_an_rgba_uint8_square_of_the_asked_size_128_by_default(self):
        self.png('icons/ai/a.png')
        im = assets.icon('ai')
        self.assertEqual((im.shape, im.dtype), ((128, 128, 4), np.uint8))
        self.assertEqual(assets.icon('ai', 0, 50).shape, (50, 50, 4))

    def test_the_picture_is_the_icon_resized(self):
        self.png('icons/ai/a.png', (10, 200, 30, 255))
        im = assets.icon('ai', 0, 32)
        self.assertEqual(tuple(im[16, 16]), (10, 200, 30, 255))

    def test_n_is_the_position_in_the_sorted_icons_and_wraps_round(self):
        for name, rgb in (('a', (255, 0, 0)), ('b', (0, 255, 0)), ('c', (0, 0, 255))): self.png(f'icons/ai/{name}.png', rgb + (255,))
        centre = lambda n: tuple(assets.icon('ai', n, 16)[8, 8, :3])
        self.assertEqual([centre(n) for n in range(3)], [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        self.assertEqual([centre(n) for n in (3, 4, 5, 7)], [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 255, 0)])

    def test_the_tint_recolours_the_icon_and_keeps_its_alpha(self):
        self.png('icons/ai/a.png', (255, 0, 0, 128))
        plain, tinted = assets.icon('ai', 0, 16), assets.icon('ai', 0, 16, '#00FF80')
        self.assertEqual(tuple(plain[8, 8]), (255, 0, 0, 128))
        self.assertEqual(tuple(tinted[8, 8]), (0, 255, 128, 128))
        self.assertTrue(np.array_equal(plain[..., 3], tinted[..., 3]))

    def test_the_tint_does_not_need_the_hash(self):
        self.png('icons/ai/a.png')
        self.assertEqual(tuple(assets.icon('ai', 0, 16, '102030')[8, 8, :3]), (16, 32, 48))

    def test_tinting_one_call_does_not_change_the_untinted_icon(self):
        self.png('icons/ai/a.png', (255, 0, 0, 255))
        assets.icon('ai', 0, 16, '#FFFFFF')
        self.assertEqual(tuple(assets.icon('ai', 0, 16)[8, 8]), (255, 0, 0, 255))


class SvgIcon(LibraryCase):
    """icon() on an SVG: converted once to a PNG under icons_png512/. cairosvg and rsvg-convert are both stubbed, so neither
    is needed to run these."""
    def svg(self):
        path = os.path.join(self.lib, 'icons', 'ai', 'a.svg'); os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh: fh.write('<svg xmlns="http://www.w3.org/2000/svg"/>')
        return path

    def converter(self):
        """A stand-in cairosvg module whose svg2png writes a blue PNG where it is asked to."""
        fake = mock.Mock()
        fake.svg2png.side_effect = lambda url, write_to, **kw: Image.new('RGBA', (8, 8), (0, 0, 255, 255)).save(write_to)
        return fake

    def test_it_is_converted_into_icons_png512_next_to_the_icons(self):
        src, fake = self.svg(), self.converter()
        with mock.patch.dict(sys.modules, {'cairosvg': fake}):
            a = assets.icon('ai', 0, size=4)
        self.assertEqual(tuple(a[0, 0]), (0, 0, 255, 255))
        png = os.path.join(self.lib, 'icons_png512', 'ai', 'a.png')
        fake.svg2png.assert_called_once_with(url=src, write_to=png, output_width=512, output_height=512)
        self.assertTrue(os.path.exists(png))

    def test_an_icon_that_was_converted_before_is_not_converted_again(self):
        self.svg(); fake = self.converter()
        with mock.patch.dict(sys.modules, {'cairosvg': fake}):
            assets.icon('ai', 0, size=4)
            assets.icon('ai', 0, size=6)
        self.assertEqual(fake.svg2png.call_count, 1)

    def test_when_neither_converter_works_the_error_says_what_to_install(self):
        self.svg()
        with mock.patch.dict(sys.modules, {'cairosvg': None}), mock.patch.object(assets.os, 'system', return_value=127) as run, \
                self.assertRaises(FileNotFoundError) as cm:
            assets.icon('ai', 0)
        self.assertIn('rsvg-convert', run.call_args.args[0])
        self.assertIn('pip install cairosvg', str(cm.exception))


class Image_(LibraryCase):
    def test_it_is_a_float32_rgb_array_in_the_range_0_to_255(self):
        self.png('vectors/tech-bg/a.png', (10, 20, 30, 255), size=(12, 6))
        im = assets.image('vectors/tech-bg')
        self.assertEqual((im.shape, im.dtype), ((6, 12, 3), np.float32))
        self.assertEqual(tuple(im[0, 0]), (10.0, 20.0, 30.0))

    def test_the_reference_names_the_folder_with_its_s_and_the_theme(self):
        self.png('vectors/tech-bg/a.png', (1, 2, 3, 255)); self.png('photos/tech-bg/a.png', (9, 9, 9, 255))
        self.assertEqual(tuple(assets.image('vectors/tech-bg')[0, 0]), (1.0, 2.0, 3.0))
        self.assertEqual(tuple(assets.image('photo/tech-bg')[0, 0]), (9.0, 9.0, 9.0))      # a singular kind works too

    def test_n_wraps_round_the_pictures_and_only_jpg_and_png_count(self):
        self.png('vectors/t/a.png', (1, 0, 0, 255)); self.png('vectors/t/b.png', (2, 0, 0, 255))
        for name, text in (('a_notes.txt', 'not a picture'), ('c.svg', '<svg/>')):   # closed again: an open handle is a ResourceWarning
            with open(os.path.join(self.lib, 'vectors', 't', name), 'w') as f: f.write(text)
        first = lambda n: float(assets.image('vectors/t', n)[0, 0, 0])
        self.assertEqual([first(n) for n in range(5)], [1.0, 2.0, 1.0, 2.0, 1.0])

    def test_jpg_and_jpeg_are_read_too_whatever_the_case(self):
        folder = os.path.join(self.lib, 'vectors', 't'); os.makedirs(folder)
        Image.new('RGB', (4, 3), (200, 100, 50)).save(os.path.join(folder, 'a.JPG'))
        Image.new('RGB', (5, 3), (200, 100, 50)).save(os.path.join(folder, 'b.jpeg'), format='JPEG')
        self.assertEqual(assets.image('vectors/t', 0).shape, (3, 4, 3))
        self.assertEqual(assets.image('vectors/t', 1).shape, (3, 5, 3))

    def test_no_pictures_raises_and_names_the_reference(self):
        with self.assertRaises(FileNotFoundError) as cm: assets.image('vectors/nothing')
        self.assertIn('vectors/nothing', str(cm.exception))


class Pick(LibraryCase):
    def test_an_icon_reference_gives_the_icon_at_96_px_by_default(self):
        self.png('icons/ai/a.png'); self.png('icons/ai/b.png', (0, 255, 0, 255))
        self.assertEqual(assets.pick('icon:ai/1').shape, (96, 96, 4))
        self.assertEqual(tuple(assets.pick('icon:ai/1')[48, 48]), (0, 255, 0, 255))

    def test_size_and_tint_go_through_to_the_icon(self):
        self.png('icons/ai/a.png')
        im = assets.pick('icon:ai/0', size=20, tint='#0000FF')
        self.assertEqual(im.shape, (20, 20, 4)); self.assertEqual(tuple(im[10, 10]), (0, 0, 255, 255))

    def test_a_missing_number_means_the_first_one(self):
        self.png('icons/ai/a.png', (255, 0, 0, 255)); self.png('icons/ai/b.png', (0, 255, 0, 255))
        self.assertEqual(tuple(assets.pick('icon:ai')[48, 48, :3]), (255, 0, 0))

    def test_another_kind_gives_the_file_path_and_n_wraps(self):
        a, b = self.png('vectors/tech-bg/a.png'), self.png('vectors/tech-bg/b.png')
        self.assertEqual([assets.pick(f'vector:tech-bg/{n}') for n in range(4)], [a, b, a, b])
        self.assertEqual(assets.pick('vector:tech-bg'), a)

    def test_the_path_comes_from_the_index_when_there_is_one(self):
        self.png('photos/studio-desk/x.png')
        self.index([{'type': 'photo', 'theme': 'studio-desk', 'file': 'photos/studio-desk/x.png'}])
        self.assertEqual(assets.pick('photo:studio-desk/5'), os.path.join(self.lib, 'photos/studio-desk/x.png'))

    def test_a_theme_with_no_files_raises_like_icon_and_image_do(self):
        for ref in ('vector:nothing/0', 'photo:nothing/2'):
            with self.assertRaises(FileNotFoundError): assets.pick(ref)

    def test_a_reference_without_a_colon_is_an_error(self):
        with self.assertRaises(ValueError): assets.pick('icon-ai-3')


if __name__ == '__main__':
    unittest.main()
