"""TS808 catalogue/manager/build integration and wire/control contracts."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TS808RegistrationTests(unittest.TestCase):
    def test_registration(self):
        header = (ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        manager = (ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalog = (ROOT/'Core/Src/sab_intercom.c').read_text()
        self.assertRegex(header, r'DUMBLE\s*,\s*TS808\s*[,}]')
        self.assertIn('#include "SAB_ts808.h"', header)
        self.assertRegex(manager, r'case TS808:\s*return \(uint32_t\)sizeof\(SAB_ts808_tst\)')
        self.assertRegex(manager, r'strcmp\(fx_name_char, "TS808"\) == 0\)\s*\{\s*return TS808;')
        self.assertRegex(manager, r'case TS808:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_ts808_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for operation in ('init', 'process', 'delete'):
            self.assertIn('SAB_ts808_'+operation, manager)
        self.assertEqual(len(re.findall(r'\.name\s*=\s*"TS808"', catalog)), 1)
        defs = (ROOT/'makefile.defs').read_text()
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_ts808.o,$(OBJS)),)', defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_ts808.o'), 1)

    def test_controls_and_bounded_solver(self):
        source = (ROOT/'SAB_effects/Src/SAB_ts808.c').read_text()
        entries = re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\], "([^"]+)", (PARAM_TYPE_\w+), (\d+)\)', source)
        self.assertEqual([int(e[0]) for e in entries], list(range(12)))
        self.assertEqual([e[1] for e in entries[:3]], ['DRIV','TONE','LEVL'])
        self.assertTrue(all(e[2]=='PARAM_TYPE_POT' for e in entries[:3]))
        self.assertTrue(all(e[2]=='PARAM_TYPE_UNUSED' for e in entries[3:]))
        # Exclude comments mentioning exp/sinh: enforce no such function CALLS.
        text = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
        self.assertNotRegex(text, r'\b(?:malloc|calloc|realloc|sdram_malloc\w*|powf?|expf?|sinhf?)\s*\(')
        self.assertIn('for (unsigned n = 0; n < 8; ++n)', source)
        self.assertIn('SAB_biquad_set_analog', source)


if __name__=='__main__':
    unittest.main(verbosity=2)
