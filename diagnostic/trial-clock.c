/* Initialize the kernel clock for early writes using the selected Mint root.
 * Match Mint's systemd clock_is_localtime() and clock_set_timezone(). No RTC
 * device, time service or executable from Mint is used. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/openat2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

/* Absolute zoneinfo symlinks must resolve inside the offline installation. */
static int open_in(int root, const char *path, int flags) {
    struct open_how how = {
        .flags = flags | O_CLOEXEC,
        .resolve = RESOLVE_IN_ROOT | RESOLVE_NO_MAGICLINKS | RESOLVE_NO_XDEV
    };
    return syscall(SYS_openat2, root, path, &how, sizeof(how));
}

static int regular(int root, const char *path, off_t limit) {
    struct stat st;
    int fd = open_in(root, path, O_RDONLY | O_NONBLOCK | O_NOCTTY);
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size > limit) {
        if (fd >= 0) close(fd);
        return -1;
    }
    return fd;
}

static int local_rtc(int root) {
    /* Missing adjtime is the normal UTC default. A broken link is an error. */
    int link = open_in(root, "etc/adjtime", O_PATH | O_NOFOLLOW);
    if (link < 0) return errno == ENOENT ? 0 : -1;
    close(link);
    int fd = regular(root, "etc/adjtime", 4096);
    if (fd < 0) return -1;
    FILE *file = fdopen(fd, "r");
    if (!file) {
        close(fd);
        return -1;
    }
    char *line = NULL;
    size_t size = 0;
    int result = -1;
    for (int i = 0; i < 3; ++i) {
        ssize_t n = getline(&line, &size, file);
        if (n < 0) {
            if (feof(file)) result = 0;
            break;
        }
        if (memchr(line, 0, n)) break;
        if (i == 2) {
            line[strcspn(line, "\r\n")] = 0;
            if (!strcmp(line, "LOCAL")) result = 1;
            if (!strcmp(line, "UTC") || !*line) result = 0;
        }
    }
    free(line);
    fclose(file);
    return result;
}

/* libc silently falls back to UTC for some unreadable or truncated TZif
 * files. Check the block sizes first, leaving the actual rules to libc. */
static int zone_blocks(int fd) {
    struct stat st;
    if (fstat(fd, &st)) return -1;
    off_t pos = 0;
    for (int width = 4; width <= 8; width += 4) {
        struct {
            char magic[4], version, reserved[15];
            uint32_t utc, standard, leap, times, types, chars;
        } h;
        if (pread(fd, &h, sizeof(h), pos) != sizeof(h) || memcmp(h.magic, "TZif", 4))
            return -1;
        uint64_t times = ntohl(h.times), types = ntohl(h.types), chars = ntohl(h.chars);
        if (!types || types > 256 || !chars) return -1;
        pos += sizeof(h) + times * (width+1) + types * 6 + chars +
               (uint64_t)ntohl(h.leap) * (width+4) + ntohl(h.standard) + ntohl(h.utc);
        if (pos > st.st_size) return -1;
        if (width == 4 && !h.version) return 0;
        if (h.version < '2' || h.version > '4') return -1;
    }
    return 0;
}

static int minutes_east(int root, time_t raw, int *minutes) {
    /* Resolve the file first. libc follows /proc/self/fd in the initramfs,
     * so neither TZ nor an absolute symlink can pick the builder's zone. */
    int fd = regular(root, "etc/localtime", 1024 * 1024);
    if (fd < 0) return -1;
    char path[64];
    snprintf(path, sizeof(path), ":/proc/self/fd/%d", fd);
    struct tm tm;
    int result = -1;
    if (!zone_blocks(fd) && !setenv("TZ", path, 1)) {
        tzset();
        if (localtime_r(&raw, &tm) && tm.tm_gmtoff >= -15*3600 && tm.tm_gmtoff <= 15*3600) {
            *minutes = tm.tm_gmtoff / 60;
            result = 0;
        }
    }
    close(fd);
    return result;
}

#ifndef TRIAL_CLOCK_TEST
static int offset_ms(long long *value) {
    struct timespec real, boot;
    if (clock_gettime(CLOCK_REALTIME, &real) || clock_gettime(CLOCK_BOOTTIME, &boot))
        return -1;
    *value = (real.tv_sec - boot.tv_sec) * 1000LL + (real.tv_nsec - boot.tv_nsec) / 1000000;
    return 0;
}

static int initialize(int minutes) {
    /* The first timezone-only call performs the same conversion systemd
     * would do later. Its subsequent call cannot apply a second shift. */
    const struct timezone tz = { .tz_minuteswest = -minutes, .tz_dsttime = 0 };
    long long before, after;
    if (offset_ms(&before) || syscall(SYS_settimeofday, NULL, &tz) || offset_ms(&after)) {
        perror("trial clock");
        return 1;
    }
    long long error = after - before + minutes * 60000LL;
    if (error < -1000 || error > 1000) {
        fputs("Unexpected early system clock adjustment\n", stderr);
        return 1;
    }
    return 0;
}
#endif

int main(int argc, char **argv) {
#ifdef TRIAL_CLOCK_TEST
    /* Test binary has no code to set time. */
    if (argc != 3 && argc != 4) return 1;
    time_t raw = strtoll(argv[2], NULL, 10);
#else
    if ((argc != 2 && ((argc != 3 && argc != 4) || strcmp(argv[2], "--native"))) || getppid() != 1) return 1;
    time_t raw = time(NULL);
    struct statvfs fs;
    if (raw == (time_t)-1 || statvfs(argv[1], &fs) || !(fs.f_flag & ST_RDONLY)) return 1;
#endif
    int root = open(argv[1], O_PATH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (root < 0) return 1;
#ifndef TRIAL_CLOCK_TEST
    /* Resolve absolute symlinks as switch_root will, before any writable
     * mount. Only hand off to the installed systemd we checked. */
    if (argc >= 3) {
        int init = regular(root, "sbin/init", 128*1024*1024);
        int systemd = regular(root, "usr/lib/systemd/systemd", 128*1024*1024);
        struct stat a, b;
        if (init < 0 || systemd < 0 || fstat(init, &a) || fstat(systemd, &b) ||
            a.st_dev != b.st_dev || a.st_ino != b.st_ino || !(a.st_mode & 0111) || !a.st_size)
            return 1;
        close(init);
        close(systemd);
    }
#endif
    int local = local_rtc(root), minutes = 0;
    if (local < 0 || (local && minutes_east(root, raw, &minutes))) {
        fputs("Cannot determine the installed Mint clock policy\n", stderr);
        return 1;
    }
    close(root);
    if (argc == 4) {
        char expected[20];
        snprintf(expected, sizeof expected, "%c%+04d", local ? 'L' : 'U', -minutes);
        if (strcmp(argv[3], expected)) {
            fputs("Windows and Linux disagree about the hardware clock\n", stderr);
            return 1;
        }
    }
#ifdef TRIAL_CLOCK_TEST
    printf("%s %d\n", local ? "LOCAL" : "UTC", minutes);
    return 0;
#else
    return local ? initialize(minutes) : 0;
#endif
}
