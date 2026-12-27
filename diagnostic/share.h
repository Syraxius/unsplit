/* Check 06. One writer, a fixed scratch pool and a small admission rule.
   No mount, device, path or byte count comes from the desktop. */
#define NATIVE_FILE "/run/outer/native.bin"
#define LINUX_FILE "/home/linux.bin"
#define RETRY_FILE "/home/retry.bin"
#define RESERVE (40 * MIB)
#define RETRY (24 * MIB)
#define LOAD (192 * MIB)

struct space {
    int64_t outer, inner;
};

static bool free_bytes(const char *path, unsigned capacity, int64_t *out) {
    struct statvfs fs;
    if (statvfs(path, &fs) || !fs.f_frsize || fs.f_bavail > capacity / fs.f_frsize)
        return false;
    *out = fs.f_bavail * fs.f_frsize;
    return true;
}

static bool fits(struct space s, unsigned size) {
    return s.inner >= size && s.outer - RESERVE >= size;
}

/* Keep the first mount read-only until even the largest choice fits. */
static bool fresh_pool(void) {
    struct space s;
    return absent("/outer/native.bin") && absent("/inner/linux.bin") &&
           absent("/inner/retry.bin") && absent("/inner/sample") && absent("/inner/sample.sha") &&
           free_bytes("/outer", POOL_MIB*MIB, &s.outer) &&
           free_bytes("/inner", 160*MIB, &s.inner) &&
           s.outer >= LOAD + RESERVE + MIB && s.outer < LOAD + RESERVE + RETRY - MIB &&
           s.inner >= 96*MIB + RETRY + MIB;
}

static bool flush_volume(const char *path, bool trim) {
    int fd = open(path, O_DIRECTORY | O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return false;
    struct fstrim_range range = {.len = UINT64_MAX};
    bool good = !syncfs(fd) && (!trim || (!ioctl(fd, FITRIM, &range) && !syncfs(fd)));
    return !close(fd) && good;
}

static bool reading(const char *name, struct space *s) {
    if (!flush_volume("/home", false) || !flush_volume("/run/outer", false) ||
        !free_bytes("/run/outer", POOL_MIB*MIB, &s->outer) ||
        !free_bytes("/home", 160*MIB, &s->inner)) return false;
    line("  %-18s %8lld %8lld", name, (long long)s->outer/1024, (long long)s->inner/1024);
    return s->outer >= RESERVE;
}

static bool near_bytes(int64_t measured, int64_t expected) {
    return llabs(measured - expected) <= MIB;
}

static bool exercise_pool(void) {
    char selection[2], keys[2];
    if (!exact_file("/run/verified", selection, 2) ||
        !exact_file("/run/keyboards", keys, 2) ||
        keys[0] < '0' || keys[0] > '9' || keys[1] < '0' || keys[1] > '9') return false;
    int option = selection[1] - '0';
    bool key = selection[0] == 'K';
    if (option < 1 || option > 3 || (!key && (selection[0] != 'T' || option != 1)) ||
        (key && keys[0] == '0' && keys[1] == '0')) return false;
    unsigned nested = (48 + 16*option)*MIB, direct = LOAD - nested;
    line("  Inputs AT %c USB %c   Option %d / %s", keys[0], keys[1], option, key ? "keyboard" : "timer");
    line("  Direct NTFS %u MiB   Linux %u MiB   Reserve 40 MiB", direct/MIB, nested/MIB);
    line("  Free KiB               NTFS     ext4");
    struct space start, native, both, released, retry, end;
    if (!reading("Start", &start) || start.outer < LOAD + RESERVE + MIB ||
        !seeded_pattern(NATIVE_FILE, direct, true, 11) || !reading("Direct write", &native) ||
        !near_bytes(start.outer-native.outer, direct) || native.inner != start.inner ||
        !fits(native, nested) || !seeded_pattern(LINUX_FILE, nested, true, 22) ||
        !reading("Linux write", &both) || !near_bytes(native.outer-both.outer, nested) ||
        !near_bytes(native.inner-both.inner, nested) ||
        !seeded_pattern(NATIVE_FILE, direct, false, 11) ||
        !seeded_pattern(LINUX_FILE, nested, false, 22)) return false;

    /* ext4 alone would allow this write. Only the outer reserve stops it. */
    if (both.inner < RETRY || fits(both, RETRY) || !absent(RETRY_FILE)) return false;
    check(true, "24 MiB blocked by NTFS reserve");
    if (unlink(NATIVE_FILE) || !reading("Direct delete", &released) ||
        !near_bytes(released.outer-both.outer, direct) || released.inner != both.inner ||
        !fits(released, RETRY) || !seeded_pattern(RETRY_FILE, RETRY, true, 33) ||
        !reading("Linux retry", &retry) || !near_bytes(released.outer-retry.outer, RETRY) ||
        !near_bytes(released.inner-retry.inner, RETRY) ||
        !seeded_pattern(RETRY_FILE, RETRY, false, 33) ||
        !seeded_pattern(LINUX_FILE, nested, false, 22)) return false;
    check(true, "24 MiB retry allowed and data verified");
    return !unlink(RETRY_FILE) && !unlink(LINUX_FILE) && flush_volume("/home", true) &&
           reading("Linux TRIM", &end) && near_bytes(end.outer, start.outer) &&
           near_bytes(end.inner, start.inner) && pattern("/home/keep", 4096, false) &&
           pattern("/run/outer/keep", 4096, false);
}
