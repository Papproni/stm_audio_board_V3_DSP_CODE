#include "SAB_triangle.h"
#include "SAB_fx_block.h"
#define SAB_FX_MANAGER_RATE_ONLY
#include "SAB_fx_manager.h"
#undef SAB_FX_MANAGER_RATE_ONLY
#include <math.h>
#include <stddef.h>
#include <string.h>

#define TRIANGLE_SAMPLE_RATE ((float)SAB_EFFECT_SAMPLE_RATE_HZ)
#define TRIANGLE_DETECTOR_RATE 4000U
#define TRIANGLE_POSITIVE_LIMIT (SAB_FX_PCM_POSITIVE_MAX / SAB_FX_PCM_FULL_SCALE)
#define TRIANGLE_PI 3.14159265358979323846f
#define TRIANGLE_FFT_MASK (SAB_TRIANGLE_FFT_SIZE - 1U)
#define TRIANGLE_ANALYSIS_HOP 128U
#define TRIANGLE_NOTE_MIN 36
#define TRIANGLE_NOTE_MAX 88
#define TRIANGLE_NOTE_COUNT (TRIANGLE_NOTE_MAX - TRIANGLE_NOTE_MIN + 1)

static float note_frequency(int midi_note)
{
    return 440.0f * powf(2.0f, ((float)midi_note - 69.0f) / 12.0f);
}

static float peak_magnitude(const float *magnitudes, float frequency)
{
    const int bin = (int)(frequency * (float)SAB_TRIANGLE_FFT_SIZE / TRIANGLE_DETECTOR_RATE + 0.5f);
    if (bin < 1 || bin > (int)SAB_TRIANGLE_FFT_SIZE / 2) return 0.0f;
    return magnitudes[bin];
}

static float note_salience(const float *magnitudes, int midi_note)
{
    const float fundamental = note_frequency(midi_note);
    float score = 0.0f;
    for (unsigned harmonic = 1; harmonic <= 8U; ++harmonic) {
        const float frequency = fundamental * (float)harmonic;
        if (frequency >= TRIANGLE_DETECTOR_RATE * 0.5f) break;
        score += peak_magnitude(magnitudes, frequency) / (float)harmonic;
    }
    return score;
}

static float refine_frequency(const float *magnitudes, float seed_frequency)
{
    float weighted_sum = 0.0f;
    float weight_sum = 0.0f;
    for (unsigned harmonic = 1U; harmonic <= 8U; ++harmonic) {
        const float partial = seed_frequency * (float)harmonic;
        if (partial >= TRIANGLE_DETECTOR_RATE * 0.5f) break;
        const int center = (int)(partial * (float)SAB_TRIANGLE_FFT_SIZE /
                                 TRIANGLE_DETECTOR_RATE + 0.5f);
        int best_bin = center;
        float peak = 0.0f;
        for (int offset = -1; offset <= 1; ++offset) {
            const int bin = center + offset;
            if (bin >= 1 && bin < (int)SAB_TRIANGLE_FFT_SIZE / 2 &&
                magnitudes[bin] > peak) {
                peak = magnitudes[bin];
                best_bin = bin;
            }
        }
        if (peak < 0.25f) continue;
        const float left = logf(fmaxf(magnitudes[best_bin - 1], 1e-6f));
        const float middle = logf(fmaxf(magnitudes[best_bin], 1e-6f));
        const float right = logf(fmaxf(magnitudes[best_bin + 1], 1e-6f));
        const float curvature = left - 2.0f * middle + right;
        float offset = curvature < -1e-6f ? 0.5f * (left - right) / curvature : 0.0f;
        if (offset < -0.5f) offset = -0.5f;
        if (offset > 0.5f) offset = 0.5f;
        const float estimate = ((float)best_bin + offset) * TRIANGLE_DETECTOR_RATE /
                              (float)SAB_TRIANGLE_FFT_SIZE / (float)harmonic;
        const float weight = peak * (float)harmonic;
        weighted_sum += estimate * weight;
        weight_sum += weight;
    }
    return weight_sum > 0.0f ? weighted_sum / weight_sum : seed_frequency;
}

static unsigned reverse_bits(unsigned value, unsigned bits)
{
    unsigned reversed = 0U;
    for (unsigned i = 0U; i < bits; ++i) {
        reversed = (reversed << 1) | (value & 1U);
        value >>= 1;
    }
    return reversed;
}

static void analyze_spectrum(SAB_triangle_tst *self)
{
    float work[SAB_TRIANGLE_FFT_SIZE / 2U + 1U];
    float scores[TRIANGLE_NOTE_COUNT];
    unsigned voices = 0U;
    float first_score = 0.0f;

    for (unsigned i = 0U; i < SAB_TRIANGLE_FFT_SIZE; ++i) {
        const unsigned source = (self->ring_write + i) & TRIANGLE_FFT_MASK;
        self->fft_real[i] = self->input_ring[source] * self->window[i];
        self->fft_imag[i] = 0.0f;
    }

    for (unsigned i = 0U; i < SAB_TRIANGLE_FFT_SIZE; ++i) {
        const unsigned reversed = reverse_bits(i, 9U);
        if (reversed > i) {
            const float real = self->fft_real[i];
            const float imag = self->fft_imag[i];
            self->fft_real[i] = self->fft_real[reversed];
            self->fft_imag[i] = self->fft_imag[reversed];
            self->fft_real[reversed] = real;
            self->fft_imag[reversed] = imag;
        }
    }

    for (unsigned length = 2U; length <= SAB_TRIANGLE_FFT_SIZE; length <<= 1U) {
        const unsigned half = length >> 1U;
        const unsigned twiddle_step = SAB_TRIANGLE_FFT_SIZE / length;
        for (unsigned base = 0U; base < SAB_TRIANGLE_FFT_SIZE; base += length) {
            for (unsigned j = 0U; j < half; ++j) {
                const unsigned even = base + j;
                const unsigned odd = even + half;
                const unsigned twiddle = j * twiddle_step;
                const float wr = self->twiddle_real[twiddle];
                const float wi = self->twiddle_imag[twiddle];
                const float tr = wr * self->fft_real[odd] - wi * self->fft_imag[odd];
                const float ti = wr * self->fft_imag[odd] + wi * self->fft_real[odd];
                const float er = self->fft_real[even];
                const float ei = self->fft_imag[even];
                self->fft_real[even] = er + tr;
                self->fft_imag[even] = ei + ti;
                self->fft_real[odd] = er - tr;
                self->fft_imag[odd] = ei - ti;
            }
        }
    }

    float maximum_magnitude = 0.0f;
    for (unsigned bin = 0U; bin <= SAB_TRIANGLE_FFT_SIZE / 2U; ++bin) {
        const float real = self->fft_real[bin];
        const float imag = self->fft_imag[bin];
        self->magnitudes[bin] = sqrtf(real * real + imag * imag);
        if (self->magnitudes[bin] > maximum_magnitude)
            maximum_magnitude = self->magnitudes[bin];
        work[bin] = self->magnitudes[bin];
    }

    memset(self->detected_frequencies, 0, sizeof(self->detected_frequencies));
    if (maximum_magnitude < 0.25f) {
        self->detected_count = 0U;
        return;
    }

    for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice) {
        unsigned best_index = 0U;
        float best_score = 0.0f;
        for (unsigned note = 0U; note < TRIANGLE_NOTE_COUNT; ++note) {
            scores[note] = note_salience(work, TRIANGLE_NOTE_MIN + (int)note);
            if (scores[note] > best_score) {
                best_score = scores[note];
                best_index = note;
            }
        }
        if (voice == 0U) first_score = best_score;
        if (best_score < 1.0f || best_score < first_score * 0.18f) break;

        float semitone_offset = 0.0f;
        if (best_index > 0U && best_index + 1U < TRIANGLE_NOTE_COUNT) {
            const float left = scores[best_index - 1U];
            const float center = scores[best_index];
            const float right = scores[best_index + 1U];
            const float curvature = left - 2.0f * center + right;
            if (curvature < -1e-6f)
                semitone_offset = 0.5f * (left - right) / curvature;
            if (semitone_offset < -0.5f) semitone_offset = -0.5f;
            if (semitone_offset > 0.5f) semitone_offset = 0.5f;
        }
        const int midi_note = TRIANGLE_NOTE_MIN + (int)best_index;
        const float midi_frequency = note_frequency(midi_note) * powf(2.0f, semitone_offset / 12.0f);
        const float frequency = refine_frequency(work, midi_frequency);
        self->detected_frequencies[voices++] = frequency;

        for (unsigned harmonic = 1U; harmonic <= 8U; ++harmonic) {
            const float partial = frequency * (float)harmonic;
            if (partial >= TRIANGLE_DETECTOR_RATE * 0.5f) break;
            const int bin = (int)(partial * (float)SAB_TRIANGLE_FFT_SIZE / TRIANGLE_DETECTOR_RATE + 0.5f);

            for (int offset = -2; offset <= 2; ++offset) {
                const int index = bin + offset;
                if (index >= 1 && index <= (int)SAB_TRIANGLE_FFT_SIZE / 2)
                    work[index] = 0.0f;
            }
        }
    }
    self->detected_count = voices;
}

static void update_voice_targets(SAB_triangle_tst *self)
{
    uint8_t used[SAB_TRIANGLE_MAX_VOICES] = {0U};
    for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice)
        self->voice_target_frequency[voice] = 0.0f;

    for (unsigned note = 0U; note < self->detected_count; ++note) {
        unsigned selected = SAB_TRIANGLE_MAX_VOICES;
        float best_distance = 0.12f;
        for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice) {
            if (used[voice] || self->voice_frequency[voice] <= 0.0f) continue;
            const float distance = fabsf(logf(self->voice_frequency[voice] /
                                              self->detected_frequencies[note]));
            if (distance < best_distance) {
                best_distance = distance;
                selected = voice;
            }
        }
        if (selected == SAB_TRIANGLE_MAX_VOICES) {
            for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice) {
                if (!used[voice] && self->voice_gain[voice] < 0.01f) {
                    selected = voice;
                    self->voice_frequency[voice] = self->detected_frequencies[note];
                    break;
                }
            }
        }
        if (selected == SAB_TRIANGLE_MAX_VOICES) {
            float quietest = 2.0f;
            for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice) {
                if (!used[voice] && self->voice_gain[voice] < quietest) {
                    quietest = self->voice_gain[voice];
                    selected = voice;
                }
            }
        }
        if (selected < SAB_TRIANGLE_MAX_VOICES) {
            self->voice_target_frequency[selected] = self->detected_frequencies[note];
            used[selected] = 1U;
        }
    }
}

void SAB_triangle_init(SAB_triangle_tst *self)
{
    memset((char *)self + offsetof(SAB_triangle_tst, intercom_fx_data), 0,
           sizeof(*self) - offsetof(SAB_triangle_tst, intercom_fx_data));
    strcpy(self->intercom_fx_data.name, "TriWave");
    self->intercom_fx_data.color[0] = 80;
    self->intercom_fx_data.color[1] = 180;
    self->intercom_fx_data.color[2] = 255;
    self->intercom_fx_data.fx_state_en = FX_STATE_OFF;
    add_parameter(&self->intercom_parameters_aun[0], "VOL", PARAM_TYPE_POT, 200);
    for (unsigned i = 1U; i < NUM_OF_MAX_PARAMS; ++i)
        add_parameter(&self->intercom_parameters_aun[i], "NONE", PARAM_TYPE_UNUSED, 0);

    SAB_biquad_set_lpf(&self->detector_lpf[0], TRIANGLE_SAMPLE_RATE, 1200.0f, 0.5411961f);
    SAB_biquad_set_lpf(&self->detector_lpf[1], TRIANGLE_SAMPLE_RATE, 1200.0f, 1.3065630f);
    for (unsigned i = 0U; i < SAB_TRIANGLE_FFT_SIZE; ++i) {
        self->window[i] = 0.5f - 0.5f * cosf(2.0f * TRIANGLE_PI * (float)i /
                                             (float)(SAB_TRIANGLE_FFT_SIZE - 1U));
        if (i < SAB_TRIANGLE_FFT_SIZE / 2U) {
            const float angle = 2.0f * TRIANGLE_PI * (float)i / (float)SAB_TRIANGLE_FFT_SIZE;
            self->twiddle_real[i] = cosf(angle);
            self->twiddle_imag[i] = -sinf(angle);
        }
    }
    self->last_volume = 200U;
    self->volume = 2.0f * (200.0f / 255.0f);
}

void SAB_triangle_process_block(void *state, const float *block_in, float *block_out, unsigned count)
{
    SAB_triangle_tst *self = state;
    for (unsigned frame = 0; frame < count; ++frame) {
        float input = block_in[frame];
        float normalized = isfinite(input) ? input : 0.0f;
        if (normalized > 1.0f) normalized = 1.0f;
        if (normalized < -1.0f) normalized = -1.0f;

        float detector = SAB_biquad_process(&self->detector_lpf[0], normalized);
        detector = SAB_biquad_process(&self->detector_lpf[1], detector);
        if (++self->decimator >= SAB_EFFECT_SAMPLE_RATE_HZ / TRIANGLE_DETECTOR_RATE) {
            self->decimator = 0U;
            self->input_ring[self->ring_write] = detector;
            self->ring_write = (self->ring_write + 1U) & TRIANGLE_FFT_MASK;
            if (self->samples_seen < SAB_TRIANGLE_FFT_SIZE) ++self->samples_seen;
            if (self->samples_since_analysis < TRIANGLE_ANALYSIS_HOP)
                ++self->samples_since_analysis;
            if (self->samples_seen == SAB_TRIANGLE_FFT_SIZE &&
                self->samples_since_analysis >= TRIANGLE_ANALYSIS_HOP) {
                self->samples_since_analysis = 0U;
                analyze_spectrum(self);
                update_voice_targets(self);
            }
        }

        if (self->last_volume != self->intercom_parameters_aun[0].value_u8) {
            self->last_volume = self->intercom_parameters_aun[0].value_u8;
            self->volume = 2.0f * ((float)self->last_volume / 255.0f);
        }

        float output = 0.0f;
        unsigned active = 0U;
        for (unsigned voice = 0U; voice < SAB_TRIANGLE_MAX_VOICES; ++voice) {
            const float target = self->voice_target_frequency[voice];
            if (target > 0.0f) {
                if (self->voice_frequency[voice] <= 0.0f)
                    self->voice_frequency[voice] = target;
                else
                    self->voice_frequency[voice] += (0.002f * SAB_EFFECT_LEGACY_RATE_RATIO) * (target - self->voice_frequency[voice]);
                self->voice_gain[voice] += (0.002f * SAB_EFFECT_LEGACY_RATE_RATIO) * (1.0f - self->voice_gain[voice]);
                ++active;
            } else {
                self->voice_gain[voice] *= 0.9995f;
            }
            if (self->voice_gain[voice] < 1e-5f || self->voice_frequency[voice] <= 0.0f)
                continue;
            self->voice_phase[voice] += self->voice_frequency[voice] / TRIANGLE_SAMPLE_RATE;
            if (self->voice_phase[voice] >= 1.0f) self->voice_phase[voice] -= 1.0f;
            output += (1.0f - 4.0f * fabsf(self->voice_phase[voice] - 0.5f)) * self->voice_gain[voice];
        }
        if (active > 1U) output /= sqrtf((float)active);
        output *= self->volume;
        if (!isfinite(output)) output = 0.0f;
        if (output > TRIANGLE_POSITIVE_LIMIT) output = TRIANGLE_POSITIVE_LIMIT;
        if (output < -1.0f) output = -1.0f;
        block_out[frame] = output;
    }
}

float SAB_triangle_process(SAB_triangle_tst *self, float input)
{
    return SAB_fx_process_pcm_sample(self, SAB_triangle_process_block, input, SAB_FX_UNIT);
}

void SAB_triangle_delete(SAB_triangle_tst *self)
{
    (void)self;
}
