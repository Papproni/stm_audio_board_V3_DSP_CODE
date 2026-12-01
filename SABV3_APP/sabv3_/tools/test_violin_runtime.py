"""Execute the real Violin C effect at optimized and debug host settings."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "SAB_violin.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *name,param_type_ten type,uint8_t value) {
    strcpy(p->name,name); p->type_en=type; p->value_u8=value;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
#define SCALE 2147483648.0f
static void setup(SAB_violin_tst *fx,int attack,int sustain,int bow,int tone,int vol,int body,int threshold) {
    SAB_violin_init(fx);
    const int raw[7]={attack,sustain,bow,tone,vol,body,threshold};
    for(int p=0;p<7;p++) fx->intercom_parameters_aun[p].value_u8=(uint8_t)raw[p];
    for(int n=0;n<64;n++) (void)SAB_violin_process(fx,0.0f);
}
static float tone_sample(int n,float hz,float amplitude) {
    return amplitude*SCALE*sinf(6.283185307179586f*hz*(float)n/48000.0f);
}
static double rms_for_controls(int tone,int hz,int body) {
    SAB_violin_tst fx; setup(&fx,0,0,0,tone,128,body,96);
    double energy=0.0;
    for(int n=0;n<48000;n++) {
        float y=SAB_violin_process(&fx,tone_sample(n, (float)hz,0.1f))/SCALE;
        CHECK(isfinite(y));
        if(n>=24000) energy+=(double)y*y;
    }
    return sqrt(energy/24000.0);
}
static void attack_swell(void) {
    SAB_violin_tst fast,slow;
    setup(&fast,0,80,0,255,128,0,96); setup(&slow,255,80,0,255,128,0,96);
    double fast_early=0,slow_early=0,slow_late=0;
    for(int n=0;n<57600;n++) {
        float x=tone_sample(n,220.0f,0.1f);
        double a=(double)SAB_violin_process(&fast,x)/SCALE;
        double b=(double)SAB_violin_process(&slow,x)/SCALE;
        CHECK(isfinite(a)&&isfinite(b));
        if(n>=4800&&n<9600) { fast_early+=a*a; slow_early+=b*b; }
        if(n>=48000) slow_late+=b*b;
    }
    double ratio=sqrt(fast_early/slow_early);
    printf("Fast/slow early attack RMS ratio %.6f; slow swell %.6f\n",ratio,slow.swell_gain);
    CHECK(ratio>3.0); CHECK(slow.swell_gain>0.98f);
}
static double decaying_note_energy(int sustain) {
    SAB_violin_tst fx; setup(&fx,0,sustain,0,255,128,0,96);
    double e=0.0;
    for(int n=0;n<48000;n++) {
        float amp=0.15f*expf(-(float)n/10000.0f);
        float x=tone_sample(n,220.0f,amp);
        double y=(double)SAB_violin_process(&fx,x)/SCALE;
        CHECK(isfinite(y));
        if(n>=12000)e+=y*y;
    }
    return e;
}
static void sustain_and_tone(void) {
    double low=decaying_note_energy(0),high=decaying_note_energy(255);
    double tone_low=rms_for_controls(0,8000,0),tone_high=rms_for_controls(255,8000,0);
    printf("Sustain energy %.6g -> %.6g; 8kHz tone RMS %.6g -> %.6g\n",low,high,tone_low,tone_high);
    CHECK(high>low*1.15); CHECK(tone_high>tone_low*2.0);
}
static double bow_variation(int bow) {
    SAB_violin_tst fx; setup(&fx,0,40,bow,255,128,0,96);
    double windows[10]={0};
    for(int n=0;n<48000;n++) {
        double y=(double)SAB_violin_process(&fx,tone_sample(n+4800,220.0f,0.1f))/SCALE;
        int w=n/4800;
        windows[w]+=y*y;
    }
    double lo=1e30,hi=0.0;
    for(int w=0;w<10;w++) {
        double r=sqrt(windows[w]/4800.0);
        if(r<lo)lo=r; if(r>hi)hi=r;
    }
    return hi-lo;
}
static void bow_motion_and_volume(void) {
    double still=bow_variation(0),motion=bow_variation(255);
    printf("Bow-motion RMS range %.6g -> %.6g\n",still,motion);
    CHECK(still<0.002); CHECK(motion>still+0.005);
    SAB_violin_tst fx; setup(&fx,0,128,0,255,0,0,96);
    for(int n=0;n<48000;n++)
        CHECK(SAB_violin_process(&fx,tone_sample(n,220.0f,0.1f))==0.0f);
}
static void callback_init(void *p) { (void)p; }
static float callback_process(void *p,float x) { (void)p; return x; }
static void body_ir_changes_spectrum(void) {
    double dry_440=rms_for_controls(255,440,0);
    double dry_1800=rms_for_controls(255,1800,0);
    double body_440=rms_for_controls(255,440,255);
    double body_1800=rms_for_controls(255,1800,255);
    double dry_ratio=dry_1800/dry_440, body_ratio=body_1800/body_440;
    printf("CC0 body IR 1.8k/440Hz RMS ratio %.4f -> %.4f\n",dry_ratio,body_ratio);
    CHECK(body_ratio>dry_ratio*1.2);
}
static void threshold_selects_which_plucks_trigger(void) {
    SAB_violin_tst sensitive,insensitive;
    setup(&sensitive,0,0,0,255,128,0,0);
    setup(&insensitive,0,0,0,255,128,0,255);
    for(int n=0;n<12000;n++) {
        float x=tone_sample(n,220.0f,0.01f);
        (void)SAB_violin_process(&sensitive,x);
        (void)SAB_violin_process(&insensitive,x);
    }
    printf("Threshold detection: low=%u high=%u\n",sensitive.note_active,insensitive.note_active);
    CHECK(sensitive.note_active==1U);
    CHECK(insensitive.note_active==0U);
}
static void a_new_pick_retriggers_the_swell(void) {
    SAB_violin_tst fx;
    setup(&fx,255,0,0,255,128,0,96);
    for(int n=0;n<48000;n++)
        (void)SAB_violin_process(&fx,tone_sample(n,220.0f,0.025f));
    CHECK(fx.note_active==1U);
    CHECK(fx.swell_gain>0.98f);
    int retriggered=0;
    int samples_until_retrigger=-1;
    float output=0.0f;
    for(int n=0;n<4800;n++) {
        output=SAB_violin_process(&fx,tone_sample(n+48000,220.0f,0.12f));
        if(fx.swell_gain<0.01f) { retriggered=1; samples_until_retrigger=n; break; }
    }
    printf("Pick retrigger latency %d samples\n",samples_until_retrigger);
    CHECK(retriggered && samples_until_retrigger<480);
    CHECK(fabsf(output/SCALE)<0.005f);
}
static void robustness_and_layout(void) {
    SAB_violin_tst a,b;
    a.init=callback_init; a.process=callback_process; a.delete=callback_init;
    SAB_violin_init(&a); SAB_violin_init(&b);
    const char *names[7]={"ATCK","SUST","BOW","TONE","VOL","BODY","THRS"};
    const uint8_t defaults[7]={160,192,48,190,128,160,96};
    for(int p=0;p<7;p++) {
        CHECK(strcmp(a.intercom_parameters_aun[p].name,names[p])==0);
        CHECK(a.intercom_parameters_aun[p].type_en==PARAM_TYPE_POT);
        CHECK(a.intercom_parameters_aun[p].value_u8==defaults[p]);
    }
    CHECK(a.init==callback_init && a.process==callback_process && a.delete==callback_init);
    for(int p=7;p<12;p++) CHECK(a.intercom_parameters_aun[p].type_en==PARAM_TYPE_UNUSED);
    CHECK(strcmp(a.intercom_fx_data.name,"Violin")==0);
    CHECK(a.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    const float in[]={0.0f,1.0e9f,-1.0e9f,3.4e38f,-3.4e38f,NAN,INFINITY,-INFINITY};
    for(int n=0;n<20000;n++) {
        for(int p=0;p<7;p++) a.intercom_parameters_aun[p].value_u8=(uint8_t)((n*31+p*73)&255);
        float y=SAB_violin_process(&a,in[n%8]);
        CHECK(isfinite(y)); CHECK(y<=2147483520.0f); CHECK(y>=-2147483648.0f);
        CHECK(SAB_violin_process(&b,0.0f)==0.0f);
    }
    puts("PASS control layout, silence, independent states, non-finite and int32 limits");
}
int main(void) {
    attack_swell(); sustain_and_tone(); bow_motion_and_volume(); body_ir_changes_spectrum();
    threshold_selects_which_plucks_trigger(); a_new_pick_retriggers_the_swell(); robustness_and_layout();
    return 0;
}
'''


def compile_run(optimized):
    scratch = Path(os.environ.get('TMPDIR', str(Path.home()/'AppData/Local/hermes/cache/scratch')))
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='violin_', dir=scratch) as directory:
        build = Path(directory)
        (build/'sab_intercom.h').write_text(
            '#include "sab_i2c_protocol_types.h"\n'
            '#define NUM_OF_MAX_PARAMS 12\n'
            'void add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n')
        harness=build/'test.c'; harness.write_text(HARNESS)
        sources=[harness,ROOT/'SAB_effects/Src/SAB_violin.c']
        includes=[build,ROOT/'SAB_effects/Inc',ROOT/'Core/Inc']
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            cmd=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {"/O2" if optimized else "/Od"} '
            cmd+=' '.join(f'/I"{p}"' for p in includes)+' '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=90)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            for p in includes: cmd+=['-I',str(p)]
            result=subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],text=True,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout


class ViolinRuntimeTests(unittest.TestCase):
    def test_real_effect_behaviors(self):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_violin.c').exists(), 'Violin implementation missing')
        for optimized in (False,True):
            with self.subTest(optimized=optimized):
                print(compile_run(optimized))


if __name__=='__main__': unittest.main(verbosity=2)
