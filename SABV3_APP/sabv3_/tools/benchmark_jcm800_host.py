"""Host-only complete-wrapper timing, NOT an STM32 cycle/CPU-load measurement.

Compares the pinned full-amp CMSIS version with the simplified preamp, same
compiler flags, oversampling, input and controls. It makes no target-speed assertion.
"""
from pathlib import Path
import os
import tempfile
from test_jcm800_runtime import ROOT, PRELUDE, compile_run
from test_jcm800_cmsis import LEGACY

BENCH = r'''
#include <time.h>
#ifdef _WIN32
#include <windows.h>
#endif
void *legacy_create(void);
void legacy_control(void*,unsigned,uint8_t);
float legacy_process(void*,float);
void legacy_destroy(void*);
static volatile float sink;
static double now(void) {
#ifdef _WIN32
    LARGE_INTEGER n,f;QueryPerformanceCounter(&n);QueryPerformanceFrequency(&f);
    return (double)n.QuadPart/(double)f.QuadPart;
#else
    return (double)clock()/CLOCKS_PER_SEC;
#endif
}
static int compare(const void *a,const void *b) {
    double x=*(const double*)a,y=*(const double*)b;return (x>y)-(x<y);
}
int main(void) {
    float input[1024];
    for(int n=0;n<1024;n++)input[n]=(float)(SCALE*0.03*(sin(6.283185307179586*n/128)+0.2*sin(6.283185307179586*n/17)));
    for(int moving=0;moving<2;moving++) {
        double times[2][5];
        for(int trial=0;trial<5;trial++) {
            /* Alternate order to reduce a fixed warmup/CPU-frequency bias. */
            for(int order=0;order<2;order++) {
                int cmsis=(order+trial)&1;
                SAB_jcm800_tst s;SAB_jcm800_init(&s);
                void *old=legacy_create();CHECK(old!=NULL);
                double start=now();float checksum=0;
                for(unsigned n=0;n<480000;n++) {
                    if(moving && (n&4095U)==0) {
                        unsigned p=(n>>12)%7;uint8_t value=(uint8_t)(64+(n>>12)%160);
                        if(cmsis)s.intercom_parameters_aun[p].value_u8=value;
                        else legacy_control(old,p,value);
                    }
                    float x=input[n&1023U];
                    checksum+=(cmsis?SAB_jcm800_process(&s,x):legacy_process(old,x))/SCALE;
                }
                times[cmsis][trial]=now()-start;
                sink=checksum;CHECK(isfinite(checksum));legacy_destroy(old);
            }
        }
        for(int i=0;i<2;i++)qsort(times[i],5,sizeof(double),compare);
        printf("HOST %s median seconds/480000: full amp %.6f preamp %.6f ratio %.4f\n",moving?"moving controls":"fixed controls",times[0][2],times[1][2],times[0][2]/times[1][2]);
    }
    printf("HOST checksum %.9g (not a reference-amp comparison)\n",sink);
    return 0;
}
'''

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='jcm800_bench_',dir=os.environ['TMPDIR']) as directory:
        driver=Path(directory)/'legacy.c'
        path=(ROOT/'tools/fixtures/jcm800_full_amp/SAB_jcm800.c').as_posix()
        driver.write_text(LEGACY.replace('LEGACY_SOURCE',path))
        print(compile_run(PRELUDE+BENCH,True,extra_sources=[driver]))
