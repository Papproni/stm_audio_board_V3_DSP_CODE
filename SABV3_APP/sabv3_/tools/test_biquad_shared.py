"""Source-contract regression for the single shared biquad implementation."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SharedBiquadTests(unittest.TestCase):
    def test_effects_delegate_coefficient_design(self):

        for name in ('lpf', 'hpf', 'bandpass', 'custom_fx', 'envelope_filter',
                     'mark2c', 'octave', 'overdrive', 'step_response', 'pitchdetector'):
            with self.subTest(effect=name):
                text = (ROOT / f'SAB_effects/Src/SAB_{name}.c').read_text()
                self.assertIn('SAB_biquad', text)
                self.assertNotRegex(text, r'\b(?:calculate_biquad_coeffs|make_peaking_coeffs|make_highshelf_coeffs)\s*\(')
                self.assertNotRegex(text, r'\b(?:sinf|cosf)\s*\(')

    def test_octave_state_reset_is_bounded_by_array_size(self):
        text = (ROOT / 'SAB_effects/Src/SAB_octave.c').read_text()
        self.assertIn('memset(self->biquad_filter_for_sub_states_af32, 0, sizeof(self->biquad_filter_for_sub_states_af32))', text)

    def test_shared_library_exists(self):
        self.assertTrue((ROOT / 'SAB_effects/Inc/SAB_biquad.h').is_file(),
                        'missing common biquad public API')
        self.assertTrue((ROOT / 'SAB_effects/Src/SAB_biquad.c').is_file(),
                        'missing common coefficient implementation')


if __name__ == '__main__':
    unittest.main()
