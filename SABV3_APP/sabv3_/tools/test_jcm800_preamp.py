"""Preamp-only simplification: no power coloring and linear output controls."""
import unittest
from test_jcm800_runtime import ROOT,PRELUDE,compile_run

PRESENCE=r'''
int main(void){
    SAB_jcm800_tst a,b;SAB_jcm800_init(&a);SAB_jcm800_init(&b);
    a.intercom_parameters_aun[4].value_u8=0;
    b.intercom_parameters_aun[4].value_u8=255;
    double max_delta=0;
    for(int n=0;n<24000;n++){
        float x=(float)(0.03*SCALE*sin(6.283185307179586*5000*n/48000));
        float y=SAB_jcm800_process(&a,x),z=SAB_jcm800_process(&b,x);
        if(fabs(y-z)>max_delta)max_delta=fabs(y-z);
    }
    CHECK(a.intercom_parameters_aun[4].type_en==PARAM_TYPE_POT);
    CHECK(strcmp(a.intercom_parameters_aun[4].name,"PRES")==0);
    CHECK(strcmp(a.intercom_parameters_aun[5].name,"MAST")==0);
    CHECK(strcmp(a.intercom_parameters_aun[6].name,"LEVL")==0);
    CHECK(strcmp(a.intercom_parameters_aun[7].name,"LOW")==0);
    CHECK(max_delta>0);
    puts("PASS PRES slot is active and following saved control indices unchanged");
    return 0;
}
'''

LINEAR=r'''
static double tone(int level,double *thd){
    SAB_jcm800_tst s;SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=160;
    s.intercom_parameters_aun[5].value_u8=255;
    s.intercom_parameters_aun[6].value_u8=(uint8_t)level;
    double re[6]={0},im[6]={0},energy=0;
    for(int n=0;n<48000;n++){
        double ph=6.283185307179586*1000*n/48000;
        double y=SAB_jcm800_process(&s,(float)(0.00001*SCALE*sin(ph)))/SCALE;
        if(n>=24000){energy+=y*y;for(int h=1;h<=5;h++){re[h]+=y*cos(h*ph);im[h]+=y*sin(h*ph);}}
    }
    double f=re[1]*re[1]+im[1]*im[1],sum=0;
    for(int h=2;h<=5;h++)sum+=re[h]*re[h]+im[h]*im[h];
    *thd=sqrt(sum/f);CHECK(s.guard_hits==0);return sqrt(energy/24000);
}
int main(void){
    double t1,t2;
    double a=tone(128,&t1),b=tone(255,&t2);
    double level=(255.0/128)*(255.0/128);
    printf("LEVL post-power ratio %.9g expected %.9g; THD %.8g/%.8g\n",b/a,level,t1,t2);
    CHECK(fabs((b/a)/level-1)<2e-5);
    CHECK(fabs(t1-t2)<2e-5);
    puts("PASS LEVL is post-power linear gain; distortion unchanged");
    return 0;
}
'''

LOUDNESS=r'''
int main(void){
    SAB_jcm800_tst s;SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=220;
    s.intercom_parameters_aun[5].value_u8=255;
    s.intercom_parameters_aun[6].value_u8=128;
    double input_energy=0,output_energy=0;
    for(int n=0;n<48000;n++){
        double x=0.06*sin(6.283185307179586*1000*n/48000);
        double y=SAB_jcm800_process(&s,(float)(SCALE*x))/SCALE;
        if(n>=24000){input_energy+=x*x;output_energy+=y*y;}
    }
    double ratio=sqrt(output_energy/input_energy);
    printf("PREAMP output/input RMS ratio %.6g\n",ratio);
    CHECK(ratio>=0.5);
    CHECK(s.guard_hits==0);
    return 0;
}'''

EARLY_OVERDRIVE=r'''
int main(void){
    SAB_jcm800_tst s;SAB_jcm800_init(&s);
    s.intercom_parameters_aun[0].value_u8=160;
    s.intercom_parameters_aun[5].value_u8=255;
    s.intercom_parameters_aun[6].value_u8=128;
    double re[6]={0},im[6]={0};
    for(int n=0;n<48000;n++){
        double ph=6.283185307179586*1000*n/48000;
        double y=SAB_jcm800_process(&s,(float)(0.01*SCALE*sin(ph)))/SCALE;
        if(n>=24000) for(int h=1;h<=5;h++){
            re[h]+=y*cos(h*ph);im[h]+=y*sin(h*ph);
        }
    }
    double fundamental=re[1]*re[1]+im[1]*im[1],harmonics=0;
    for(int h=2;h<=5;h++)harmonics+=re[h]*re[h]+im[h]*im[h];
    double thd=sqrt(harmonics/fundamental);
    printf("default GAIN at 0.01FS: THD %.6g\n",thd);
    CHECK(thd>0.04);
    CHECK(s.guard_hits==0);
    return 0;
}'''


class JCM800PreampTests(unittest.TestCase):
    def test_presence_control_is_active(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):print(compile_run(PRELUDE+PRESENCE,optimized))

    def test_output_level_is_linear_after_power_stage(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):print(compile_run(PRELUDE+LINEAR,optimized))

    def test_preamp_output_is_not_under_scaled(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):print(compile_run(PRELUDE+LOUDNESS,optimized))

    def test_overdrive_begins_at_lower_input_level(self):
        for optimized in (False,True):
            with self.subTest(optimized=optimized):print(compile_run(PRELUDE+EARLY_OVERDRIVE,optimized))

    def test_full_amp_power_and_presence_path(self):
        source=(ROOT/'SAB_effects/Src/SAB_jcm800.c').read_text()
        header=(ROOT/'SAB_effects/Inc/SAB_jcm800.h').read_text()
        self.assertIn('const float raw=2.0f*x;',source)
        self.assertIn('presence_low',source)
        self.assertIn('s->sag',source)
        self.assertIn('return 1.25f*tanhf(0.8f*input);',source)
        self.assertIn('SAB_aa_stage_process(&s->nonlinear_aa[3],v,aa_output_limiter,NULL)',source)
        self.assertIn('presence_gain',header)
        self.assertIn('JCM800_SAMPLE_RATE 48000.0f',source)
        self.assertNotIn('JCM800_OS',source)
        self.assertNotIn('arm_biquad_cascade_df2T_f32',source)
        self.assertNotIn('triode_lut',source)
        self.assertNotIn('triode_integral',source)
        self.assertNotIn('for(unsigned phase=',source)

    def test_fixed_rate_uses_three_finite_tube_shapers_per_input(self):
        source=(ROOT/'SAB_effects/Src/SAB_jcm800.c').read_text()
        self.assertEqual(source.count('SAB_aa_stage_process('),4) # three preamp stages + output limiter
        self.assertIn('return tube_shape(stage, input);',source)
        self.assertIn('tanhf(',source)
        self.assertIn('SAB_jcm800_process',source)


if __name__=='__main__':unittest.main(verbosity=2)
