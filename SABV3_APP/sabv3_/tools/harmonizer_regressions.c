/* Host-only executable regression harness; never linked into firmware. */
#include "SAB_harmonizer_dsp.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define PI 3.14159265358979323846
#define RATE 48000
static unsigned checks;
static SAB_harmonizer_dsp_tst a,b,c;
static float recorded[24000];
static void check(int condition, unsigned line, const char *expression) {
    ++checks;
    if(!condition) { fprintf(stderr,"FAIL %u: %s\n",line,expression); exit(1); }
}
#define CHECK(x) check(!!(x),__LINE__,#x)
static float tone(unsigned i,double f,unsigned rich) {
    double p=2*PI*f*i/RATE;
    return (float)(rich ? 0.28*sin(p)+0.14*sin(2*p)+0.08*sin(3*p)+0.04*sin(4*p) : 0.5*sin(p));
}
static void run_tone(SAB_harmonizer_dsp_tst *s,double f,unsigned rich,unsigned samples) {
    unsigned i;
    for(i=0;i<samples;i++) {
        float y=SAB_harmonizer_dsp_process(s,tone(i,f,rich));
        CHECK(isfinite(y));
        CHECK(s->analysis_ops_last<=8);
        CHECK(s->stage<=5);
        if(samples>=24000 && i>=samples-24000) recorded[i-(samples-24000)]=y;
    }
}
static double energy(double f) {
    double coefficient=2*cos(2*PI*f/RATE),p=0,q=0; unsigned i;
    for(i=0;i<24000;i++) {
        double w=0.5-0.5*cos(2*PI*i/23999.0);
        double next=recorded[i]*w+coefficient*p-q;
        q=p;p=next;
    }
    return p*p+q*q-coefficient*p*q;
}
static double peak_near(double want,double *value) {
    double f,peak=0,best=0;
    for(f=want-8;f<=want+8;f+=0.25) {
        double e=energy(f);
        if(e>best) { best=e;peak=f; }
    }
    *value=best;
    return peak;
}
static void detection(void) {
    const double frequencies[]={65,73.4162,82.4069,98,110,146.832,164.814,196,220,
        246.942,261.626,329.628,440,659.255,880,987.767,1000};
    unsigned j,rich;double worst=0;
    for(rich=0;rich<2;rich++) for(j=0;j<sizeof(frequencies)/sizeof(frequencies[0]);j++) {
        double error;
        SAB_harmonizer_dsp_init(&a);
        run_tone(&a,frequencies[j],rich,24000);
        error=fabs(a.frequency_hz/frequencies[j]-1);
        printf("detect %s %.3f -> %.3f Hz MIDI %d voiced %u error %.3f%%\n",rich?"rich":"sine",frequencies[j],a.frequency_hz,a.midi_note,a.voiced,100*error);
        CHECK(a.voiced);
        CHECK(error<0.02);
        CHECK(a.midi_note==(int)floor(69+12*log(frequencies[j]/440)/log(2)+0.5));
        CHECK(a.analysis_ops_max==8);
        if(error>worst) worst=error;
    }
    printf("detector worst error %.4f%% across 34 stationary tones\n",100*worst);
}
static void configuration(void) {
    const unsigned natural[]={0,2,4,5,7,9,11};
    const int interval[11][2]={{-6,0},{-4,0},{-3,0},{3,0},{4,0},{5,0},{6,0},{7,0},{3,5},{3,7},{5,8}};
    unsigned note,sharp,minor,pitch,v;
    SAB_harmonizer_dsp_init(&a);
    for(note=0;note<7;note++) for(sharp=0;sharp<2;sharp++)
    for(minor=0;minor<2;minor++) for(pitch=0;pitch<11;pitch++) {
        a.midi_note=61; /* chromatic tie in C; stable-note config path */
        SAB_harmonizer_dsp_configure(&a,note,sharp,minor,pitch,0.3f,1.6f);
        CHECK(a.tonic==(natural[note]+sharp)%12);
        CHECK(a.voice_count==(pitch<8?1u:2u));
        for(v=0;v<a.voice_count;v++) {
            int shift=SAB_harmonizer_interval_semitones(61,(natural[note]+sharp)%12,minor,interval[pitch][v]);
            CHECK(fabs(a.ratios[v]-pow(2,shift/12.0))<2e-7);
        }
    }
    SAB_harmonizer_dsp_configure(&a,999,99,99,999,-2,999);
    CHECK(a.tonic==0 && a.minor==1 && a.pitch_index==10);
    CHECK(a.target_mix==0 && a.target_volume==2);
    SAB_harmonizer_dsp_configure(&a,0,0,0,0,INFINITY,-INFINITY);
    CHECK(a.target_mix==1 && a.target_volume==0);
    SAB_harmonizer_dsp_configure(&a,0,0,0,0,NAN,NAN);
    CHECK(a.target_mix==0 && a.target_volume==0);
}
static void audio(void) {
    const int shifts[11][2]={{-8,0},{-5,0},{-3,0},{3,0},{5,0},{7,0},{8,0},{10,0},{3,7},{3,10},{7,12}};
    unsigned pitch,v,i;
    for(pitch=0;pitch<11;pitch++) {
        SAB_harmonizer_dsp_init(&a);
        SAB_harmonizer_dsp_configure(&a,0,0,0,pitch,1,1);
        run_tone(&a,220,0,48000);
        for(v=0;v<a.voice_count;v++) {
            double e,expected=220*pow(2,shifts[pitch][v]/12.0);
            double peak=peak_near(expected,&e);
            printf("pitch %u voice %u output %.3f expected %.3f Hz energy %.0f\n",pitch,v,peak,expected,e);
            CHECK(fabs(peak-expected)<2);
            CHECK(e>100000);
            CHECK(e>25*energy(220)); /* no dominant unshifted leakage */
        }
        for(i=0;i<24000;i++) CHECK(fabs(recorded[i])<=0.50001);
    }
    /* Source detune survives and chromatic C# tie uses lower C, no correction. */
    {
        const double inputs[]={223,277.1826}; const int delta[]={3,4}; unsigned j;
        for(j=0;j<2;j++) {
            double e,expected=inputs[j]*pow(2,delta[j]/12.0),peak;
            SAB_harmonizer_dsp_init(&a);
            SAB_harmonizer_dsp_configure(&a,0,0,0,3,1,1);
            run_tone(&a,inputs[j],0,48000);
            peak=peak_near(expected,&e);
            printf("detuned/chromatic %.3f shifted %.3f expected %.3f\n",inputs[j],peak,expected);
            CHECK(fabs(peak-expected)<2 && e>100000);
        }
    }
    /* Linear dry/wet and volume endpoints, after control smoothing settles. */
    SAB_harmonizer_dsp_init(&a);
    SAB_harmonizer_dsp_configure(&a,0,0,0,3,0,2);
    for(i=0;i<24000;i++) {
        float x=tone(i,223,0), y=SAB_harmonizer_dsp_process(&a,x);
        if(i>12000) CHECK(fabs(y-2*x)<0.00005);
    }
    SAB_harmonizer_dsp_configure(&a,0,0,0,3,1,0);
    for(i=0;i<24000;i++) {
        float y=SAB_harmonizer_dsp_process(&a,tone(i,223,0));
        if(i>12000) CHECK(fabs(y)<1e-8);
    }
    /* True mixer identity at 0.5: dry and wet from equal internal histories. */
    SAB_harmonizer_dsp_init(&a);b=a;c=a;
    SAB_harmonizer_dsp_configure(&a,0,0,0,8,0,1);
    SAB_harmonizer_dsp_configure(&b,0,0,0,8,1,1);
    SAB_harmonizer_dsp_configure(&c,0,0,0,8,0.5f,1);
    for(i=0;i<24000;i++) {
        float x=tone(i,220,0),dry=SAB_harmonizer_dsp_process(&a,x);
        float wet=SAB_harmonizer_dsp_process(&b,x),mixed=SAB_harmonizer_dsp_process(&c,x);
        CHECK(fabs(mixed-0.5f*(dry+wet))<1e-6);
    }
}
static void lifecycle(void) {
    unsigned i,voiced_noise=0,onset=0;unsigned long random=1234567;
    SAB_harmonizer_dsp_init(&a);
    for(i=0;i<12000;i++) {
        (void)SAB_harmonizer_dsp_process(&a,tone(i,110,0));
        if(a.voiced && !onset) onset=i+1;
    }
    printf("110 Hz cold voiced onset %u samples %.3f ms\n",onset,onset/48.0);
    CHECK(onset>3800 && onset<5500);
    /* New stable input replaces old harmony in bounded time. */
    run_tone(&a,329.628,0,12000);
    CHECK(a.voiced && a.midi_note==64);
    for(i=0;i<12000;i++) {
        float y=SAB_harmonizer_dsp_process(&a,0);
        if(i>10000) CHECK(fabs(y)<1e-12);
    }
    CHECK(a.voiced==0 && a.frequency_hz==0);
    SAB_harmonizer_dsp_init(&b);
    SAB_harmonizer_dsp_init(&a);
    CHECK(memcmp(&a,&b,sizeof(a))==0);
    memset(&a,0xa5,sizeof(a));SAB_harmonizer_dsp_init(&a);
    CHECK(memcmp(&a,&b,sizeof(a))==0);
    c=b;
    for(i=0;i<24000;i++) {
        float x=tone(i,146.832,1);
        float first=SAB_harmonizer_dsp_process(&a,x);
        (void)SAB_harmonizer_dsp_process(&c,tone(i,440,0));
        CHECK(first==SAB_harmonizer_dsp_process(&b,x));
    }
    CHECK(memcmp(&a,&b,sizeof(a))==0);
    CHECK(c.midi_note==69 && a.midi_note==50);
    SAB_harmonizer_dsp_init(&a);
    SAB_harmonizer_dsp_configure(&a,0,0,0,8,1,1);
    for(i=0;i<96000;i++) {
        float x,y;
        random=1664525u*random+1013904223u;
        x=((float)(random&65535u)/32768.0f-1)*0.2f;
        y=SAB_harmonizer_dsp_process(&a,x);
        CHECK(isfinite(y));
        if(i>12000 && a.voiced) ++voiced_noise;
    }
    printf("white noise false-voiced samples %u / 83999\n",voiced_noise);
    CHECK(voiced_noise<2400);
    CHECK(!a.voiced);
    for(i=0;i<24000;i++) {
        float x=i%3==0?NAN:i%3==1?INFINITY:-INFINITY;
        CHECK(isfinite(SAB_harmonizer_dsp_process(&a,x)));
    }
    CHECK(!a.voiced);
    run_tone(&a,220,0,12000);
    for(i=0;i<24000;i++) CHECK(isfinite(SAB_harmonizer_dsp_process(&a,0.1f)));
    CHECK(!a.voiced); /* DC must not be called a note. */
}
static void benchmark(void) {
    unsigned i;clock_t begin;double seconds;volatile float sink=0;
    static float input[4800];
    SAB_harmonizer_dsp_init(&a);
    SAB_harmonizer_dsp_configure(&a,0,0,0,8,1,1);
    for(i=0;i<4800;i++) input[i]=tone(i,220,1);
    begin=clock();
    for(i=0;i<2000000;i++) sink+=SAB_harmonizer_dsp_process(&a,input[i%4800]);
    seconds=(double)(clock()-begin)/CLOCKS_PER_SEC;
    printf("benchmark 2M samples %.3f s, %.0f samples/s, checksum %.5f; analysis max %u/frame count %u; instance %u bytes\n",seconds,2000000/seconds,(double)sink,a.analysis_ops_max,a.completed_frames,(unsigned)sizeof(a));
    CHECK(a.analysis_ops_max==8);
}
int main(void) {
    CHECK(sizeof(a)<=12288);
    configuration();detection();audio();lifecycle();benchmark();
    printf("PASS extensive: %u executed C assertions\n",checks);
    return 0;
}
