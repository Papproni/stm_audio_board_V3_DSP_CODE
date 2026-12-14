#include "sab_profiler.h"
#include "sab_cdc_protocol.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#include <string.h>

#define MAX_FRAMES 192000U
#define UPLOAD_BYTES 240U
#define DOWNLOAD_BYTES 504U
#define MAX_PEAK 4194304 /* -6.02 dBFS, regardless of host settings */

/* Offline transfer. Each DAC sample is read before its slot is replaced by
 * the ADC sample from the same processing block. Separate from the FX pool. */
static uint8_t pcm[MAX_FRAMES * 3U] __attribute__((section(".sdram_section"), aligned(32)));
static uint32_t total, cursor, started, baseline;
static unsigned drain_blocks;
static enum { IDLE, UPLOAD, RUNNING, DONE, BAD_TIMING } state;

static uint32_t read_le(const uint8_t *p, unsigned count)
{
    uint32_t v = 0U;
    for (unsigned i = 0; i < count; ++i) v |= (uint32_t)p[i] << (8U * i);
    return v;
}

static void write_le(uint8_t *p, uint32_t value, unsigned count)
{
    for (unsigned i = 0; i < count; ++i) p[i] = (uint8_t)(value >> (8U * i));
}

static unsigned hex_digit(uint8_t c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10U;
    return 256U;
}

uint8_t sab_profiler_command(uint8_t cmd, const uint8_t *p, uint16_t len,
                             uint8_t *reply, uint16_t *reply_len,
                             uint32_t now, uint32_t audio_errors)
{
    *reply_len = 0U;
    switch (cmd) {
    case SABQ_CMD_PROFILE_INFO:
        if (len != 0U) break;
        write_le(reply, SAB_EFFECT_SAMPLE_RATE_HZ, 4U);
        write_le(reply + 4U, SAB_EFFECT_BLOCK_SAMPLES, 4U);
        write_le(reply + 8U, MAX_FRAMES, 4U);
        *reply_len = 12U;
        return SABQ_STATUS_OK;
    case SABQ_CMD_PROFILE_BEGIN: {
        if (len != 4U || state == RUNNING) break;
        uint32_t frames = read_le(p, 4U);
        if (frames == 0U || frames > MAX_FRAMES || frames % SAB_EFFECT_BLOCK_SAMPLES) break;
        total = frames * 3U;
        cursor = 0U;
        state = UPLOAD;
        return SABQ_STATUS_OK;
    }
    case SABQ_CMD_PROFILE_WRITE: {
        if (state != UPLOAD || len <= 4U || len > 4U + 2U * UPLOAD_BYTES ||
            (len - 4U) % 6U || read_le(p, 4U) != cursor) break;
        unsigned n = (len - 4U) / 2U;
        if (n > total - cursor) break;
        /* ASCII hex keeps arbitrary PCM from hitting the shared SABU parser. */
        uint8_t decoded[UPLOAD_BYTES];
        for (unsigned i = 0; i < n; ++i) {
            unsigned hi = hex_digit(p[4U + 2U*i]);
            unsigned lo = hex_digit(p[5U + 2U*i]);
            if ((hi | lo) > 15U) return SABQ_STATUS_BAD_ARG;
            decoded[i] = (uint8_t)((hi << 4U) | lo);
        }
        for (unsigned i = 0; i < n; i += 3U) {
            uint32_t sample = read_le(decoded + i, 3U);
            if (sample > MAX_PEAK && sample < 0x1000000U - MAX_PEAK)
                return SABQ_STATUS_BAD_ARG;
        }
        memcpy(pcm + cursor, decoded, n);
        cursor += n;
        return SABQ_STATUS_OK;
    }
    case SABQ_CMD_PROFILE_RUN:
        if (len != 0U || state != UPLOAD || cursor != total) break;
        cursor = 0U;
        started = now;
        baseline = audio_errors;
        drain_blocks = 2U;
        state = RUNNING;
        return SABQ_STATUS_OK;
    case SABQ_CMD_PROFILE_STATUS:
        if (len != 0U) break;
        reply[0] = (uint8_t)state;
        *reply_len = 1U;
        return SABQ_STATUS_OK;
    case SABQ_CMD_PROFILE_READ: {
        if (len != 4U || state != DONE) break;
        uint32_t offset = read_le(p, 4U);
        if (offset >= total || offset % 3U) break;
        uint32_t n = total - offset;
        if (n > DOWNLOAD_BYTES) n = DOWNLOAD_BYTES;
        memcpy(reply, pcm + offset, n);
        *reply_len = (uint16_t)n;
        return SABQ_STATUS_OK;
    }
    case SABQ_CMD_PROFILE_CANCEL:
        if (len != 0U) break;
        state = IDLE;
        return SABQ_STATUS_OK;
    default:
        return SABQ_STATUS_BAD_CMD;
    }
    return SABQ_STATUS_BAD_ARG;
}

void sab_profiler_service(uint32_t now)
{
    if (state == RUNNING && now - started > (total / 3U) * 1000U / SAB_EFFECT_SAMPLE_RATE_HZ + 500U)
        state = BAD_TIMING;
}

unsigned sab_profiler_process(const int32_t *in2, int32_t *out1,
                              uint32_t audio_errors)
{
    if (state != RUNNING) return 0U;
    if (baseline != audio_errors) {
        memset(out1, 0, SAB_EFFECT_BLOCK_SAMPLES * sizeof(*out1));
        state = BAD_TIMING;
        return 1U;
    }
    /* Flush the TX mailbox/DMA pipeline and catch errors from the final
     * capture block before making the result available. */
    if (cursor == total) {
        memset(out1, 0, SAB_EFFECT_BLOCK_SAMPLES * sizeof(*out1));
        if (--drain_blocks == 0U) state = DONE;
        return 1U;
    }
    for (unsigned i = 0; i < SAB_EFFECT_BLOCK_SAMPLES; ++i) {
        out1[i] = (int32_t)(read_le(pcm + cursor, 3U) << 8U);
        write_le(pcm + cursor, (uint32_t)in2[i] >> 8U, 3U);
        cursor += 3U;
    }
    return 1U;
}
