/* (macOS: see emmintrin.h) */
#pragma once
#ifdef __x86_64__
#include_next <smmintrin.h>
#else
#include "emmintrin.h"
#endif
