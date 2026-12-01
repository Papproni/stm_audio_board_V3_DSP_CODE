"""Executed tests of the real JCM800 wrapper; only HAL/intercom is shimmed."""
from pathlib import Path
import os
import unittest
# Keep all native compiler artifacts inside the Hermes scratch workspace.
os.environ['TMPDIR']=str(Path.home()/'AppData/Local/hermes/cache/scratch')
import shutil
import subprocess
import tempfile
from jcm800_circuit_reference import tone_response


ROOT = Path(__file__).resolve().parents[1]

def compile_run(source, optimized, effect='jcm800', shared=True, extra_sources=(), defines=()):
    """Compile real C with warnings fatal; no replacement DSP implementation."""
    assert effect=='jcm800' and shared
    with tempfile.TemporaryDirectory(prefix='jcm800_',dir=os.environ['TMPDIR']) as directory:
        build=Path(directory)
        (build/'sab_intercom.h').write_text('#include "sab_i2c_protocol_types.h"\n#define NUM_OF_MAX_PARAMS 12\nvoid add_parameter(sab_fx_param_tun*,char*,param_type_ten,uint8_t);\n')
        harness=build/'test.c'; harness.write_text(source)
        includes=[build,ROOT/'SAB_effects/Inc',ROOT/'Core/Inc',ROOT/'SAB_effects/Src']
        sources=[harness,ROOT/'SAB_effects/Src/SAB_jcm800.c',ROOT/'SAB_effects/Src/SAB_biquad.c']
        sources+=list(extra_sources)
        exe=build/('test.exe' if os.name=='nt' else 'test')
        if os.name=='nt':
            vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
            vs=subprocess.check_output([str(vswhere),'-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath'],text=True).strip()
            vcvars=Path(vs)/'VC/Auxiliary/Build/vcvars64.bat'
            cmd=f'call "{vcvars}" >nul && cl /nologo /W4 /WX /D_CRT_SECURE_NO_WARNINGS /std:c11 /fp:precise {"/O2" if optimized else "/Od"} '
            cmd+=' '.join('/D'+d for d in ('ARM_MATH_LOOPUNROLL',*defines))+' '
            cmd+=' '.join(f'/I"{p}"' for p in includes)+' '+' '.join(f'"{p}"' for p in sources)+f' /Fe:"{exe}"'
            batch=build/'build.cmd'; batch.write_text('@echo off\n'+cmd+'\n')
            result=subprocess.run(['cmd.exe','/d','/c',str(batch)],cwd=build,text=True,capture_output=True,timeout=60)
        else:
            cmd=[shutil.which('cc') or 'clang','-std=c11','-Wall','-Wextra','-Werror','-O2' if optimized else '-O0']
            cmd+=['-D'+d for d in ('ARM_MATH_LOOPUNROLL',*defines)]
            for p in includes: cmd+=['-I',str(p)]
            result=subprocess.run(cmd+list(map(str,sources))+['-lm','-o',str(exe)],cwd=build,text=True,capture_output=True,timeout=60)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=120)
        if result.returncode: raise AssertionError(result.stdout+result.stderr)
        return result.stdout

PRELUDE = r'''
#include "SAB_jcm800.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void add_parameter(sab_fx_param_tun *p,char *n,param_type_ten t,uint8_t v) {
    strcpy(p->name,n); p->type_en=t; p->value_u8=v;
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while(0)
#define SCALE 2147483648.0f
void callback(void *p) { (void)p; }
float callback_process(void *p,float x) { (void)p; return x; }
'''
LIFECYCLE = r'''
int main(void) {
    SAB_jcm800_tst a,b;
    a.init=callback; a.process=callback_process; a.delete=callback;
    SAB_jcm800_init(&a); SAB_jcm800_init(&b);
    CHECK(a.init==callback && a.process==callback_process && a.delete==callback);
    CHECK(strcmp(a.intercom_fx_data.name,"JCM800")==0);
    CHECK(a.intercom_fx_data.fx_state_en==FX_STATE_OFF);
    CHECK(a.intercom_fx_data.color[0]==210 && a.intercom_fx_data.color[1]==170 && a.intercom_fx_data.color[2]==65);
    const char *names[8]={"GAIN","BASS","MID","TREB","PRES","MAST","LEVL","LOW"};
    const int defaults[8]={160,96,192,160,160,160,128,0};
    for(int p=0;p<12;p++) {
        CHECK(a.intercom_parameters_aun[p].type_en==(p<7?PARAM_TYPE_POT:p==7?PARAM_TYPE_BTN:PARAM_TYPE_UNUSED));
        CHECK(strcmp(a.intercom_parameters_aun[p].name,p<8?names[p]:"NONE")==0);
        CHECK(a.intercom_parameters_aun[p].value_u8==(p<8?defaults[p]:0));
    }
    for(int i=0;i<10000;i++) CHECK(SAB_jcm800_process(&a,0)==0 && SAB_jcm800_process(&b,0)==0);
    SAB_jcm800_delete(&a);
    printf("PASS lifecycle, callbacks, 12 controls, silence; host size %zu bytes\n",sizeof(a));
    return 0;
}
'''

class JCM800RuntimeTests(unittest.TestCase):
    def run_c(self, body):
        self.assertTrue((ROOT/'SAB_effects/Src/SAB_jcm800.c').exists(), 'JCM800 implementation missing')
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(('O2' if optimized else 'Od')+': '+compile_run(PRELUDE+body, optimized, effect='jcm800', shared=True))

    def test_lifecycle(self):
        self.run_c(LIFECYCLE)


    def test_aliasing_is_reduced_in_driven_preamp(self):
        self.run_c(r'''
int main(void) {
    SAB_jcm800_tst fx; SAB_jcm800_init(&fx);
    fx.intercom_parameters_aun[0].value_u8=255;
    fx.intercom_parameters_aun[5].value_u8=64;
    double fr=0,fi=0,ar=0,ai=0;
    for(int n=0;n<72000;n++) {
        double phase=6.283185307179586*9000.0*n/48000.0;
        double y=SAB_jcm800_process(&fx,(float)(0.6*SCALE*sin(phase)))/SCALE;
        CHECK(isfinite(y));
        if(n>=24000) {
            fr+=y*cos(phase); fi+=y*sin(phase);
            ar+=y*cos(6.283185307179586*21000.0*n/48000.0);
            ai+=y*sin(6.283185307179586*21000.0*n/48000.0);
        }
    }
    double ratio=sqrt((ar*ar+ai*ai)/(fr*fr+fi*fi));
    printf("JCM800 9kHz third-harmonic alias/fundamental %.6f\n",ratio);
    CHECK(isfinite(ratio) && ratio<0.12);
    return 0;
}''')

    def test_rapid_master_target(self):
        self.run_c(r'''
int main(void) {
    SAB_jcm800_tst s; SAB_jcm800_init(&s);
    s.intercom_parameters_aun[5].value_u8=0;
    for(int n=0;n<32;n++) (void)SAB_jcm800_process(&s,0);
    /* First control slew is exactly 160 + .125*(0-160) == 140.
     * A new raw target can equal that intermediate circuit-smoothed value. */
    CHECK(s.smooth[5]==140);
    s.intercom_parameters_aun[5].value_u8=140;
    for(int n=0;n<16000;n++) (void)SAB_jcm800_process(&s,0);
    double expected=(pow(81.0,140.0/255)-1)/80;
    printf("RAPID MAST target %.9g expected %.9g\n",s.master_target,expected);
    CHECK(fabs(s.master_target-expected)<1e-6); CHECK(s.master==s.master_target);
    return 0;
}''')

    def test_preamp_audio(self):
        self.run_c(r'''
static double tone(int gain,int low,double hz,double amp,double *thd,double *even) {
    SAB_jcm800_tst f; SAB_jcm800_init(&f);
    f.intercom_parameters_aun[0].value_u8=(uint8_t)gain;
    f.intercom_parameters_aun[5].value_u8=64; /* power-stage drive */
    f.intercom_parameters_aun[7].value_u8=(uint8_t)low;
    double re[6]={0},im[6]={0},energy=0,dc=0;
    for(int n=0;n<48000;n++) {
        double phase=6.283185307179586*hz*n/48000;
        double y=SAB_jcm800_process(&f,(float)(SCALE*amp*sin(phase)))/SCALE;
        CHECK(isfinite(y)); CHECK(fabs(y)<1);
        if(n>=24000) {
            energy+=y*y; dc+=y;
            for(int h=1;h<=5;h++) { re[h]+=y*cos(h*phase); im[h]+=y*sin(h*phase); }
        }
    }
    double fundamental=re[1]*re[1]+im[1]*im[1],harms=0;
    for(int h=2;h<=5;h++) harms+=re[h]*re[h]+im[h]*im[h];
    if(thd) *thd=sqrt(harms/fundamental);
    if(even) *even=sqrt((re[2]*re[2]+im[2]*im[2])/fundamental);
    CHECK(fabs(dc/24000)<2e-5);
    return sqrt(energy/24000);
}
int main(void) {
    double clean,dirty,even;
    double a=tone(220,0,1000,0.0002,&clean,NULL);
    double b=tone(220,0,1000,0.06,&dirty,NULL);
    (void)tone(220,0,1000,0.01,NULL,&even);
    printf("CLEANUP: RMS %.8g -> %.8g, THD %.6g -> %.6g, H2/H1 %.6g\n",a,b,clean,dirty,even);
    CHECK(a>1e-7); CHECK(dirty>0.08); CHECK(dirty>clean*4); CHECK(even>0.01);
    double hi=tone(180,0,1000,0.001,NULL,NULL),lo=tone(180,1,1000,0.001,NULL,NULL);
    printf("LOW input: high/low small-signal RMS %.6g\n",hi/lo); CHECK(hi>lo*15);
    CHECK(tone(0,0,1000,0.03,NULL,NULL)==0);
    double g32lo=tone(32,0,200,1e-5,NULL,NULL),g32hi=tone(32,0,5000,1e-5,NULL,NULL);
    double g255lo=tone(255,0,200,1e-5,NULL,NULL),g255hi=tone(255,0,5000,1e-5,NULL,NULL);
    printf("GAIN bright interaction: 5k/200 lowgain %.6g fullgain %.6g\n",g32hi/g32lo,g255hi/g255lo);
    CHECK(g32hi/g32lo>g255hi/g255lo*2);
    return 0;
}''')

    def test_controls_and_robustness(self):
        self.run_c(r'''
static void setup(SAB_jcm800_tst *s,int p,int raw) {
    SAB_jcm800_init(s);
    if(p>=0) s->intercom_parameters_aun[p].value_u8=(uint8_t)raw;
    for(int n=0;n<16000;n++) (void)SAB_jcm800_process(s,0);
}
static double rms(int p,int raw,double hz,double amp,double *thd) {
    SAB_jcm800_tst s; setup(&s,p,raw);
    double re[6]={0},im[6]={0},energy=0;
    for(int n=0;n<48000;n++) {
        double ph=6.283185307179586*hz*n/48000;
        double y=SAB_jcm800_process(&s,(float)(SCALE*amp*sin(ph)))/SCALE;
        CHECK(isfinite(y)); CHECK(fabs(y)<0.99);
        if(n>=24000) {
            energy+=y*y;
            for(int h=1;h<6;h++) { re[h]+=y*cos(h*ph); im[h]+=y*sin(h*ph); }
        }
    }
    CHECK(s.guard_hits==0);
    double fundamental=re[1]*re[1]+im[1]*im[1],h=0;
    for(int i=2;i<6;i++) h+=re[i]*re[i]+im[i]*im[i];
    if(thd) *thd=sqrt(h/fundamental);
    return sqrt(energy/24000);
}
int main(void) {
    double bass0=rms(1,0,80,1e-5,NULL),bass1=rms(1,255,80,1e-5,NULL);
    double mid0=rms(2,0,700,1e-5,NULL),mid1=rms(2,255,700,1e-5,NULL);
    double treb0=rms(3,0,5000,1e-5,NULL),treb1=rms(3,255,5000,1e-5,NULL);
    double pres0=rms(4,0,5000,1e-5,NULL),pres1=rms(4,255,5000,1e-5,NULL);
    printf("EQ full/min RMS: BASS %.6g MID %.6g TREB %.6g PRES %.6g\n",bass1/bass0,mid1/mid0,treb1/treb0,pres1/pres0);
    CHECK(bass1>bass0*2); CHECK(mid1>mid0*1.2); CHECK(treb1>treb0*2); CHECK(pres1>pres0*1.05);
    double ta,tb;
    double ma=rms(5,64,1000,0.003,&ta),mb=rms(5,255,1000,0.003,&tb);
    printf("MAST: RMS %.6g -> %.6g THD %.6g -> %.6g\n",ma,mb,ta,tb);
    CHECK(mb>ma*2);
    CHECK(fabs(tb-ta)>0.1);
    double la=rms(6,128,1000,0.0001,&ta),lb=rms(6,255,1000,0.0001,&tb);
    printf("LEVL post-amp ratio %.9g, THD difference %.9g\n",lb/la,fabs(tb-ta));
    CHECK(fabs(lb/la-(255.0/128)*(255.0/128))<0.001); CHECK(fabs(tb-ta)<0.0001);
    for(int p=0;p<=6;p+=p==0?5:1) CHECK(rms(p,0,1000,0.1,NULL)==0);
    SAB_jcm800_tst a,b,c; setup(&a,-1,0); setup(&b,-1,0); setup(&c,-1,0);
    unsigned rng=87654321;
    double peak=0,delta=0; float prev=0;
    for(int n=0;n<300000;n++) {
        rng=1664525U*rng+1013904223U;
        if(n%97==0) for(int p=0;p<8;p++) {
            rng=1664525U*rng+1013904223U;
            a.intercom_parameters_aun[p].value_u8=b.intercom_parameters_aun[p].value_u8=(uint8_t)(rng>>24);
        }
        float x=((float)(rng>>8)/8388608.0f-1)*SCALE;
        if(n%997==0) x=NAN;
        if(n%991==0) x=INFINITY;
        if(n%983==0) x=-3.4e38f;
        float y=SAB_jcm800_process(&a,x)/SCALE;
        CHECK(isfinite(y)); CHECK(fabsf(y)<1);
        CHECK(y==SAB_jcm800_process(&b,x)/SCALE);
        CHECK(SAB_jcm800_process(&c,0)==0);
        if(fabs(y)>peak) peak=fabs(y);
        if(fabs(y-prev)>delta) delta=fabs(y-prev);
        prev=y;
    }
    printf("STRESS: peak %.9g max delta %.9g guard hits %u\n",peak,delta,a.guard_hits);
    /* The 2x reconstruction filters reduce the broadband peaks; the limiter
     * must still engage repeatedly on this full-scale stress sequence. */
    CHECK(a.guard_hits>35000 && a.guard_hits<50000);
    double tail=0;
    for(int n=0;n<192000;n++) {
        float y=SAB_jcm800_process(&a,0)/SCALE; CHECK(isfinite(y));
        if(n>=144000 && fabs(y)>tail) tail=fabs(y);
    }
    printf("STRESS tail 3-4s peak %.9g\n",tail); CHECK(tail<1e-6);
    /* Every byte reaches a stable endpoint, including all LOW nonzero bytes. */
    for(int raw=0;raw<256;raw++) {
        for(int p=0;p<8;p++) a.intercom_parameters_aun[p].value_u8=(uint8_t)raw;
        for(int n=0;n<4096;n++) {
            float y=SAB_jcm800_process(&a,0.1f*SCALE*sinf(n*0.13f))/SCALE;
            CHECK(isfinite(y)); CHECK(fabsf(y)<=0.99f);
        }
        CHECK(a.smooth[0]==raw && a.smooth[1]==raw && a.smooth[2]==raw && a.smooth[3]==raw);
        if(raw) CHECK(a.low==1);
    }
    for(int polarity=-1;polarity<=1;polarity+=2) {
        setup(&a,-1,0);
        for(int p=0;p<7;p++) a.intercom_parameters_aun[p].value_u8=255;
        double dc=0;
        for(int n=0;n<144000;n++) {
            float y=SAB_jcm800_process(&a,polarity*0.5f*SCALE)/SCALE;
            CHECK(isfinite(y));
            if(n>=120000 && fabs(y)>dc) dc=fabs(y);
        }
        printf("DC %+dFS/2 steady peak %.9g guards %u\n",polarity,dc,a.guard_hits);
        CHECK(dc<2e-6);
    }
    for(int low=0;low<2;low++) {
        setup(&a,-1,0);
        for(int p=0;p<7;p++) a.intercom_parameters_aun[p].value_u8=255;
        a.intercom_parameters_aun[7].value_u8=(uint8_t)low;
        for(int hz=80;hz<=5000;hz=hz==80?1000:hz==1000?5000:5001)
            for(int n=0;n<24000;n++) {
                float y=SAB_jcm800_process(&a,(float)(SCALE*0.999*sin(6.283185307179586*hz*n/48000)))/SCALE;
                CHECK(isfinite(y)); CHECK(fabsf(y)<=0.99f);
            }
    }
    SAB_jcm800_init(&a); CHECK(SAB_jcm800_process(&a,0)==0);
    puts("PASS all control bytes, exact zero endpoints, changing controls, independent instances, nonfinite/extreme handling, DC rejection, full-scale overload and output guard");
    return 0;
}''')


    def test_bright_and_miller_networks(self):
        body=r'''
int main(void) {
    SAB_jcm800_tst s; SAB_jcm800_init(&s);
    for(int low=0;low<2;low++) for(int raw=0;raw<256;raw++) {
        s.intercom_parameters_aun[7].value_u8=(uint8_t)low;
        s.intercom_parameters_aun[0].value_u8=(uint8_t)raw;
        for(int n=0;n<4096;n++) (void)SAB_jcm800_process(&s,0);
        SAB_biquad_tst *f=&s.gain_network;
        printf("GAIN%d %d %.9g %.9g %.9g %.9g %.9g\n",low,raw,f->b0,f->b1,f->b2,f->a1,f->a2);
    }
    SAB_biquad_tst *f=&s.interstage;
    printf("MILLER 0 %.9g %.9g %.9g %.9g %.9g\n",f->b0,f->b1,f->b2,f->a1,f->a2);
    return 0;
}'''
        import cmath, math
        for opt in (False,True):
            out=compile_run(PRELUDE+body,opt,effect='jcm800',shared=True)
            error=0
            for line in out.splitlines():
                fields=line.split(); name=fields[0]; raw=int(fields[1]); b0,b1,b2,a1,a2=map(float,fields[2:])
                for hz in (80,250,1000,5000,10000,18000):
                    z=cmath.exp(-2j*math.pi*hz/48000)
                    actual=(b0+b1*z+b2*z*z)/(1+a1*z+a2*z*z)
                    ss=1j*96000*math.tan(math.pi*hz/48000)
                    if name.startswith('GAIN'):
                        lo=1e6*(81**(raw/255)-1)/80; up=max(1,1e6-lo)
                        rs=0 if name=='GAIN1' else 38000
                        expected=lo/(rs+lo+470000/(1+ss*470000*470e-12)+up/(1+ss*up*1e-9))
                    else:
                        zl=1/(1/470000+ss*76e-12)
                        series=470000/(1+ss*470000*470e-12)
                        expected=zl/(88000+series+zl)*(1028000/940000)
                    error=max(error,abs(actual-expected)/max(abs(expected),1e-8))
            print(f'BRIGHT/MILLER {"O2" if opt else "Od"} max complex relative error {error:.7g}')
            self.assertLess(error,0.01)  # Single-precision shared BLT, including near-zero gain.

    def test_passive_stack(self):
        # AC nodal solve uses complex admittances, NOT the C companion model.
        def solve(a, b):
            a = [list(row)+[v] for row, v in zip(a, b)]
            for k in range(len(b)):
                p=max(range(k,len(b)), key=lambda i: abs(a[i][k]))
                a[k],a[p]=a[p],a[k]
                d=a[k][k]; a[k]=[v/d for v in a[k]]
                for i in range(len(b)):
                    if i!=k:
                        d=a[i][k]; a[i]=[x-d*y for x,y in zip(a[i],a[k])]
            return [row[-1] for row in a]
        def reference(bass, mid, treble, omega):
            # Separately implemented from the schematic, not this C model.
            return tone_response(omega/(2*math.pi),
                                 (81**(bass/255)-1)/80, mid/255, treble/255)
        body=r'''
int main(void) {
    SAB_jcm800_tst s; SAB_jcm800_init(&s);
    for(int raw=0;raw<264;raw++) {
        int b=raw<256?raw:((raw-256)&1?255:0);
        int m=raw<256?255-raw:((raw-256)&2?255:0);
        int t=raw<256?(raw*73)%256:((raw-256)&4?255:0);
        s.intercom_parameters_aun[1].value_u8=(uint8_t)b;
        s.intercom_parameters_aun[2].value_u8=(uint8_t)m;
        s.intercom_parameters_aun[3].value_u8=(uint8_t)t;
        for(int n=0;n<16000;n++) (void)SAB_jcm800_process(&s,0);
        printf("STACK %d %d %d",b,m,t);
        for(int i=0;i<3;i++) for(int j=0;j<3;j++) printf(" %.9g",s.stack_a[i][j]);
        for(int i=0;i<3;i++) printf(" %.9g",s.stack_b[i]);
        for(int i=0;i<3;i++) printf(" %.9g",s.stack_c[i]);
        printf(" %.9g %.9g\n",s.stack_d,s.internal_fs);
    }
    return 0;
}'''
        import math
        for opt in (False, True):
            output=compile_run(PRELUDE+body,opt,effect='jcm800',shared=True)
            max_error=0
            lines=output.splitlines(); self.assertEqual(len(lines),264)
            for line in lines:
                vals=line.split(); b,m,t=map(int,vals[1:4]); v=list(map(float,vals[4:]))
                aa=[v[3*i:3*i+3] for i in range(3)]; bb=v[9:12]; cc=v[12:15]; d,fs=v[15:]
                for hz in (30,80,250,700,1500,5000,10000,16000):
                    z=complex(math.cos(2*math.pi*hz/fs),math.sin(2*math.pi*hz/fs))
                    state=solve([[z*(i==j)-aa[i][j] for j in range(3)] for i in range(3)],bb)
                    actual=d+sum(x*y for x,y in zip(cc,state))
                    expected=reference(b,m,t,2*fs*math.tan(math.pi*hz/fs))
                    error=abs(actual-expected)/max(abs(expected),1e-8)
                    max_error=max(max_error,error)
            print(f'STACK {"O2" if opt else "Od"}: 264 settings x8 frequencies max complex relative error {max_error:.7g}')
            self.assertLess(max_error,0.005)

if __name__=='__main__':
    unittest.main(verbosity=2)
