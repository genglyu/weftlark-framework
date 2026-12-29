// Test-only freestanding memory support for the emulated Cortex-M3 probe.
typedef __SIZE_TYPE__ usize;
__attribute__((noreturn)) void abort(void) {
    __builtin_trap();
}
int memcmp(const void* a, const void* b, usize n) {
    const unsigned char *x = a, *y = b;
    for (usize i = 0; i < n; ++i)
        if (x[i] != y[i]) return (int)x[i] - (int)y[i];
    return 0;
}
void __aeabi_memcpy(void* dst, const void* src, usize n) {
    unsigned char* x = dst;
    const unsigned char* y = src;
    while (n--)
        *x++ = *y++;
}
void __aeabi_memclr(void* dst, usize n) {
    unsigned char* x = dst;
    while (n--)
        *x++ = 0;
}
void __aeabi_memcpy4(void*, const void*, usize) __attribute__((alias("__aeabi_memcpy")));
void __aeabi_memcpy8(void*, const void*, usize) __attribute__((alias("__aeabi_memcpy")));
void __aeabi_memclr4(void*, usize) __attribute__((alias("__aeabi_memclr")));
void __aeabi_memclr8(void*, usize) __attribute__((alias("__aeabi_memclr")));
