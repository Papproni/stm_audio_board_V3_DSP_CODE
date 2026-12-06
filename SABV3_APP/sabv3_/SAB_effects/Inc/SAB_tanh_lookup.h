#ifndef SAB_TANH_LOOKUP_H
#define SAB_TANH_LOOKUP_H

#include <math.h>

extern const float sab_tanh_table[2305];

/* Odd-symmetric tanh, linearly interpolated with a 1/256 step. */
static inline float SAB_tanh_lookup(float x)
{
    const float a = fabsf(x);
    if (!(a < 9.0f)) return isnan(x) ? x : copysignf(1.0f, x);
    const float pos = a * 256.0f;
    const unsigned i = (unsigned)pos;
    const float lo = sab_tanh_table[i];
    const float y = lo + (pos - (float)i) * (sab_tanh_table[i + 1U] - lo);
    return copysignf(y, x);
}

#endif
