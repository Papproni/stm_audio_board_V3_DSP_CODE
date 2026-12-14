#ifndef SAB_PROFILER_H
#define SAB_PROFILER_H

#include <stdint.h>

/* All commands and processing run in the main loop, not in USB/SAI IRQs. */
uint8_t sab_profiler_command(uint8_t cmd, const uint8_t *request, uint16_t len,
                             uint8_t *reply, uint16_t *reply_len,
                             uint32_t now, uint32_t audio_errors);
void sab_profiler_service(uint32_t now);
unsigned sab_profiler_process(const int32_t *in2, int32_t *out1,
                              uint32_t audio_errors);

#endif
