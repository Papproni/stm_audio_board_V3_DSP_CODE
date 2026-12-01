"""The advertised FX catalogue must match the effect library's own RGB values."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EffectCatalogColorsTest(unittest.TestCase):
    def test_catalog_colors_match_effect_library(self):
        library = {}
        for path in (ROOT / 'SAB_effects/Src').glob('SAB_*.c'):
            text = path.read_text(encoding='utf-8')
            name = re.search(r'strcpy\(self->intercom_fx_data\.name,\s*"([^"]+)"\)', text)
            if not name:
                continue
            channels = dict((int(i), int(value)) for i, value in re.findall(
                r'self->intercom_fx_data\.color\[([012])\]\s*=\s*(\d+)\s*;', text))
            self.assertEqual(set(channels), {0, 1, 2}, f'incomplete RGB in {path.name}')
            self.assertNotIn(name[1], library, f'duplicate library name {name[1]}')
            library[name[1]] = tuple(channels[i] for i in range(3))

        source = (ROOT / 'Core/Src/sab_intercom.c').read_text(encoding='utf-8')
        block = re.search(r'\bDEFINE_FX_DATA\(\s*\n(.*?)\n\);', source, re.S)
        self.assertIsNotNone(block, 'missing advertised effects catalogue')
        entries = re.findall(r'\.name\s*=\s*"([^"]+)"\s*,\s*\.color\s*=\s*\{\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\}', block[1])
        self.assertTrue(entries, 'no catalogue entries parsed')
        self.assertEqual(len(entries), block[1].count('.name'), 'unparsed catalogue entry')
        self.assertEqual(len(entries), len({name for name, *_ in entries}), 'duplicate catalogue name')
        for name, *rgb in entries:
            with self.subTest(effect=name):
                self.assertIn(name, library, 'catalogue effect missing from library')
                self.assertEqual(tuple(map(int, rgb)), library[name],
                                 f'{name}: catalogue must use the library RGB')


if __name__ == '__main__':
    unittest.main()
