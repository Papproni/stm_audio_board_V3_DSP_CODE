#include "SAB_capture.h"
#include "SAB_fx_block.h"
#include "SAB_tanh_lookup.h"
#ifndef SAB_FX_MANAGER_RATE_ONLY
#define SAB_FX_MANAGER_RATE_ONLY
#endif
#include "SAB_fx_manager.h"

#define CAPTURE_MODEL_RATE 96000.0f
#define CAPTURE_DRIVE 570.939043f
#define CAPTURE_BIAS (-0.106957258f)
#define CAPTURE_GAIN 0.192321033f

/* Stinging Sun sweep fit, in CMSIS plus-feedback order. The 232-sample
 * loopback lag used to align the recordings is not part of the effect. */
static const float pre_sos[SAB_CAPTURE_PRE_STAGES][5] = {
    {0.977601723f, -0.977601723f, 0.0f,         0.955203446f,  0.0f},
    {1.010508018f, -1.992120847f, 0.981755745f, 1.992120847f, -0.992263763f},
    {0.788660797f,  0.788660797f, 0.0f,        -0.577321594f,  0.0f},
};
static const float post_sos[SAB_CAPTURE_POST_STAGES][5] = {
    {0.995347848f, -0.995347848f, 0.0f,         0.990695696f,  0.0f},
    {0.987288587f, -1.958130604f, 0.971275692f, 1.958130604f, -0.958564279f},
    {0.904046118f, -1.759949229f, 0.862869597f, 1.759949229f, -0.766915715f},
    {0.004697026f,  0.009394052f, 0.004697026f, 1.796987876f, -0.815775979f},
};

static void capture_init_filter(SAB_biquad_tst *f, const float model[5])
{
    float coefs[5];
    SAB_biquad_retarget(coefs, model, CAPTURE_MODEL_RATE, (float)SAB_EFFECT_SAMPLE_RATE_HZ);
    *f = (SAB_biquad_tst){coefs[0], coefs[1], coefs[2], -coefs[3], -coefs[4], 0.0f, 0.0f};
}

/* LEVL is output trim only; 128 is the measured fit's nominal gain. */
static float capture_level(const SAB_capture_tst *self)
{
    return CAPTURE_GAIN * ((float)self->intercom_parameters_aun[0].value_u8 / 128.0f);
}

void SAB_capture_init(SAB_capture_tst *self)
{
    strcpy(self->intercom_fx_data.name, "Capture");
    self->intercom_fx_data.color[0] = 45;
    self->intercom_fx_data.color[1] = 190;
    self->intercom_fx_data.color[2] = 185;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "LEVL", PARAM_TYPE_POT, 128);
    add_parameter(&self->intercom_parameters_aun[1], "PRE", PARAM_TYPE_POT, 128);
    for (unsigned i = 2U; i < NUM_OF_MAX_PARAMS; ++i)
        add_parameter(&self->intercom_parameters_aun[i], "NONE", PARAM_TYPE_UNUSED, 0);
    for (unsigned i = 0U; i < SAB_CAPTURE_PRE_STAGES; ++i)
        capture_init_filter(&self->pre[i], pre_sos[i]);
    for (unsigned i = 0U; i < SAB_CAPTURE_POST_STAGES; ++i)
        capture_init_filter(&self->post[i], post_sos[i]);
    self->pre_gain = 1.0f;
    self->level = capture_level(self);
    self->level_slew = 1.0f - expf(-1.0f / (0.008f * (float)SAB_EFFECT_SAMPLE_RATE_HZ));
}

void SAB_capture_process_block(void *state, const float *input, float *output, unsigned count)
{
    SAB_capture_tst *self = state;
    const float target = capture_level(self);
    const float center = SAB_tanh_lookup(CAPTURE_BIAS);
    const float pre_target = SAB_capture_pre_target(self->intercom_parameters_aun[1].value_u8);
    float pre_gain = self->pre_gain;
    for (unsigned i = 0U; i < count; ++i) {
        float x = input[i];
        uint32_t bits;
        memcpy(&bits, &x, sizeof(bits));
        /* Prevent a preceding effect's nonfinite sample from poisoning state. */
        if ((bits & 0x7FFFFFFFU) >= 0x7F800000U) x = 0.0f;
        else if (x > 1.0f) x = 1.0f;
        else if (x < -1.0f) x = -1.0f;
        pre_gain += (pre_target - pre_gain) * self->level_slew;
        if (fabsf(pre_target - pre_gain) < 0.00002f) pre_gain = pre_target;
        output[i] = pre_gain * x;
    }
    self->pre_gain = pre_gain;
    for (unsigned i = 0U; i < SAB_CAPTURE_PRE_STAGES; ++i)
        SAB_biquad_process_block(&self->pre[i], output, output, count);
    for (unsigned i = 0U; i < count; ++i)
        output[i] = SAB_tanh_lookup(CAPTURE_DRIVE * output[i] + CAPTURE_BIAS) - center;
    for (unsigned i = 0U; i < SAB_CAPTURE_POST_STAGES; ++i)
        SAB_biquad_process_block(&self->post[i], output, output, count);
    float level = self->level;
    for (unsigned i = 0U; i < count; ++i) {
        level += (target - level) * self->level_slew;
        if (fabsf(target - level) < 0.00002f) level = target;
        const float y = level * output[i];
        output[i] = fminf(0.99999994f, fmaxf(-1.0f, y));
    }
    self->level = level;
}

float SAB_capture_process(SAB_capture_tst *self, float input_f32)
{
    return SAB_fx_process_pcm_sample(self, SAB_capture_process_block, input_f32, SAB_FX_UNIT);
}

void SAB_capture_delete(SAB_capture_tst *self)
{
    (void)self;
}
