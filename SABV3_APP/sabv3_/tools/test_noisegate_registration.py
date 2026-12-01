"""NoiseGate source contracts for catalogue, manager, wire ABI and build."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]


class NoiseGateRegistrationTests(unittest.TestCase):
    def test_registration(self):
        header=(ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        manager=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalog=(ROOT/'Core/Src/sab_intercom.c').read_text()
        self.assertRegex(header,r'TS808\s*,\s*NOISEGATE\s*[,}]')
        self.assertIn('#include "SAB_noisegate.h"',header)
        self.assertRegex(manager,r'case NOISEGATE:\s*return \(uint32_t\)sizeof\(SAB_noisegate_tst\)')
        self.assertRegex(manager,r'strcmp\(fx_name_char, "NoiseGate"\) == 0\)\s*\{\s*return NOISEGATE;')
        self.assertRegex(manager,r'case NOISEGATE:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_noisegate_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for operation in ('init','process','delete'):
            self.assertIn('SAB_noisegate_'+operation,manager)
        self.assertEqual(len(re.findall(r'\.name\s*=\s*"NoiseGate"',catalog)),1)
        defs=(ROOT/'makefile.defs').read_text()
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_noisegate.o,$(OBJS)),)',defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_noisegate.o'),1)

    def test_controls_and_realtime_contract(self):
        source=(ROOT/'SAB_effects/Src/SAB_noisegate.c').read_text()
        entries=re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\], "([^"]+)", (PARAM_TYPE_\w+), (\d+)\)',source)
        self.assertEqual([int(e[0]) for e in entries],list(range(12)))
        self.assertEqual([e[1] for e in entries[:6]],['THRS','ATCK','REL','HOLD','HYST','RANG'])
        self.assertTrue(all(e[2]=='PARAM_TYPE_POT' for e in entries[:6]))
        self.assertTrue(all(e[2]=='PARAM_TYPE_UNUSED' for e in entries[6:]))
        body=source.split('float SAB_noisegate_process',1)[1]
        body=re.sub(r'/\*.*?\*/','',body,flags=re.S)
        self.assertNotRegex(body,r'\b(?:malloc|calloc|realloc|sdram_malloc\w*|powf?|expf?|log\w*|sinf?|cosf?)\s*\(')
        self.assertNotRegex(body,r'\b(?:while|for)\s*\(')


if __name__=='__main__': unittest.main(verbosity=2)
