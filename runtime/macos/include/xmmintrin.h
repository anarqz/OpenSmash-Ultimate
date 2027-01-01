/* (macOS: see emmintrin.h) */
#pragma once
#ifdef __x86_64__
#include_next <xmmintrin.h>
#else
#include "emmintrin.h"
#endif
