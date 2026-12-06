#ifndef SAB_AUDIO_TDM_H
#define SAB_AUDIO_TDM_H

#include "SAB_fx_block.h"

#define SAB_TDM_SLOTS 8U
#define SAB_TDM_HALF_WORDS (SAB_TDM_SLOTS * SAB_EFFECT_BLOCK_SAMPLES)
#define SAB_TDM_DMA_WORDS (2U * SAB_TDM_HALF_WORDS)

/* Physical AD1939 ADC and DAC slot assignments on SABv3. */
static inline void SAB_tdm_unpack(int32_t in[4][SAB_EFFECT_MAX_BLOCK_SAMPLES],
                                  const uint32_t *words, unsigned count)
{
    for (unsigned i = 0; i < count; ++i, words += SAB_TDM_SLOTS) {
        in[0][i] = (int32_t)(words[3] << 8);
        in[1][i] = (int32_t)(words[2] << 8);
        in[2][i] = (int32_t)(words[1] << 8);
        in[3][i] = (int32_t)(words[0] << 8);
    }
}

static inline void SAB_tdm_pack(uint32_t *words,
                                int32_t out[4][SAB_EFFECT_MAX_BLOCK_SAMPLES],
                                unsigned count)
{
    for (unsigned i = 0; i < count; ++i, words += SAB_TDM_SLOTS) {
        words[0] = words[1] = words[2] = words[3] = 0U;
        words[7] = (uint32_t)out[0][i] >> 8;
        words[6] = (uint32_t)out[1][i] >> 8;
        words[4] = (uint32_t)out[2][i] >> 8;
        words[5] = (uint32_t)out[3][i] >> 8;
    }
}

#endif
