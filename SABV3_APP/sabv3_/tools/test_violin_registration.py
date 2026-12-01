"""Registration contracts for the appended Violin effect."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]

class ViolinRegistrationTests(unittest.TestCase):
    def test_appended_enum_manager_catalogue_and_build(self):
        header=(ROOT/'SAB_effects/Inc/SAB_fx_manager.h').read_text()
        manager=(ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        catalog=(ROOT/'Core/Src/sab_intercom.c').read_text()
        self.assertIn('#include "SAB_violin.h"',header)
        self.assertRegex(header,r'BE_OD\s*,\s*VIOLIN\s*[,}]')
        self.assertRegex(manager,r'case VIOLIN:\s*return \(uint32_t\)sizeof\(SAB_violin_tst\)')
        self.assertRegex(manager,r'case VIOLIN:\s*chain\[i\] = \(GuitarEffect\*\)malloc\(sizeof\(SAB_violin_tst\)\);\s*if \(chain\[i\] != NULL\) \{\s*chain\[i\]->init')
        for operation in ('init','process','delete'):
            self.assertIn('SAB_violin_'+operation,manager)
        self.assertRegex(manager,r'strcmp\(fx_name_char, "Violin"\) == 0\)\s*\{\s*return VIOLIN;')
        entries=re.findall(r'\{\.name\s*=\s*"Violin",\s*\.color\s*=\s*\{\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\}\s*\}',catalog)
        self.assertEqual(entries,[('155','100','210')])
        defs=(ROOT/'makefile.defs').read_text()
        self.assertIn('ifeq ($(filter ./SAB_effects/Src/SAB_violin.o,$(OBJS)),)',defs)
        self.assertEqual(defs.count('USER_OBJS += ./SAB_effects/Src/SAB_violin.o'),1)

    def test_audio_callback_has_bounded_constant_time_work(self):
        source=(ROOT/'SAB_effects/Src/SAB_violin.c').read_text()
        entries=re.findall(r'add_parameter\(&self->intercom_parameters_aun\[(\d+)\],\s*"([^"]+)"',source)
        self.assertEqual([int(i) for i,_ in entries],list(range(12)))
        self.assertTrue(all(len(name)<=4 for _,name in entries))
        self.assertEqual(entries[5][1],'BODY')
        self.assertEqual(entries[6][1],'THRS')
        header=(ROOT/'SAB_effects/Inc/SAB_violin.h').read_text()
        self.assertIn('#define VIOLIN_IR_TAP_COUNT 128U',header)
        body=source.split('float SAB_violin_process',1)[1]
        body=re.sub(r'/\*.*?\*/','',body,flags=re.S)
        self.assertNotRegex(body,r'\b(?:malloc|calloc|realloc|sinf|cosf|powf|expf|logf)\s*\(')
        loops=re.findall(r'\bfor\s*\(([^;]*);([^;]*);([^)]*)\)',body)
        self.assertEqual(len(loops),1)
        self.assertEqual(loops[0][0].strip(),'uint32_t k=0')
        self.assertEqual(loops[0][1].strip(),'k<VIOLIN_IR_TAP_COUNT')
        self.assertNotRegex(body,r'\bwhile\s*\(')

if __name__=='__main__': unittest.main(verbosity=2)
