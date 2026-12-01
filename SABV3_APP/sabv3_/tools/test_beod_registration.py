"""BE-OD wire ABI, registration, catalogue and build contracts."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]

class BEODRegistrationTests(unittest.TestCase):
    def test_appended_registration_and_catalogue(self):
        h=(ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        c=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalog=(ROOT/'Core/Src/sab_intercom.c').read_text()
        self.assertIn('#include "SAB_be_od.h"',h)
        self.assertRegex(h,r'JCM800\s*,\s*BE_OD\s*[,}]')
        self.assertRegex(c,r'case BE_OD:\s*return \(uint32_t\)sizeof\(SAB_be_od_tst\)')
        self.assertRegex(c,r'strcmp\(fx_name_char, "BE-OD"\) == 0\)\s*\{\s*return BE_OD;')
        self.assertRegex(c,r'case BE_OD:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_be_od_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for name in ('init','process','delete'): self.assertIn('SAB_be_od_'+name,c)
        self.assertEqual(len(re.findall(r'\.name\s*=\s*"BE-OD"',catalog)),1)
        self.assertRegex(catalog,r'\.name\s*=\s*"BE-OD"\s*,\s*\.color\s*=\s*\{\s*180\s*,\s*38\s*,\s*45\s*\}')
        defs=(ROOT/'makefile.defs').read_text()
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_be_od.o,$(OBJS)),)',defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_be_od.o'),1)

    def test_controls_and_realtime_contract(self):
        c=(ROOT/'SAB_effects/Src/SAB_be_od.c').read_text()
        entries=re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\], "([^"]+)", (PARAM_TYPE_\w+), (\d+)\)',c)
        self.assertEqual([e[1] for e in entries],['GAIN','TGHT','PRES','TREB','BASS','VOL','TRIM'])
        self.assertEqual([int(e[0]) for e in entries],list(range(7)))
        self.assertTrue(all(len(e[1])<=4 for e in entries))
        self.assertTrue(all(e[2]=='PARAM_TYPE_POT' for e in entries))
        process=c.split('float SAB_be_od_process',1)[1]
        self.assertNotRegex(process,r'\b(?:malloc|calloc|realloc|sdram_malloc\w*|powf?|sinf?|cosf?|tanf?|expf?|SAB_biquad_set_\w+|SAB_biquad_coeffs)\s*\(')
        self.assertIn('48 kHz', (ROOT/'SAB_effects/BE-OD.md').read_text())

if __name__=='__main__': unittest.main(verbosity=2)
