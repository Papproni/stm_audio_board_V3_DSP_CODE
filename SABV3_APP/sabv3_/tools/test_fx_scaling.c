/* Host regression for mixed-scale routing; no HAL or CMSIS required. */
#include "SAB_fx_block.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>

static void halve(void *state, const float *input, float *output, unsigned count)
{
    const SAB_fx_sample_format format = *(const SAB_fx_sample_format *)state;
    for (unsigned i = 0; i < count; ++i) {
        assert(fabsf(input[i] * SAB_fx_pcm_scale(format)) < 1000.0f);
        output[i] = input[i] * 0.5f;
    }
}

static void invalid_or_large(void *state, const float *input, float *output, unsigned count)
{
    (void)state;
    (void)input;
    assert(count == 3U);
    output[0] = NAN;
    output[1] = 2.0f;
    output[2] = -2.0f;
}

int main(void)
{
    SAB_fx_sample_format formats[] = {SAB_FX_PCM, SAB_FX_UNIT, SAB_FX_MARK2C_CALIBRATED};
    unsigned cases = 0;
    for (unsigned n = 1; n <= SAB_EFFECT_MAX_BLOCK_SAMPLES; ++n) {
        for (unsigned breaks = 0; breaks < 8; ++breaks) {
            for (unsigned mask = 0; mask < 16; ++mask) {
                SAB_audio_block io = {0};
                SAB_fx_block_slot slots[12] = {0};
                for (unsigned loop = 0; loop < 4; ++loop) {
                    const unsigned fmt = (n + breaks + loop) % 3U;
                    if (mask & (1U << loop))
                        slots[loop * 3U] = (SAB_fx_block_slot){&formats[fmt], halve, formats[fmt]};
                    for (unsigned i = 0; i < n; ++i)
                        io.in[loop][i] = mask == 0 ? INT32_MAX - (int32_t)i : 8 * (int32_t)(i + 1U + loop * 11U);
                }
                SAB_fx_route_block(&io, slots, breaks, n);
                for (unsigned i = 0; i < n; ++i) {
                    int32_t sample = io.in[0][i];
                    unsigned used = 0U;
                    for (unsigned loop = 0; loop < 4; ++loop) {
                        if (mask & (1U << loop)) { sample /= 2; ++used; }
                        if (loop == 3U || (breaks & (1U << loop))) {
                            const int64_t error = (int64_t)io.out[loop][i] - sample;
                            assert(!used ? error == 0 : (error >= -1 && error <= 1));
                            if (loop < 3U) sample = io.in[loop + 1U][i];
                            used = 0U;
                        } else assert(io.out[loop][i] == 0);
                    }
                }
                ++cases;
            }
        }
    }
    SAB_audio_block io = {0};
    const SAB_fx_block_slot slots[12] = {{NULL, invalid_or_large, SAB_FX_UNIT}};
    SAB_fx_route_block(&io, slots, 0, 3);
    assert(io.out[3][0] == 0 && io.out[3][1] == INT32_MAX && io.out[3][2] == INT32_MIN);
    printf("PASS %u mixed-scale routing cases, exact dry bypass and PCM saturation\n", cases);
    return 0;
}
