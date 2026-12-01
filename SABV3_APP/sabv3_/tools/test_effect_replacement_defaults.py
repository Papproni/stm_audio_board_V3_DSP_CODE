"""Exercise real manager preset/default loading with a small allocation fixture."""
from pathlib import Path
import re
import unittest
from test_noisegate_runtime import compile_run

ROOT = Path(__file__).resolve().parents[1]


def function(text, name):
    match = re.search(r'(?:static\s+)?(?:inline\s+)?(?:void|uint8_t)\s+' + re.escape(name) + r'\s*\([^)]*\)\s*\{', text)
    if not match:
        raise AssertionError('Missing manager function: ' + name)
    start, depth = match.start(), 1
    pos = match.end()
    while depth:
        depth += (text[pos] == '{') - (text[pos] == '}')
        pos += 1
    return text[start:pos]


PRELUDE = r'''
#include "sab_intercom.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *n,param_type_ten t,uint8_t v) {strcpy(p->name,n); p->type_en=t; p->value_u8=v;}
#define CHECK(x) do {if(!(x)){fprintf(stderr,"line %d %s\n",__LINE__,#x);exit(1);}}while(0)
typedef struct {void(*init)(void*);float(*process)(void*,float);void(*delete)(void*);fx_data_tst intercom_fx_data;sab_fx_param_tun intercom_parameters_aun[12];} GuitarEffect;
typedef GuitarEffect SAB_step_response_tst;
enum {IMRE=0,JCM800=1,BOOST=2};
typedef struct {fx_data_tst slot1,slot2,slot3;} Loop;
typedef struct {Loop loop_data[4];sab_fx_param_tun *fx_param_pun[12];} Intercom;
typedef struct {char fx_names[12][10];uint8_t fx_params_value[12][12];struct {fx_state_ten fx_states_aen[12];} bypass_states_st[4];} Config;
typedef struct {GuitarEffect *fx_instances[12];int fx_types_chain[12];Config current_preset_config_st;struct{int preset_mode_en;}preset_mode_st;Intercom *intercom_pst;} SAB_fx_manager_tst;
static GuitarEffect storage[12], empty;
static const uint8_t defaults[12]={160,96,192,160,160,160,128,0,0,0,0,0};
static void dummy(void *p){(void)p;}
static int get_fx_type(char *n){return strcmp(n,"JCM800")==0?JCM800:strcmp(n,"Boost")==0?BOOST:-1;}
static void init_effect_chain(GuitarEffect **chain,int *types,int n){
    for(int i=0;i<n;i++) {
        chain[i]=&empty;
        if(types[i]>=0) {
            chain[i]=&storage[i];memset(chain[i],0,sizeof(*chain[i]));chain[i]->init=dummy;
            strcpy(chain[i]->intercom_fx_data.name,types[i]==JCM800?"JCM800":"Boost");
            for(int p=0;p<12;p++)chain[i]->intercom_parameters_aun[p].value_u8=types[i]==JCM800?defaults[p]:69;
        }
    }
}
static void SAB_step_response_restore_parameters(SAB_step_response_tst *s){(void)s;}
'''

MAIN = r'''
int main(void){
    SAB_fx_manager_tst m; Intercom intercom;
    for(int slot=0;slot<12;slot++) {
        memset(&m,0,sizeof(m));memset(&intercom,0,sizeof(intercom));memset(&empty,0,sizeof(empty));m.intercom_pst=&intercom;m.preset_mode_st.preset_mode_en=2;
        for(int i=0;i<12;i++)intercom.fx_param_pun[i]=empty.intercom_parameters_aun;
        strcpy(m.current_preset_config_st.fx_names[slot],"JCM800");
        int keep=(slot+1)%12;
        strcpy(m.current_preset_config_st.fx_names[keep],"Boost");
        for(int i=0;i<12;i++)for(int p=0;p<12;p++)m.current_preset_config_st.fx_params_value[i][p]=27;
        for(int p=0;p<12;p++)m.current_preset_config_st.fx_params_value[keep][p]=(uint8_t)(p+20);
        m.current_preset_config_st.bypass_states_st[2].fx_states_aen[slot]=FX_STATE_OFF;
        m.current_preset_config_st.bypass_states_st[2].fx_states_aen[keep]=FX_STATE_ON;
        SAB_load_current_config_with_defaults(&m,(uint16_t)(1U<<slot));
        for(int p=0;p<12;p++) {
            CHECK(m.fx_instances[slot]->intercom_parameters_aun[p].value_u8==defaults[p]);
            CHECK(m.current_preset_config_st.fx_params_value[slot][p]==defaults[p]);
            CHECK(m.fx_instances[keep]->intercom_parameters_aun[p].value_u8==p+20);
            CHECK(empty.intercom_parameters_aun[p].value_u8==0);
        }
        CHECK(m.fx_instances[slot]->intercom_fx_data.fx_state_en==FX_STATE_OFF);
        CHECK(m.fx_instances[keep]->intercom_fx_data.fx_state_en==FX_STATE_ON);
        CHECK(intercom.fx_param_pun[slot]==m.fx_instances[slot]->intercom_parameters_aun);
        for(int i=0;i<12;i++)if(i!=slot && i!=keep)CHECK(intercom.fx_param_pun[i]==NULL);
        CHECK(strcmp(((fx_data_tst*)intercom.loop_data)[slot].name,"JCM800")==0);
        /* Ordinary preset restore must preserve all-zero, intentionally muted controls. */
        for(int p=0;p<12;p++)m.current_preset_config_st.fx_params_value[slot][p]=0;
        SAB_load_current_config(&m);
        for(int p=0;p<12;p++) CHECK(m.fx_instances[slot]->intercom_parameters_aun[p].value_u8==0);
    }
    puts("PASS real manager loader: all 12 new-slot defaults, preserved neighbors, OFF state, exact zero preset restore, no empty sentinel writes");
    return 0;
}
'''


class EffectReplacementTests(unittest.TestCase):
    def test_new_effect_defaults_and_existing_preset_controls(self):
        text = (ROOT/'SAB_effects/Src/SAB_fx_manager.c').read_text()
        loader = function(text, 'SAB_load_current_config_with_defaults')
        original = function(text, 'SAB_load_current_config')
        process = function(text, 'SAB_fx_manager_process')
        self.assertIn('SAB_load_current_config_with_defaults(self,', process)
        self.assertIn('strcmp', process)
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_run(PRELUDE + loader + original + MAIN, optimized))


if __name__ == '__main__':
    unittest.main(verbosity=2)
