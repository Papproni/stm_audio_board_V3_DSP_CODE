#ifndef SAB_TRIANGLE_H
#define SAB_TRIANGLE_H
#include "sab_intercom.h"
#include "SAB_biquad.h"

#define SAB_TRIANGLE_MAX_VOICES 6U
#define SAB_TRIANGLE_FFT_SIZE 512U

typedef struct {
    void (*init)(void *);
    float (*process)(void *, float);
    void (*delete)(void *);
    fx_data_tst intercom_fx_data;
    sab_fx_param_tun intercom_parameters_aun[NUM_OF_MAX_PARAMS];
    SAB_biquad_tst detector_lpf[2];
    float input_ring[SAB_TRIANGLE_FFT_SIZE];
    float window[SAB_TRIANGLE_FFT_SIZE];
    float fft_real[SAB_TRIANGLE_FFT_SIZE];
    float fft_imag[SAB_TRIANGLE_FFT_SIZE];
    float magnitudes[SAB_TRIANGLE_FFT_SIZE / 2U + 1U];
    float twiddle_real[SAB_TRIANGLE_FFT_SIZE / 2U];
    float twiddle_imag[SAB_TRIANGLE_FFT_SIZE / 2U];
    float detected_frequencies[SAB_TRIANGLE_MAX_VOICES];
    float voice_target_frequency[SAB_TRIANGLE_MAX_VOICES];
    float voice_frequency[SAB_TRIANGLE_MAX_VOICES];
    float voice_phase[SAB_TRIANGLE_MAX_VOICES];
    float voice_gain[SAB_TRIANGLE_MAX_VOICES];
    unsigned ring_write;
    unsigned decimator;
    unsigned samples_seen;
    unsigned samples_since_analysis;
    unsigned detected_count;
    float phase;

    float volume;
    uint8_t last_volume;
} SAB_triangle_tst;

void SAB_triangle_init(SAB_triangle_tst *self);
float SAB_triangle_process(SAB_triangle_tst *self, float input);
void SAB_triangle_delete(SAB_triangle_tst *self);
#endif
