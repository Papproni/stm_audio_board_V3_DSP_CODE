"""Behavioral regressions for a CPU-sized full JCM800 amp model."""
import unittest
from test_jcm800_runtime import PRELUDE, compile_run

PRESENCE = r'''
static double rms_at(int presence, int hz) {
    SAB_jcm800_tst s; SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=160;
    s.intercom_parameters_aun[4].value_u8=(uint8_t)presence;
    s.intercom_parameters_aun[5].value_u8=255;
    s.intercom_parameters_aun[6].value_u8=128;
    double e=0;
    for(int n=0;n<48000;n++) {
        double ph=6.283185307179586*hz*n/48000;
        double y=SAB_jcm800_process(&s,(float)(0.000001*SCALE*sin(ph)))/SCALE;
        if(n>=24000)e+=y*y;
    }
    return sqrt(e/24000);
}
int main(void) {
    double p0=rms_at(0,6000)/rms_at(0,1000);
    double p1=rms_at(255,6000)/rms_at(255,1000);
    printf("PRES 6k/1k response %.6g -> %.6g\\n",p0,p1);
    CHECK(p1>p0*1.25);
    return 0;
}'''

MASTER_POWER = r'''
static double measure(int master, double *thd) {
    SAB_jcm800_tst s; SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=160;
    s.intercom_parameters_aun[5].value_u8=(uint8_t)master;
    s.intercom_parameters_aun[6].value_u8=128;
    double re[6]={0},im[6]={0},e=0;
    for(int n=0;n<48000;n++) {
        double ph=6.283185307179586*1000*n/48000;
        double y=SAB_jcm800_process(&s,(float)(0.003*SCALE*sin(ph)))/SCALE;
        if(n>=24000) {
            e+=y*y;
            for(int h=1;h<=5;h++){re[h]+=y*cos(h*ph);im[h]+=y*sin(h*ph);}
        }
    }
    double f=re[1]*re[1]+im[1]*im[1],harm=0;
    for(int h=2;h<=5;h++)harm+=re[h]*re[h]+im[h]*im[h];
    *thd=sqrt(harm/f);
    printf("MAST %d guards %u\\n",master,s.guard_hits);
    CHECK(s.guard_hits==0);
    return sqrt(e/24000);
}
int main(void) {
    double low_thd,high_thd;
    double low=measure(48,&low_thd),high=measure(255,&high_thd);
    double ratio=high/low;
    double linear_ratio=80.0/(pow(81.0,48.0/255)-1.0);
    printf("MAST output ratio %.6g vs linear %.6g; THD %.6g -> %.6g\\n",ratio,linear_ratio,low_thd,high_thd);
    CHECK(ratio>1.0 && ratio<linear_ratio*0.8);
    CHECK(fabs(high_thd-low_thd)>0.005);
    return 0;
}'''

INPUT_DRIVE = r'''
int main(void) {
    SAB_jcm800_tst s;SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=160;
    s.intercom_parameters_aun[5].value_u8=255;
    s.intercom_parameters_aun[6].value_u8=128;
    double re[6]={0},im[6]={0};
    for(int n=0;n<48000;n++) {
        double ph=6.283185307179586*1000*n/48000;
        double y=SAB_jcm800_process(&s,(float)(0.01*SCALE*sin(ph)))/SCALE;
        if(n>=24000) for(int h=1;h<=5;h++){re[h]+=y*cos(h*ph);im[h]+=y*sin(h*ph);}
    }
    double f=re[1]*re[1]+im[1]*im[1],harm=0;
    for(int h=2;h<=5;h++)harm+=re[h]*re[h]+im[h]*im[h];
    double thd=sqrt(harm/f);
    printf("default GAIN, 0.01FS input THD %.6g\\n",thd);
    CHECK(thd>0.10);
    return 0;
}'''

class JCM800FullAmpTests(unittest.TestCase):
    def run_c(self, body):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                print(compile_run(PRELUDE+body, optimized, effect='jcm800', shared=True))

    def test_presence_control_changes_high_frequency_response(self):
        self.run_c(PRESENCE)

    def test_master_drives_the_power_stage(self):
        self.run_c(MASTER_POWER)

    def test_default_gain_reaches_high_gain_breakup(self):
        self.run_c(INPUT_DRIVE)

if __name__ == '__main__':
    unittest.main(verbosity=2)
