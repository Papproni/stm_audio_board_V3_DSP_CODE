"""Dumble voicing tests: bass dynamics, overdrive knee, harmonics and headroom.
These are engineering proxies, not a substitute for gain-matched guitar audition.
"""
import unittest
from test_dumble_runtime import compile_run

HARNESS = r'''
#include "SAB_dumble.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *n,param_type_ten t,uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
#define PI 3.14159265358979323846

typedef struct {double rms,peak,h[13]; unsigned guarded;} spectrum_t;
static spectrum_t measure(double hz,double amp,int gain,int fet,int vol,int bass,int presence) {
    SAB_dumble_tst s; SAB_dumble_init(&s);
    s.intercom_parameters_aun[0].value_u8=(uint8_t)gain;
    s.intercom_parameters_aun[7].value_u8=(uint8_t)vol;
    s.intercom_parameters_aun[1].value_u8=(uint8_t)bass;
    s.intercom_parameters_aun[4].value_u8=(uint8_t)presence;
    s.intercom_parameters_aun[10].value_u8=(uint8_t)fet;
    double re[13]={0},im[13]={0}; spectrum_t a={0};
    for(int i=0;i<72000;i++) {
        double phase=2*PI*hz*i/48000;
        double y=SAB_dumble_process(&s,(float)(2147483648.0*amp*sin(phase)))/2147483648.0;
        CHECK(isfinite(y));
        if(i>=24000) {
            a.rms+=y*y;
            if(fabs(y)>a.peak) a.peak=fabs(y);
            if(fabs(y)>=0.98999) a.guarded++;
            for(int h=1;h<=12;h++) { re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase); }
        }
    }
    a.rms=sqrt(a.rms/48000);
    for(int h=1;h<=12;h++) a.h[h]=2*sqrt(re[h]*re[h]+im[h]*im[h])/48000;
    return a;
}

static void voicing(void) {
    spectrum_t quiet=measure(80,0.04,255,0,64,128,128);
    spectrum_t hard=measure(80,0.32,255,0,64,128,128);
    double dynamics=hard.h[1]/quiet.h[1];
    spectrum_t driven=measure(400,0.20,255,0,64,128,128);
    double low=0,high=0;
    for(int i=2;i<=5;i++) low+=driven.h[i]*driven.h[i];
    for(int i=6;i<=12;i++) high+=driven.h[i]*driven.h[i];
    spectrum_t pushed=measure(400,0.45,255,1,128,200,200);
    printf("Bass 80Hz input8x fundamental ratio %.6f\n",dynamics);
    printf("Driven400Hz H2 %.7f H3 %.7f high/low harmonic energy %.7f\n",driven.h[2],driven.h[3],high/low);
    printf("Pushed FET/boostedEQ peak %.7f guard hits %u of48000\n",pushed.peak,pushed.guarded);
    /* Preserve meaningful bass attack response instead of near-flat saturation. */
    CHECK(dynamics>4.0);
    /* Pushed conditions should be shaped inside oversampling, not hit guard. */
    CHECK(pushed.guarded==0);
    /* Have actual low-order warmth; avoid turning the amp into a clean bypass. */
    CHECK(low>driven.h[1]*driven.h[1]*0.0004);
    CHECK(high/low<0.03);
}
int main(void) { voicing(); return 0; }
'''


class DumbleDynamicsTests(unittest.TestCase):
    def test_bass_dynamics_and_smooth_overdrive(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_run(HARNESS, optimized))


if __name__=='__main__':
    unittest.main(verbosity=2)
