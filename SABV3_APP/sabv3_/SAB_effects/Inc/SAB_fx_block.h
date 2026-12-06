#ifndef SAB_FX_BLOCK_H
#define SAB_FX_BLOCK_H

#include <stdint.h>
#include <string.h>

#define SAB_EFFECT_MAX_BLOCK_SAMPLES 64U
#ifndef SAB_EFFECT_BLOCK_SAMPLES
#define SAB_EFFECT_BLOCK_SAMPLES 64U
#endif
#if SAB_EFFECT_BLOCK_SAMPLES < 1U || SAB_EFFECT_BLOCK_SAMPLES > SAB_EFFECT_MAX_BLOCK_SAMPLES
#error SAB_EFFECT_BLOCK_SAMPLES must be between 1 and SAB_EFFECT_MAX_BLOCK_SAMPLES
#endif

typedef struct {
    int32_t in[4][SAB_EFFECT_MAX_BLOCK_SAMPLES];
    int32_t out[4][SAB_EFFECT_MAX_BLOCK_SAMPLES];
} SAB_audio_block;

/* Buffers may be identical or disjoint; partial overlap is unsupported. */
typedef void (*SAB_fx_block_process)(void *state, const float *input,
                                     float *output, unsigned count);

/* Float amplitude contracts for block kernels. PCM is the legacy default. */
typedef enum {
    SAB_FX_PCM,
    SAB_FX_UNIT,
    SAB_FX_MARK2C_CALIBRATED
} SAB_fx_sample_format;

#define SAB_FX_PCM_FULL_SCALE 2147483648.0f
#define SAB_FX_PCM_POSITIVE_MAX 2147483520.0f
#define SAB_FX_MARK2C_SCALE 563647235.0f

static inline float SAB_fx_pcm_scale(SAB_fx_sample_format format)
{
    if (format == SAB_FX_UNIT) return SAB_FX_PCM_FULL_SCALE;
    if (format == SAB_FX_MARK2C_CALIBRATED) return SAB_FX_MARK2C_SCALE;
    return 1.0f;
}

static inline float SAB_fx_pcm_inverse(SAB_fx_sample_format format)
{
    if (format == SAB_FX_UNIT) return 1.0f / SAB_FX_PCM_FULL_SCALE;
    if (format == SAB_FX_MARK2C_CALIBRATED) return 1.0f / SAB_FX_MARK2C_SCALE;
    return 1.0f;
}

/* Keep the pre-block scalar API in PCM units for standalone callers. */
static inline float SAB_fx_process_pcm_sample(void *state, SAB_fx_block_process process,
                                             float input, SAB_fx_sample_format format)
{
    float output;
    input *= SAB_fx_pcm_inverse(format);
    process(state, &input, &output, 1U);
    return output * SAB_fx_pcm_scale(format);
}

typedef struct {
    void *state;
    SAB_fx_block_process process;
    SAB_fx_sample_format format;
} SAB_fx_block_slot;

/* Four loops of three slots. A set boundary bit sends the current signal to
 * that output and starts the next loop from its physical input. */
static inline void SAB_fx_route_block(SAB_audio_block *io,
                                      const SAB_fx_block_slot slots[12],
                                      unsigned breaks, unsigned count)
{
    if (count == 0U || count > SAB_EFFECT_MAX_BLOCK_SAMPLES) return;
    float buffers[2][SAB_EFFECT_MAX_BLOCK_SAMPLES];
    float *samples = buffers[0];
    float *next = buffers[1];
    SAB_fx_sample_format format = SAB_FX_PCM;
    const int32_t *dry = io->in[0];
    for (unsigned loop = 0; loop < 4U; ++loop) {
        for (unsigned j = 0; j < 3U; ++j) {
            const SAB_fx_block_slot *slot = &slots[3U * loop + j];
            if (slot->process == NULL) continue;
            if (dry != NULL) {
                const float scale = SAB_fx_pcm_inverse(slot->format);
                for (unsigned i = 0; i < count; ++i) samples[i] = (float)dry[i] * scale;
                dry = NULL;
            } else if (format != slot->format) {
                const float scale = SAB_fx_pcm_scale(format) * SAB_fx_pcm_inverse(slot->format);
                for (unsigned i = 0; i < count; ++i) samples[i] *= scale;
            }
            format = slot->format;
            slot->process(slot->state, samples, next, count);
            float *used = samples;
            samples = next;
            next = used;
        }
        if (loop == 3U || (breaks & (1U << loop))) {
            if (dry != NULL) {
                memcpy(io->out[loop], dry, count * sizeof(dry[0]));
            } else {
                const float scale = SAB_fx_pcm_scale(format);
                for (unsigned i = 0; i < count; ++i) {
                    const float x = samples[i] * scale;
                    uint32_t bits;
                    memcpy(&bits, &x, sizeof(bits));
                    /* Detect NaNs even with the target's -Ofast flags. */
                    if ((bits & 0x7FFFFFFFU) > 0x7F800000U) io->out[loop][i] = 0;
                    else if (x >= SAB_FX_PCM_FULL_SCALE) io->out[loop][i] = INT32_MAX;
                    else if (x <= -SAB_FX_PCM_FULL_SCALE) io->out[loop][i] = INT32_MIN;
                    else io->out[loop][i] = (int32_t)x;
                }
            }
            if (loop < 3U) dry = io->in[loop + 1U];
        } else {
            memset(io->out[loop], 0, count * sizeof(io->out[loop][0]));
        }
    }
}

#endif
