/* Shared storage helpers. Only a pinned read-only system root is executable. */
#include <linux/fs.h>
#include <linux/loop.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/statvfs.h>

#define MIB (1024u * 1024u)
#ifdef DESKTOP_CHECK
#define POOL_MIB 512u
#else
#define POOL_MIB 256u
#endif
#define PAYLOAD (32u * MIB)

static bool isolated(void) {
    DIR *dir = opendir("/sys/class/block");
    if (!dir) return false;
    bool safe = true;
    struct dirent *e;
    errno = 0;
    while ((e = readdir(dir))) {
        const char *s = e->d_name;
        if (!strcmp(s, ".") || !strcmp(s, "..")) continue;
        if (!strncmp(s, "loop", 4)) s += 4;
        else if (!strncmp(s, "ram", 3)) s += 3;
        else { safe = false; break; }
        if (!*s || s[strspn(s, "0123456789")]) { safe = false; break; }
    }
    if (errno) safe = false;
    closedir(dir);
    return safe;
}

struct volume {
    const char *image, *loop, *folder, *type;
    int fd;
    bool mounted;
};

static bool attach(struct volume *v, bool ro) {
    int flags = ro ? O_RDONLY : O_RDWR;
    int file = open(v->image, flags | O_NOFOLLOW);
    if (file < 0) return false;
    int fd = open(v->loop, flags);
    struct loop_config config = {.fd = (unsigned)file};
    config.info.lo_flags = LO_FLAGS_AUTOCLEAR | (ro ? LO_FLAGS_READ_ONLY : 0);
    bool configured = fd >= 0 && ioctl(fd, LOOP_CONFIGURE, &config) == 0;
    close(file);
    if (!configured) {
        if (fd >= 0) close(fd);
        return false;
    }
    v->fd = fd;
    unsigned long options = MS_NODEV | MS_NOSUID | MS_NOEXEC | MS_NOATIME;
#ifdef SYSTEM_CHECK
    if (ro && !strcmp(v->folder, "/system") && !strcmp(v->loop, "/dev/loop2"))
        options &= ~MS_NOEXEC;
#endif
    if (ro) options |= MS_RDONLY;
    bool outer = !strcmp(v->type, "ntfs3");
    const char *data = outer ? (ro ? "" : "sparse") : (ro ? "noload" : "");
    v->mounted = mount(v->loop, v->folder, v->type, options, data) == 0;
    return v->mounted;
}

static bool detach(struct volume *v) {
    if (v->mounted && umount(v->folder)) return false;
    v->mounted = false;
    if (v->fd < 0) return true;
    int fd = v->fd;
    v->fd = -1;
    return close(fd) == 0;
}

#ifndef PERSIST_CHECK
static bool seed(void) {
#ifdef CYCLE_LAB
    static unsigned char journal[160 * MIB / 4096];
    int fd = open("/journal.map", O_RDONLY);
    if (fd < 0) return false;
    bool valid = read(fd, journal, sizeof journal) == sizeof journal;
    if (close(fd) || !valid) return false;
#endif
    int src = open("/blank.ext4", O_RDONLY);
    int dst = open("/outer/root.ext4", O_CREAT | O_EXCL | O_RDWR, 0600);
    static unsigned char buf[4096], zero[4096];
    bool good = src >= 0 && dst >= 0 && !ftruncate(dst, 160 * MIB);
    for (off_t offset = 0; good && offset < 160 * MIB; offset += sizeof buf) {
        good = read(src, buf, sizeof buf) == sizeof buf;
        if (!good) break;
        bool needed = memcmp(buf, zero, sizeof buf) != 0;
#ifdef CYCLE_LAB
        needed = needed || journal[offset / sizeof buf];
#endif
        if (needed) good = pwrite(dst, buf, sizeof buf, offset) == sizeof buf;
    }
    if (good) good = !fsync(dst);
    if (src >= 0) close(src);
    if (dst >= 0 && close(dst)) good = false;
    return good;
}
#endif

/* Compare every byte against a repeatable pattern after detaching both loops. */
static bool seeded_pattern(const char *path, size_t bytes, bool create, uint32_t x) {
    int fd = open(path, create ? O_WRONLY | O_CREAT | O_EXCL : O_RDONLY, 0600);
    if (fd < 0) return false;
    static uint32_t buffer[1024], actual[1024];
    bool good = true;
    for (size_t n = 0; good && n < bytes; n += sizeof buffer) {
        for (size_t i = 0; i < sizeof buffer / sizeof *buffer; i++)
            buffer[i] = (x = x * 1664525u + 1013904223u);
        if (create) good = write(fd, buffer, sizeof buffer) == sizeof buffer;
        else good = read(fd, actual, sizeof actual) == sizeof actual &&
                    !memcmp(buffer, actual, sizeof buffer);
    }
    if (good) good = create ? !fsync(fd) : read(fd, actual, 1) == 0;
    return close(fd) == 0 && good;
}

static bool pattern(const char *path, size_t bytes, bool create) {
    return seeded_pattern(path, bytes, create, 1);
}

#ifndef SYSTEM_CHECK
static bool available(int64_t *amount) {
    struct statvfs s;
    if (statvfs("/outer", &s)) return false;
    *amount = (int64_t)s.f_bavail * s.f_frsize;
    return *amount >= 0 && *amount <= POOL_MIB * MIB;
}

static bool discard(void) {
    int fd = open("/inner", O_DIRECTORY | O_RDONLY);
    if (fd < 0) return false;
    struct fstrim_range range = {.len = UINT64_MAX};
    bool good = !unlink("/inner/sample") && !syncfs(fd) && !ioctl(fd, FITRIM, &range);
    return close(fd) == 0 && good;
}
#endif

#if !defined(CYCLE_LAB) && !defined(PERSIST_CHECK)
static void storage(void) {
    struct volume outer = {"/blank.ntfs", "/dev/loop0", "/outer", "ntfs3", -1, false};
    struct volume inner = {"/outer/root.ext4", "/dev/loop1", "/inner", "ext4", -1, false};
    int64_t before = 0, after = 0, final = 0;
    check(attach(&outer, false) && pattern("/outer/keep", 4096, true) && seed(),
          "Sparse image in scratch NTFS");
    if (ok) check(attach(&inner, false) && pattern("/inner/keep", 4096, true) &&
                  detach(&inner) && available(&before), "ext4 initialized");
    if (ok) check(attach(&inner, false) && pattern("/inner/sample", PAYLOAD, true) &&
                  detach(&inner) && available(&after) && detach(&outer), "32 MiB written");
    if (ok) check(attach(&outer, false) && attach(&inner, false) &&
                  pattern("/inner/sample", PAYLOAD, false), "Every byte verified after remount");
    if (ok) check(discard() && detach(&inner) && detach(&outer), "Delete and TRIM");
    if (ok) check(attach(&outer, true) && available(&final) && attach(&inner, true) &&
                  pattern("/outer/keep", 4096, false) && pattern("/inner/keep", 4096, false) &&
                  access("/inner/sample", F_OK) && errno == ENOENT, "Read-only remount and markers");
    if (ok) {
        line("  NTFS free KiB    %lld -> %lld -> %lld", (long long)before / 1024,
             (long long)after / 1024, (long long)final / 1024);
        check(before - after >= PAYLOAD && final - after >= PAYLOAD - MIB,
              "Allocation and space return");
    } else line("  Storage error %d", errno);
    if (!detach(&inner) || !detach(&outer)) check(false, "Detach loops");
}
#endif
