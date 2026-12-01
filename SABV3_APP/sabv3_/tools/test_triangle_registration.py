"""TriWave effect registration and fixed wire-layout contracts."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]

class TriangleRegistrationTests(unittest.TestCase):
    def test_appended_effect_registration_and_control_layout(self):
        header=(ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text(encoding='utf-8')
        manager=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text(encoding='utf-8')
        catalogue=(ROOT/'Core/Src/sab_intercom.c').read_text(encoding='utf-8')
        build=(ROOT/'makefile.defs').read_text(encoding='utf-8')
        effect=(ROOT/'SAB_effects/Src/SAB_triangle.c').read_text(encoding='utf-8')
        self.assertRegex(header,r'VIOLIN\s*,\s*TRIANGLE\s*[,}]')
        self.assertIn('strcmp(fx_name_char, "TriWave")',manager)
        self.assertIn('case TRIANGLE:',manager)
        self.assertIn('sizeof(SAB_triangle_tst)',manager)
        self.assertIn('SAB_triangle_process',manager)
        self.assertRegex(catalogue,r'\.name\s*=\s*"TriWave"\s*,\s*\.color\s*=\s*\{\s*80\s*,\s*180\s*,\s*255')
        self.assertIn('SAB_triangle.o',build)
        slots=[int(i) for i in re.findall(r'intercom_parameters_aun\[(\d+)\]',effect)]
        self.assertIn('"VOL", PARAM_TYPE_POT, 200',effect)
        self.assertIn('NUM_OF_MAX_PARAMS',effect)

if __name__=='__main__': unittest.main(verbosity=2)
