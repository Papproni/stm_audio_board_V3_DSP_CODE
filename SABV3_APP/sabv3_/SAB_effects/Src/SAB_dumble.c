/* Original algorithm, not a circuit simulation or captured amplifier. */
#include "SAB_dumble.h"
#include "SAB_fx_block.h"

#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

#define DUMBLE_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)

static float bounded(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

/* Bounded rational soft saturation; C1 at +/-3, unity slope at zero. */
static float soft(float x)
{
    x = bounded(x, -3.0f, 3.0f);
    return x * (27.0f + x*x) / (27.0f + 9.0f*x*x);
}

/* Output saturator: exact unity below the knee, continuous slope at the knee,
 * smooth rational approach to the ceiling. Keeps reconstruction ringing below
 * the base-rate hard guard instead of letting that guard chop peaks. */
static float saturate(float x, float knee, float ceiling)
{
    float a = fabsf(x);
    if (a <= knee) return x;
    float d = a - knee, span = ceiling - knee;
    float y = knee + d * span / (span + d);
    return x < 0.0f ? -y : y;
}

/* The six positions increase bandwidth clockwise. All designs run at init. */
static const float low_hz[6] = {180.0f, 130.0f, 95.0f, 65.0f, 45.0f, 30.0f};
static const float high_hz[6] = {2500.0f, 3500.0f, 5000.0f, 7500.0f, 12000.0f, 16000.0f};

static float tone_amount(float raw)
{
    /* Neutral exactly at byte 128. Endpoints -6 dB / +6 dB basis blend. */
    return raw < 128.0f ? (raw-128.0f)*(0.5f/128.0f) : (raw-128.0f)/127.0f;
}

static void read_controls(SAB_dumble_tst *self)
{
    for (unsigned i=0; i<12; ++i) {
        float raw = self->intercom_parameters_aun[i].value_u8;
        const float target = i >= 8 ? (raw != 0.0f ? 1.0f : 0.0f) : raw;
        if (target != self->target[i]) self->controls_settled = 0U;
        self->target[i] = target;
    }
}

static inline unsigned slew_value(float *value, float target)
{
    const float old = *value;
    *value += (0.00208f * SAB_EFFECT_LEGACY_RATE_RATIO) * (target - old);
    return *value != old;
}

static unsigned slew_filter(SAB_biquad_tst *f, const float c[5])
{
    /* CMSIS coefficients have inverted feedback signs. Convex interpolation
     * of these stable, low-Q denominators stays within the stability triangle.
     * Named fields avoid pointer arithmetic across separate struct members. */
    unsigned moving = slew_value(&f->b0, c[0]);
    moving |= slew_value(&f->b1, c[1]);
    moving |= slew_value(&f->b2, c[2]);
    moving |= slew_value(&f->a1, -c[3]);
    return moving | slew_value(&f->a2, -c[4]);
}

static void slew_controls(SAB_dumble_tst *self)
{
    unsigned moving = 0U;
    for (unsigned i = 0; i < 12U; ++i)
        moving |= slew_value(&self->smooth[i], self->target[i]);
    const unsigned lo = ((unsigned)self->target[5] * 6U) >> 8;
    const unsigned hi = ((unsigned)self->target[6] * 6U) >> 8;
    moving |= slew_filter(&self->low, self->low_table[lo]);
    moving |= slew_filter(&self->high, self->high_table[hi]);
    const float *p = self->smooth;
    self->bass_mix = tone_amount(p[1]) + 0.7f * p[9];
    self->mid_mix = tone_amount(p[2]) + 0.2f * p[9];
    self->treble_mix = tone_amount(p[3]) + 0.6f * p[8];
    self->presence_mix = tone_amount(p[4]);
    self->cab_mix = p[11];
    const float gain = p[0] / 255.0f;
    self->drive = (1.0f + 7.0f * gain * gain) * (1.0f + p[10]);
    self->makeup = 1.0f / (1.0f + 0.8f * gain + 0.3f * p[10]);
    self->volume = p[7] / 128.0f;
    /* Stop only when every smoother reaches a floating-point fixed point. */
    self->controls_settled = !moving;
}

void SAB_dumble_init(SAB_dumble_tst *self)
{
    /* Do not erase the callbacks already installed by the manager. */
    memset((char*)self + offsetof(SAB_dumble_tst, intercom_fx_data), 0,
           sizeof(*self) - offsetof(SAB_dumble_tst, intercom_fx_data));
    strcpy(self->intercom_fx_data.name, "Dumble");
    self->intercom_fx_data.color[0] = 212;
    self->intercom_fx_data.color[1] = 175;
    self->intercom_fx_data.color[2] = 55;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "GAIN", PARAM_TYPE_POT, 32);
    add_parameter(&self->intercom_parameters_aun[1], "BASS", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[2], "MID", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[3], "TREB", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[4], "PRES", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[5], "LOW", PARAM_TYPE_POT, 192);
    add_parameter(&self->intercom_parameters_aun[6], "HIGH", PARAM_TYPE_POT, 192);
    add_parameter(&self->intercom_parameters_aun[7], "VOL", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[8], "BRIT", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[9], "DEEP", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[10], "FET", PARAM_TYPE_BTN, 0);
    add_parameter(&self->intercom_parameters_aun[11], "CAB", PARAM_TYPE_BTN, 0);
    read_controls(self);
    memcpy(self->smooth, self->target, sizeof(self->smooth));
    for (unsigned i=0; i<6; ++i) {
        SAB_biquad_coeffs(self->low_table[i], SAB_BIQUAD_HPF, DUMBLE_FS, low_hz[i], 0.7071f, 0.0f);
        SAB_biquad_coeffs(self->high_table[i], SAB_BIQUAD_LPF, DUMBLE_FS, high_hz[i], 0.7071f, 0.0f);
    }
    /* Parallel residuals from fixed +6 dB filters: no tone redesign in process. */
    SAB_biquad_set_lowshelf(&self->bass, DUMBLE_FS, 150.0f, 6.0f);
    SAB_biquad_set_peak(&self->mid, DUMBLE_FS, 750.0f, 0.7f, 6.0f);
    SAB_biquad_set_highshelf(&self->treble, DUMBLE_FS, 2500.0f, 6.0f);
    SAB_biquad_set_highshelf(&self->presence, (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ), 3500.0f, 6.0f);
    SAB_biquad_set_lpf(&self->cab, (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ), 4500.0f, 0.7071f);
    SAB_biquad_set_lpf(&self->interstage, (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ), 9000.0f, 0.7071f);
    /* TPT one-pole complementary split, not a second biquad designer.
     * High + low reconstruct the input exactly in the linear limit. */
    const float split_g = tanf(3.14159265358979323846f * 180.0f / (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ));
    self->bass_split_g = split_g / (1.0f + split_g);
    self->body_bias = soft(0.035f);
    self->edge_bias = soft(0.12f);
    SAB_biquad_set_hpf(&self->low, DUMBLE_FS, 45.0f, 0.7071f);
    SAB_biquad_set_lpf(&self->high, DUMBLE_FS, 12000.0f, 0.7071f);
    SAB_biquad_set_hpf(&self->dc, DUMBLE_FS, 20.0f, 0.7071f);
    /* 2x linear interpolation plus 4th-order Butterworth reconstruction
     * and anti-alias lowpasses, both at 18 kHz / 96 kHz. */
    for (unsigned i=0; i<2; ++i) {
        float q = i == 0 ? 0.5411961f : 1.3065630f;
        SAB_biquad_set_lpf(&self->up[i], (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ), 18000.0f, q);
        SAB_biquad_set_lpf(&self->down[i], (2.0f * (float)SAB_EFFECT_SAMPLE_RATE_HZ), 18000.0f, q);
    }
}

void SAB_dumble_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_dumble_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input = block_in[frame];
        /* Poll at 1.5 kHz; smooth gains/mixes and stepped-filter coefficients
         * every sample (~10 ms). No trigonometry, pow or allocation here. */
        if ((self->control_tick++ & 31U) == 0U) read_controls(self);
        if (!self->controls_settled) slew_controls(self);
        /* Non-finite upstream samples must not poison the recursive state. */
        float x = isfinite(input) ? bounded(input, -8.0f, 8.0f) : 0.0f;
        x = SAB_biquad_process(&self->low, x);
        float bass = SAB_biquad_process(&self->bass, x)-x;
        float mid = SAB_biquad_process(&self->mid, x)-x;
        float treble = SAB_biquad_process(&self->treble, x)-x;
        x += self->bass_mix*bass + self->mid_mix*mid + self->treble_mix*treble;
        x = SAB_biquad_process(&self->high, x);
        const float drive = self->drive;
        const float makeup = self->makeup;
        float out = 0.0f;
        for (unsigned phase=0; phase<2; ++phase) {
            float v = phase == 0 ? 0.5f*(self->previous+x) : x;
            for (unsigned i=0; i<2; ++i) v = SAB_biquad_process(&self->up[i],v);
            const float split = (v-self->bass_split_state)*self->bass_split_g;
            const float body = split+self->bass_split_state;
            self->bass_split_state = body+split;
            const float edge = v-body;
            /* Give low fundamentals more swing before compression, while mids
             * develop a rounded, asymmetric knee. No delayed dry bypass/crossover. */
            v = 2.2f*(soft(body*drive/2.2f + 0.035f)-self->body_bias)
              + 1.1f*(soft(edge*drive/1.1f + 0.12f)-self->edge_bias);
            v = SAB_biquad_process(&self->interstage, v)*makeup;
            /* Keep the pick transient: subtle recovery, not a heavy sag gate. */
            float level = fabsf(body*drive);
            self->envelope += (level > self->envelope ? 0.0035f : 0.00013f)*(level-self->envelope);
            if (self->envelope > 0.6f) v /= 1.0f + 0.035f*(self->envelope-0.6f);
            v += self->presence_mix*(SAB_biquad_process(&self->presence,v)-v);
            /* Include presence/volume overload INSIDE the oversampled power knee.
             * The final int32 guard is now a safety net, not the drive sound. */
            v = 0.9f*soft((v*self->volume)/0.9f);
            v += self->cab_mix*(SAB_biquad_process(&self->cab,v)-v);
            /* Final soft ceiling INSIDE the oversampled path, before decimation:
             * Butterworth reconstruction and the DC blocker ring on saturated
             * plateaus; rounding peaks here keeps their overshoot under the
             * base-rate guard so it never hard-chops audible samples. */
            v = saturate(v, 0.75f, 0.85f);
            for (unsigned i=0; i<2; ++i) v = SAB_biquad_process(&self->down[i],v);
            out = v;
        }
        self->previous = x;
        out = SAB_biquad_process(&self->dc, out);

        /* VOL above unity can still push past the oversampled ceiling. Round the
         * overshoot with a soft knee HERE (before the DC blocker has a chance to
         * ring on hard steps) so the ±0.99 boundary below never hard-chops an
         * audible sample; it stays a never-should-fire safety guard. */
        out = saturate(out, 0.90f, 0.99f);
        block_out[frame] = bounded(out, -0.99f, 0.99f);
    }
}

float SAB_dumble_process(SAB_dumble_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_dumble_process_block, input, SAB_FX_UNIT);
}

void SAB_dumble_delete(SAB_dumble_tst *self)
{
    (void)self; /* All state is inline; the manager owns/free()s the struct. */
}
