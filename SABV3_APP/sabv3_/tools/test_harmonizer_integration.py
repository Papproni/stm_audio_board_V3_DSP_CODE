"""Harmonizer registration and six-control firmware interface contract."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HarmonizerIntegrationTest(unittest.TestCase):
    def test_effect_has_the_requested_six_controls(self):
        source = ROOT / 'SAB_effects/Src/SAB_harmonizer.c'
        self.assertTrue(source.is_file(), 'missing harmonizer effect wrapper')
        text = source.read_text()
        controls = re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\],\s*"([^"]+)",\s*(PARAM_TYPE_\w+),\s*(\d+)\)', text)
        self.assertEqual([(int(i), name, kind) for i, name, kind, _ in controls[:6]], [
            (0, 'NOTE', 'PARAM_TYPE_POT'), (1, 'KEY', 'PARAM_TYPE_BTN'),
            (2, 'MIN', 'PARAM_TYPE_BTN'), (3, 'MIX', 'PARAM_TYPE_POT'),
            (4, 'VOL', 'PARAM_TYPE_POT'), (5, 'PTCH', 'PARAM_TYPE_POT')])
        self.assertEqual(len(controls), 12)
        self.assertEqual(int(controls[5][3]) * 11 // 256, 3, 'default is +3')
        self.assertIn('SAB_harmonizer_dsp_process', text)
        self.assertIn('SAB_harmonizer_dsp_configure', text)

    def test_registered_without_renumbering_existing_effects(self):
        header = (ROOT / 'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        # Later effects may be appended; HARMONIZER must still follow IMRE.
        self.assertRegex(header, r'IMRE\s*,\s*HARMONIZER\s*,?\s*\n')
        source = (ROOT / 'SAB_effects/Src/SAB_fx_manager.c').read_text()
        self.assertIn('sizeof(SAB_harmonizer_tst)', source)
        for operation in ('init', 'process', 'delete'):
            self.assertIn(f'SAB_harmonizer_{operation}', source)
        self.assertRegex(source, r'strcmp\(fx_name_char, "Harmonizr"\).*?\{\s*return HARMONIZER;')
        catalog = (ROOT / 'Core/Src/sab_intercom.c').read_text()
        self.assertIn('.name = "Harmonizr"', catalog)

    def test_core_is_linked_in_existing_generated_build(self):
        text = (ROOT / 'makefile.defs').read_text()
        self.assertIn('SAB_harmonizer.o', text)
        self.assertIn('SAB_harmonizer_dsp.o', text)


if __name__ == '__main__':
    unittest.main()
