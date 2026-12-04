/*THIS FILE IS GENERATED! DO NOT MODIFY!
Generated on: 2024.11.29. */

#include "SAB_mark2c.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include "SAB_biquad.h"
#include <math.h>
#include "arm_math.h"

#define MARK2C_FS ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define MARK2C_PI 3.14159265358979323846f
#define MARK2C_INPUT_HPF_HZ 1.6f
#define MARK2C_COUPLING_HZ 3.4f


void SAB_mark2c_delete( SAB_mark2c_tst* self){
    (void)self;
}

static inline float32_t dB_to_linear(float32_t db)
{
    return powf(10.0f, db / 20.0f);
}


static inline float32_t fast_tanh_f32(float32_t x)
{
    float32_t x2 = x * x;
    return x * (27.0f + x2) / (27.0f + 9.0f * x2);
}
// Update tone stack coefficients if any of TREB/MID/BASS raw changed
static void mark2c_update_tonestack_coeffs(SAB_mark2c_tst* self)
{
    uint8_t treb_raw = self->intercom_parameters_aun[2].value_u8;
    uint8_t mid_raw  = self->intercom_parameters_aun[1].value_u8;
    uint8_t bass_raw = self->intercom_parameters_aun[0].value_u8;

    if (treb_raw == self->last_treb_raw_u8 &&
        mid_raw  == self->last_mid_raw_u8  &&
        bass_raw == self->last_bass_raw_u8) {
        return; // no change
    }

    self->last_treb_raw_u8 = treb_raw;
    self->last_mid_raw_u8  = mid_raw;
    self->last_bass_raw_u8 = bass_raw;

    // Circuit-informed TMB approximation: bass shelf, mid contour, treble shelf.
    SAB_biquad_coeffs(&self->tonestack_coeffs_af32[0], SAB_BIQUAD_LOWSHELF, MARK2C_FS,
                        100.0f, 0.707f, self->bass_db_f32);

    // MID: peaking ~750 Hz
    SAB_biquad_coeffs(&self->tonestack_coeffs_af32[5], SAB_BIQUAD_PEAK, MARK2C_FS,
                        750.0f, 1.0f, self->mid_db_f32);

    // Lead-mode Treble Shift is fixed on because this effect has no shift switch.
    SAB_biquad_coeffs(&self->tonestack_coeffs_af32[10], SAB_BIQUAD_HIGHSHELF, MARK2C_FS,
                        2800.0f, 0.707f, self->treb_db_f32);
}

// Update GEQ biquads if any slider changed
static void mark2c_update_geq_coeffs(SAB_mark2c_tst* self)
{
    uint8_t raw80   = self->intercom_parameters_aun[6].value_u8;
    uint8_t raw240  = self->intercom_parameters_aun[7].value_u8;
    uint8_t raw750  = self->intercom_parameters_aun[8].value_u8;
    uint8_t raw2200 = self->intercom_parameters_aun[9].value_u8;
    uint8_t raw6600 = self->intercom_parameters_aun[10].value_u8;

    if (raw80   == self->last_geq_raw_u8[0] &&
        raw240  == self->last_geq_raw_u8[1] &&
        raw750  == self->last_geq_raw_u8[2] &&
        raw2200 == self->last_geq_raw_u8[3] &&
        raw6600 == self->last_geq_raw_u8[4]) {
        return;
    }

    self->last_geq_raw_u8[0] = raw80;
    self->last_geq_raw_u8[1] = raw240;
    self->last_geq_raw_u8[2] = raw750;
    self->last_geq_raw_u8[3] = raw2200;
    self->last_geq_raw_u8[4] = raw6600;

    // Use Q ≈ 1.0 for all GEQ bands
    SAB_biquad_coeffs(&self->geq_coeffs_af32[0], SAB_BIQUAD_PEAK, MARK2C_FS,
                        80.0f, 1.0f, self->geq_80_db_f32);
    SAB_biquad_coeffs(&self->geq_coeffs_af32[5], SAB_BIQUAD_PEAK, MARK2C_FS,
                        240.0f, 1.0f, self->geq_240_db_f32);
    SAB_biquad_coeffs(&self->geq_coeffs_af32[10], SAB_BIQUAD_PEAK, MARK2C_FS,
                        750.0f, 1.0f, self->geq_750_db_f32);
    SAB_biquad_coeffs(&self->geq_coeffs_af32[15], SAB_BIQUAD_PEAK, MARK2C_FS,
                        2200.0f, 1.0f, self->geq_2200_db_f32);
    SAB_biquad_coeffs(&self->geq_coeffs_af32[20], SAB_BIQUAD_PEAK, MARK2C_FS,
                        6600.0f, 1.0f, self->geq_6600_db_f32);
}

// Update presence shelf biquad if presence changed
static void mark2c_update_presence_coeffs(SAB_mark2c_tst* self)
{
    uint8_t pres_raw = self->intercom_parameters_aun[11].value_u8;
    if (pres_raw == self->last_presence_raw_u8) {
        return;
    }
    self->last_presence_raw_u8 = pres_raw;

    // Presence: high-shelf around 4 kHz
    SAB_biquad_coeffs(self->presence_coeffs_af32, SAB_BIQUAD_HIGHSHELF, MARK2C_FS,
                          4000.0f, 0.7f, self->presence_db_f32);
}

float32_t mark2c_hpf_process(SAB_mark2c_tst* self, float32_t x)
{
    // y[n] = a*(y[n-1] + x[n] - x[n-1])
    float32_t y = self->hpf_a_f32 * (self->hpf_y1_f32 + x - self->hpf_x1_f32);
    self->hpf_x1_f32 = x;
    self->hpf_y1_f32 = y;
    return y;
}

static float32_t mark2c_coupling_process(SAB_mark2c_tst* self, float32_t x,
                                          uint32_t stage)
{
    float32_t y = self->coupling_hpf_a_f32 *
                  (self->coupling_hpf_y1_f32[stage] + x -
                   self->coupling_hpf_x1_f32[stage]);
    self->coupling_hpf_x1_f32[stage] = x;
    self->coupling_hpf_y1_f32[stage] = y;
    return y;
}

float32_t mark2c_tonestack_process(SAB_mark2c_tst* self, float32_t x)
{
    // Update coefficients on knob change
    mark2c_update_tonestack_coeffs(self);

    float32_t out;
    arm_biquad_cascade_df2T_f32(&self->tonestack, &x, &out, 1);
    return out;
}

static float32_t mark2c_tube_stage(SAB_mark2c_tst* self, float32_t x,
                                    float32_t drive)
{
    // Biased triode-like transfer, centered so silence produces no DC.
    return (tanhf(x * drive + 0.15f) - self->triode_bias_out_f32) *
           self->triode_linear_scale_f32;
}

float32_t mark2c_softclip(SAB_mark2c_tst* self, float32_t x)
{
    return mark2c_tube_stage(self, x, 2.5f);
}

#define NORM_ADC_VAL 563647235.0f // Measured max abs value from 24-bit ADC (2^23 = 8388608)
#define ADC_24_NORM   (1.0f / NORM_ADC_VAL)  // 1 / 2^23
float32_t mark2c_asym_clip(SAB_mark2c_tst* self, float32_t x)
{
    return mark2c_tube_stage(self, x * self->lead_drive_f32, 1.8f);
}

typedef struct {
    SAB_mark2c_tst *self;
    float input_gain;
    float drive;
} mark2c_aa_context_t;

static float mark2c_aa_tube(float input, const void *context)
{
    const mark2c_aa_context_t *stage = (const mark2c_aa_context_t*)context;
    return mark2c_tube_stage(stage->self, input * stage->input_gain,
                             stage->drive);
}

static float mark2c_oversampled_tube(SAB_mark2c_tst *self, unsigned slot,
                                     float input, float input_gain, float drive)
{
    const mark2c_aa_context_t context = {self, input_gain, drive};
    return SAB_aa_stage_process(&self->nonlinear_aa[slot], input,
                                mark2c_aa_tube, &context);
}
float32_t mark2c_cathode_soften(SAB_mark2c_tst* self, float32_t x)
{
    // First-order LPF at ~6 kHz:
    // y[n] = a*y[n-1] + (1-a)*x[n]
    float32_t y_lp = self->cf_a_f32 * self->cf_y1_f32
                   + (1.0f - self->cf_a_f32) * x;
    self->cf_y1_f32 = y_lp;

    // Mix dry and low-passed for "softening"
    return y_lp;
}

float32_t mark2c_geq_process(SAB_mark2c_tst* self, float32_t x)
{
    // Update coefficients on slider change
    mark2c_update_geq_coeffs(self);

    float32_t out;
    arm_biquad_cascade_df2T_f32(&self->geq, &x, &out, 1);
    return out;
}

float32_t mark2c_presence_shelf(SAB_mark2c_tst* self, float32_t x)
{
    // Update only if presence knob changed
    mark2c_update_presence_coeffs(self);

    float32_t out;
    arm_biquad_cascade_df2T_f32(&self->presence, &x, &out, 1);
    return out;
}

// Keeley-style compression settings
float32_t MARK2C_envelope_attack = 0.01f;    // Fast attack: ~0.5ms at 48kHz
float32_t MARK2C_envelope_release = 0.10f; // Slow release: ~20ms for sustain
float32_t MARK2C_threshold = 0.15f;          // Threshold (starts compressing around here)
float32_t MARK2C_ratio = 4.0f;               // 2.5:1 ratio (transparent, musical)
float32_t MARK2C_soft_knee = 0.1f;           // Soft knee width in dB
float32_t sound_sample_f32;


// Tunables (start here)
float TP_DRIVE      = 1.0f;   // 2..10  (more = more squish/sat)
float TP_ASYM       = 0.00f;  // 0..0.5 (even harmonics)
float TP_TH         = 0.35f;  // 0.2..0.6 (where squish starts)
float TP_SQUISH     = 2.0f;   // 0..4   (how hard it clamps)
float TP_ENV_ATTACK = 0.08f;  // fast catch
float TP_ENV_REL    = 0.004f; // slower release
float TP_MAKEUP     = 1.10f;  // final level

// Keeley-style: transparent, smooth, adds sustain
float32_t mark2c_envelope_compress(SAB_mark2c_tst* self, float32_t x)
{   
    // 1) simple envelope follower
    float ax = fabsf(x);
    if (ax > self->env) self->env += TP_ENV_ATTACK * (ax - self->env);
    else             self->env += TP_ENV_REL    * (ax - self->env);

    // 2) level-dependent "grid squish" (fast peak rounding)
    // env over threshold => reduce effective drive
    float over = self->env - TP_TH;           // <=0 means no clamp
    float k = 1.0f;
    if (over > 0.0f) {
        // smooth clamp curve, avoids pumping
        k = 1.0f / (1.0f + TP_SQUISH * over);
    }

    float drive = TP_DRIVE * k;

    // 3) asymmetry for tube feel (even harmonics)
    float xa = x + TP_ASYM * x * x;

    // 4) soft clip
    float y = tanhf(drive * xa);

    return y * TP_MAKEUP;
}



// Process Function for SAB_mark2c_tst
void SAB_mark2c_init( SAB_mark2c_tst* self){
    strcpy(self->intercom_fx_data.name, "MarkIIc");
	self->intercom_fx_data.color[0] = 0; 	// R
	self->intercom_fx_data.color[1] = 255;	// G
	self->intercom_fx_data.color[2] = 0;	// B
	self->intercom_fx_data.fx_state_en = FX_STATE_OFF;

	// PARAMS:
    // PAGE1
    
    add_parameter(&self->intercom_parameters_aun[0],  "BASS", PARAM_TYPE_POT, 0);    // Bass
    add_parameter(&self->intercom_parameters_aun[1],  "MIDL", PARAM_TYPE_POT, 128);  // Middle
    add_parameter(&self->intercom_parameters_aun[2],  "TREB", PARAM_TYPE_POT, 204);  // Treble
    add_parameter(&self->intercom_parameters_aun[3],  "PRE", PARAM_TYPE_POT, 128);   // Volume 1
    add_parameter(&self->intercom_parameters_aun[4],  "LDRV", PARAM_TYPE_POT, 255);  // Lead Drive
    add_parameter(&self->intercom_parameters_aun[5], "MAST", PARAM_TYPE_POT, 77);    // Lead Master
    // PAGE2
    add_parameter(&self->intercom_parameters_aun[6],  "80",  PARAM_TYPE_POT, 128);  // GEQ 80 Hz
    add_parameter(&self->intercom_parameters_aun[7],  "240", PARAM_TYPE_POT, 128);  // GEQ 240 Hz
    add_parameter(&self->intercom_parameters_aun[8],  "750", PARAM_TYPE_POT, 128);  // GEQ 750 Hz
    add_parameter(&self->intercom_parameters_aun[9],  "2k2",  PARAM_TYPE_POT, 128); // GEQ 2200 Hz
    add_parameter(&self->intercom_parameters_aun[10],  "6k6", PARAM_TYPE_POT, 128); // GEQ 6600 Hz
    add_parameter(&self->intercom_parameters_aun[11], "PRES", PARAM_TYPE_POT, 179); // Presence
    

    // Approximate the low input/coupling corner; do not remove guitar fundamentals.
    float32_t fc_hp = MARK2C_INPUT_HPF_HZ;
    self->hpf_a_f32 = expf(-2.0f * MARK2C_PI * fc_hp / MARK2C_FS);
    self->hpf_x1_f32 = 0.0f;
    self->hpf_y1_f32 = 0.0f;
    memset(self->coupling_hpf_x1_f32, 0, sizeof(self->coupling_hpf_x1_f32));
    memset(self->coupling_hpf_y1_f32, 0, sizeof(self->coupling_hpf_y1_f32));
    self->coupling_hpf_a_f32 = expf(-2.0f * MARK2C_PI * MARK2C_COUPLING_HZ / MARK2C_FS);
    self->triode_bias_out_f32 = tanhf(0.15f);
    self->triode_linear_scale_f32 = 1.0f /
        (1.0f - self->triode_bias_out_f32 * self->triode_bias_out_f32);
    self->presence_gain_f32 = 1.0f;

    // ----- Tone stack: 3-band -----
    memset(self->tonestack_state_af32, 0, sizeof(self->tonestack_state_af32));
    arm_biquad_cascade_df2T_init_f32(&self->tonestack,
                                     3,
                                     (float32_t*)self->tonestack_coeffs_af32,
                                     (float32_t*)self->tonestack_state_af32);
    self->last_treb_raw_u8 = 255;
    self->last_mid_raw_u8  = 255;
    self->last_bass_raw_u8 = 255;

    // ----- GEQ: 5-band -----
    memset(self->geq_state_af32, 0, sizeof(self->geq_state_af32));
    arm_biquad_cascade_df2T_init_f32(&self->geq,
                                     5,
                                     (float32_t*)self->geq_coeffs_af32,
                                     (float32_t*)self->geq_state_af32);
    for (int i = 0; i < 5; i++) {
        self->last_geq_raw_u8[i] = 255;
    }

    // ----- Presence -----
    memset(self->presence_state_af32, 0, sizeof(self->presence_state_af32));
    arm_biquad_cascade_df2T_init_f32(&self->presence,
                                     1,
                                     (float32_t*)self->presence_coeffs_af32,
                                     (float32_t*)self->presence_state_af32);
    self->last_presence_raw_u8 = 255;

    // Approximate the preamp's cumulative high-frequency roll-off (~6 kHz).
    float32_t fc_cf = 6000.0f;
    self->cf_a_f32  = expf(-2.0f * MARK2C_PI * fc_cf / MARK2C_FS);
    self->cf_y1_f32 = 0.0f;


    self->comp_env_f32 = 0.0f;
    self->comp_threshold_f32 = 0.4f;
    self->comp_ratio_f32 = 4.0f;
    for (unsigned i = 0; i < 5U; ++i)
        SAB_aa_stage_init(&self->nonlinear_aa[i], MARK2C_FS, 18000.0f);

};

// Process Function for SAB_mark2c_tst
float32_t SAB_mark2c_process( SAB_mark2c_tst* self, float input_f32){

    
    
    self->bass_db_f32      = conv_raw_to_param_value(self->intercom_parameters_aun[0].value_u8, -12.0f, 12.0f);
    self->mid_db_f32       = conv_raw_to_param_value(self->intercom_parameters_aun[1].value_u8, -12.0f, 12.0f);
    self->treb_db_f32      = conv_raw_to_param_value(self->intercom_parameters_aun[2].value_u8, -12.0f, 12.0f);
    float32_t pre_position = (float32_t)self->intercom_parameters_aun[3].value_u8 / 255.0f;
    float32_t lead_position = (float32_t)self->intercom_parameters_aun[4].value_u8 / 255.0f;
    self->gain_pre_f32     = pre_position * pre_position;
    self->lead_drive_f32   = 8.0f * lead_position;
    self->master_f32       = conv_raw_to_param_value(self->intercom_parameters_aun[5].value_u8,  0.0f,   2.0f);

    self->geq_80_db_f32    = conv_raw_to_param_value(self->intercom_parameters_aun[6].value_u8,  -12.0f, 12.0f);
    self->geq_240_db_f32   = conv_raw_to_param_value(self->intercom_parameters_aun[7].value_u8,  -12.0f, 12.0f);
    self->geq_750_db_f32   = conv_raw_to_param_value(self->intercom_parameters_aun[8].value_u8,  -12.0f, 12.0f);
    self->geq_2200_db_f32  = conv_raw_to_param_value(self->intercom_parameters_aun[9].value_u8,  -12.0f, 12.0f);
    self->geq_6600_db_f32  = conv_raw_to_param_value(self->intercom_parameters_aun[10].value_u8, -12.0f, 12.0f);
    float32_t presence_position =
        (float32_t)self->intercom_parameters_aun[11].value_u8 * (10.0f / 255.0f);
    if (presence_position <= 3.0f) {
        self->presence_db_f32 = -6.0f + 2.0f * presence_position;
        self->presence_gain_f32 = 0.5f + presence_position / 6.0f;
    } else {
        self->presence_db_f32 = (presence_position - 3.0f) * (6.0f / 7.0f);
        self->presence_gain_f32 = 1.0f + (presence_position - 3.0f) * (0.25f / 7.0f);
    }
    

    float32_t x = isfinite(input_f32) ? input_f32 * ADC_24_NORM : 0.0f;
    x = fminf(fmaxf(x, -3.81f), 3.81f);
    x = mark2c_hpf_process(self, x);
    x = mark2c_oversampled_tube(self, 0U, x, 1.0f, 2.5f); // V1A
    x = mark2c_tonestack_process(self, x);         // TMB network approximation
    x *= self->gain_pre_f32;                      // Volume 1
    x = mark2c_oversampled_tube(self, 1U, x, 2.8f, 2.5f); // V1B
    x = mark2c_coupling_process(self, x, 0);
    x = mark2c_oversampled_tube(self, 2U, x, 1.5f, 2.5f); // recovery stage
    x = mark2c_coupling_process(self, x, 1);
    x = mark2c_oversampled_tube(self, 3U, x, self->lead_drive_f32,
                                1.8f);              // Lead Drive / V3B
    x = mark2c_coupling_process(self, x, 2);
    x = mark2c_oversampled_tube(self, 4U, x, 2.0f, 2.5f); // V4A
    x = mark2c_cathode_soften(self, x);
    x = mark2c_geq_process(self, x);
    x = mark2c_presence_shelf(self, x);
    x *= self->presence_gain_f32;
    x *= self->master_f32;

    float32_t output_f32 = x * NORM_ADC_VAL;
    /* The effect manager stores the final chain sample in int32_t. */
    if (output_f32 > 2147483520.0f) output_f32 = 2147483520.0f;
    if (output_f32 < -2147483648.0f) output_f32 = -2147483648.0f;
    return output_f32;
};

