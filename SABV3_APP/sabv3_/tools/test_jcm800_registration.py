"""JCM800 registration contracts. Audio behavior is tested separately in real C."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Jcm800RegistrationTests(unittest.TestCase):
    def test_catalogue_manager_and_build(self):
        header = (ROOT / 'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        manager = (ROOT / 'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalogue = (ROOT / 'Core/Src/sab_intercom.c').read_text()
        defs = (ROOT / 'makefile.defs').read_text()
        self.assertRegex(header, r'TS808\s*,\s*NOISEGATE\s*,\s*JCM800\s*[,}]')
        self.assertIn('#include "SAB_jcm800.h"', header)
        self.assertRegex(manager, r'case JCM800:\s*return \(uint32_t\)sizeof\(SAB_jcm800_tst\)')
        self.assertRegex(manager, r'strcmp\(fx_name_char, "JCM800"\) == 0\)\s*\{\s*return JCM800;')
        self.assertRegex(manager, r'case JCM800:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_jcm800_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for op in ('init', 'process', 'delete'):
            self.assertIn('SAB_jcm800_' + op, manager)
        self.assertEqual(len(re.findall(r'\.name\s*=\s*"JCM800"', catalogue)), 1)
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_jcm800.o,$(OBJS)),)', defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_jcm800.o'), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
