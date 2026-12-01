"""Dumble wire ABI, registration and real-time source contracts."""
from pathlib import Path
import re
import unittest
ROOT=Path(__file__).resolve().parents[1]

class DumbleRegistrationTests(unittest.TestCase):
    def test_registration(self):
        h=(ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        c=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalog=(ROOT/'Core/Src/sab_intercom.c').read_text()
        self.assertRegex(h,r'HARMONIZER\s*,\s*DUMBLE\s*[,}]')
        self.assertIn('#include "SAB_dumble.h"',h)
        self.assertRegex(c,r'case DUMBLE:\s*return \(uint32_t\)sizeof\(SAB_dumble_tst\)')
        self.assertRegex(c,r'strcmp\(fx_name_char, "Dumble"\) == 0\)\s*\{\s*return DUMBLE;')
        self.assertRegex(c,r'case DUMBLE:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_dumble_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for name in ('init','process','delete'): self.assertIn('SAB_dumble_'+name,c)
        self.assertEqual(len(re.findall(r'\.name\s*=\s*"Dumble"',catalog)),1)
        defs=(ROOT/'makefile.defs').read_text()
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_dumble.o,$(OBJS)),)',defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_dumble.o'),1)

    def test_controls_and_realtime_contract(self):
        c=(ROOT/'SAB_effects/Src/SAB_dumble.c').read_text()
        entries=re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\], "([^"]+)", (PARAM_TYPE_\w+), (\d+)\)',c)
        self.assertEqual([e[1] for e in entries],['GAIN','BASS','MID','TREB','PRES','LOW','HIGH','VOL','BRIT','DEEP','FET','CAB'])
        self.assertEqual([int(e[0]) for e in entries],list(range(12)))
        self.assertTrue(all(len(e[1])<=4 for e in entries))
        self.assertTrue(all(e[2]=='PARAM_TYPE_BTN' and e[3]=='0' for e in entries[8:]))
        process=c.split('float SAB_dumble_process',1)[1]
        self.assertNotRegex(process,r'\b(?:malloc|calloc|realloc|sdram_malloc\w*|powf?|sinf?|cosf?|tanf?|expf?|SAB_biquad_set_\w+|SAB_biquad_coeffs)\s*\(')

if __name__=='__main__': unittest.main(verbosity=2)
