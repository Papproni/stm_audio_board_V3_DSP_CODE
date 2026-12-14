#ifndef SAB_FX_BLOCK_REGISTRY_H
#define SAB_FX_BLOCK_REGISTRY_H

/* One block entry for every effect allocatable by the manager. */
#define SAB_FX_BLOCK_ENTRIES(X) \
    X(DELAY, SAB_delay, SAB_FX_PCM) \
    X(OVERDRIVE, SAB_overdrive, SAB_FX_PCM) \
    X(DISTORTION, SAB_distortion, SAB_FX_UNIT) \
    X(OCTAVE, SAB_octave, SAB_FX_PCM) \
    X(FLANGER, SAB_flanger, SAB_FX_PCM) \
    X(CHORUS, SAB_chorus, SAB_FX_PCM) \
    X(BOOST, SAB_boost, SAB_FX_PCM) \
    X(PITCHSHIFT, SAB_pitchshift, SAB_FX_PCM) \
    X(FUZZ, SAB_fuzz, SAB_FX_PCM) \
    X(TREMOLO, SAB_tremolo, SAB_FX_PCM) \
    X(REVERB, SAB_reverb, SAB_FX_PCM) \
    X(BANDPASS, SAB_bandpass, SAB_FX_PCM) \
    X(ENVELOPE, SAB_envelope, SAB_FX_PCM) \
    X(CUSTOM_FX, SAB_custom_fx, SAB_FX_PCM) \
    X(PITCHDETECTOR, SAB_pitchdetector, SAB_FX_PCM) \
    X(SIG_GEN, SAB_generator, SAB_FX_PCM) \
    X(LPF, SAB_lpf, SAB_FX_PCM) \
    X(HPF, SAB_hpf, SAB_FX_PCM) \
    X(MARK2C, SAB_mark2c, SAB_FX_MARK2C_CALIBRATED) \
    X(IMRE, SAB_step_response, SAB_FX_UNIT) \
    X(HARMONIZER, SAB_harmonizer, SAB_FX_UNIT) \
    X(DUMBLE, SAB_dumble, SAB_FX_UNIT) \
    X(TS808, SAB_ts808, SAB_FX_UNIT) \
    X(NOISEGATE, SAB_noisegate, SAB_FX_UNIT) \
    X(JCM800, SAB_jcm800, SAB_FX_UNIT) \
    X(BE_OD, SAB_be_od, SAB_FX_UNIT) \
    X(VIOLIN, SAB_violin, SAB_FX_UNIT) \
    X(TRIANGLE, SAB_triangle, SAB_FX_UNIT) \
    X(PHASE90, SAB_phase90, SAB_FX_UNIT) \
    X(CAPTURE, SAB_capture, SAB_FX_UNIT)

#define SAB_DECLARE_BLOCK(id, name, format) \
    void name##_process_block(void *state, const float *input, float *output, unsigned count);
SAB_FX_BLOCK_ENTRIES(SAB_DECLARE_BLOCK)
#undef SAB_DECLARE_BLOCK

#endif
