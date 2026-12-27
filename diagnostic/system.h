/* USB 04 through 06 run a pinned init as PID 1, then pivot into RAM to unmount. */
#define OPENSSL_API_COMPAT 0x10100000L
#include <openssl/sha.h>
#include <time.h>

#ifdef DESKTOP_CHECK
#define SYSTEM_NAME "Ubuntu"
#define SYSTEM_IMAGE "/outer/desktop.ext4"
#define SYSTEM_MIB 256
#define SESSION_TEST "Xorg, IceWM, D-Bus and user desktop"
#else
#define SYSTEM_NAME "Alpine"
#define SYSTEM_IMAGE "/outer/alpine.ext4"
#define SYSTEM_MIB 64
#define SESSION_TEST "Alpine 3.22.8 PID 1, shell, apk and syslog"
#endif

static struct volume system_root = {
    SYSTEM_IMAGE, "/dev/loop2", "/system", "ext4", -1, false
};

static bool file_hash(const char *path, off_t size, unsigned char *digest) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return false;
    struct stat st;
    SHA256_CTX ctx;
    bool good = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size == size &&
                st.st_nlink == 1 && SHA256_Init(&ctx);
    static unsigned char buffer[65536];
    while (good && size > 0) {
        ssize_t n = read(fd, buffer, sizeof buffer);
        good = n > 0 && SHA256_Update(&ctx, buffer, n);
        if (good) size -= n;
    }
    return !close(fd) && good && SHA256_Final(digest, &ctx);
}

#ifndef SHARE_CHECK
static bool sample_valid(const char *sample, const char *receipt, char *value) {
    unsigned char digest[32];
    if (!file_hash(sample, PAYLOAD, digest) || !exact_file(receipt, value, 64)) return false;
    char hex[65];
    for (int i = 0; i < 32; i++) snprintf(hex + i*2, 3, "%02x", digest[i]);
    return !memcmp(hex, value, 64);
}

#endif

static bool absent(const char *path) {
    struct stat st;
    return lstat(path, &st) && errno == ENOENT;
}

#ifdef SHARE_CHECK
#include "share.h"
#endif

static bool inspect_system(int id, bool ro) {
    unsigned char actual[32], expected[32];
    if (stage() != id || !exact_file("/system.sha", expected, 32) ||
        !file_hash(system_root.image, SYSTEM_MIB*MIB, actual) || memcmp(actual, expected, 32) ||
        !attach(&system_root, true) || !attach(&guest, ro) ||
        !pattern("/inner/keep", 4096, false)) return false;
#ifdef SHARE_CHECK
    return id == 'A' && fresh_pool();
#else
    char receipt[64];
    if (id == 'A') return absent("/inner/sample") && absent("/inner/sample.sha");
    return id == 'B' && sample_valid("/inner/sample", "/inner/sample.sha", receipt);
#endif
}

#if defined(DESKTOP_CHECK) && !defined(SHARE_CHECK)
static bool wallpaper_check(char phase) {
    char mode;
    uint32_t pixel;
    int fd = open("/old/home/sample", O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return false;
    bool valid = read(fd, &pixel, sizeof pixel) == sizeof pixel;
    if (close(fd) || !valid || !exact_file("/selection", &mode, 1)) return false;
    const char *name = pixel == 0x072442 ? "Lagoon" : pixel == 0x391c52 ? "Ember" :
                       pixel == 0x18154c ? "Iris" : NULL;
    const char *method = phase == 'A' ? (mode == 'K' ? "keyboard" :
                         mode == 'T' && pixel == 0x072442 ? "timer" : NULL) :
                         (mode == 'D' ? "disk" : NULL);
    if (!name || !method) return false;
    line("  Wallpaper         %s / %s", name, method);
    return true;
}
#endif

/* The measured RTC on this development laptop is UTC+8. Only adjust this
   boot's volatile system time. No RTC device, firmware or time service. */
static bool diagnostic_clock(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now)) return false;
    now.tv_sec -= 8*3600;
    struct stat image;
    /* Bound both directions. The VM can present a wrapped RTC year.
       This paired trial is calibrated for the week it was prepared. */
    if (stat("/system/sbin/init", &image) || now.tv_sec < image.st_mtime - 300 ||
        now.tv_sec > image.st_mtime + 7*86400)
        return false;
    return !clock_settime(CLOCK_REALTIME, &now);
}

static bool ram_shutdown(char id) {
    if (mount("tmpfs", "/system/run", "tmpfs", MS_NODEV | MS_NOSUID, "size=12m") ||
        mkdir("/system/run/old", 0700) || mkdir("/system/run/usb", 0700) ||
        mkdir("/system/run/outer", 0700) || mkdir("/system/run/dev", 0700)) return false;
    int fd = open("/system/run/phase", O_CREAT | O_WRONLY | O_EXCL, 0400);
    if (fd < 0 || write(fd, &id, 1) != 1 || close(fd)) return false;
    int src = open("/init", O_RDONLY);
    int dst = open("/system/run/finish", O_CREAT | O_WRONLY | O_EXCL, 0500);
    if (src < 0 || dst < 0) return false;
    char block[8192];
    ssize_t n;
    while ((n = read(src, block, sizeof block)) > 0)
        if (write(dst, block, n) != n) return false;
    return !n && !close(src) && !close(dst);
}

static bool move_mountpoint(const char *from, const char *to) {
    return !mount(from, to, NULL, MS_MOVE, NULL);
}

static void enter_system(char id, bool vm) {
    if (!ram_shutdown(id) || mount("tmpfs", "/system/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=1m") ||
        mknod("/system/dev/console", S_IFCHR | 0600, makedev(5, 1)) ||
        mknod("/system/dev/null", S_IFCHR | 0666, makedev(1, 3)) ||
        mknod("/system/dev/urandom", S_IFCHR | 0444, makedev(1, 9)) ||
        (vm && mknod("/system/dev/ttyS0", S_IFCHR | 0600, makedev(4, 64)))) return;
    /* The mounted filesystems now hold the autoclearing loop devices. */
    if (close(system_root.fd) || close(guest.fd) || close(host.fd) ||
        !move_mountpoint("/proc", "/system/proc") || !move_mountpoint("/sys", "/system/sys") ||
        !move_mountpoint("/usb", "/system/run/usb") ||
        !move_mountpoint("/outer", "/system/run/outer") ||
        !move_mountpoint("/inner", "/system/home") || chdir("/system") ||
        !move_mountpoint(".", "/") || chroot(".") || chdir("/")) return;
    execl("/sbin/init", "/sbin/init", (char *)NULL);
}

static int boot_system(bool vm) {
    int id = 0;
    check(usb_device(vm), "Single removable USB partition");
#ifdef DESKTOP_CHECK
    if (ok) check(load_module("hid") && load_module("hid-generic") && load_module("usbhid"),
                  "USB keyboard drivers");
#endif
    if (ok) check(exact_file("/pair.id", token, sizeof token) && open_pool(true) &&
                  ((id = stage()) == 'A' || id == 'B'), "Paired USB and boot stage");
    if (ok) check(inspect_system(id, true), SYSTEM_NAME " image and home state");
    if (ok) check(diagnostic_clock(), "Temporary UTC adjustment");
    if (ok && id == 'A')
        check(detach(&system_root) && close_pool() && open_pool(false) &&
              inspect_system(id, false), "Prepared writable home");
    if (ok) {
#ifdef SHARE_CHECK
        line("  Single boot. Choose a Linux workload on the desktop.");
#else
        line(id == 'A' ? "  1 / 2     BOOT AND SAVE" : "  2 / 2     READ-ONLY BOOT");
#ifdef DESKTOP_CHECK
        if (id == 'A') line("  On the desktop, press 1, 2 or 3 to choose a sky.");
#endif
#endif
        enter_system(id, vm);
        line("  " SYSTEM_NAME " handoff failed, errno %d", errno);
        sync();
    } else {
        detach(&system_root);
        close_pool();
    }
    return 0;
}

/* The guest session execs this as PID 1. The program and phase
   live in tmpfs, so the ext4 root can be released before closing NTFS. */
static int finish_system(void) {
    char id = 0;
    if (!access("/dev/ttyS0", F_OK)) serial = open("/dev/ttyS0", O_WRONLY | O_NOCTTY);
#ifdef SHARE_CHECK
    check(exact_file("/run/phase", &id, 1) && id == 'A' && !access("/run/verified", F_OK),
          SESSION_TEST);
    if (ok) check(exercise_pool(), "Shared allocation, TRIM and markers");
#else
    char seen[64], receipt[64];
    bool session = exact_file("/run/phase", &id, 1) && (id == 'A' || id == 'B') &&
                   exact_file("/run/verified", seen, sizeof seen);
    check(session, SESSION_TEST);
#endif
    bool moved = !chdir("/run") && !syscall(SYS_pivot_root, ".", "old") && !chdir("/");
    if (!moved) { sync(); return 0; }
#ifndef SHARE_CHECK
    bool files = session && sample_valid("/old/home/sample", "/old/home/sample.sha", receipt) &&
                 !memcmp(receipt, seen, sizeof seen);
#ifdef DESKTOP_CHECK
    files = files && wallpaper_check(id);
#endif
    check(files, id == 'A' ? "Saved and checked 32 MiB in /home" : "Previous boot: all 32 MiB verified");
    if (files) line("  Sample SHA-256    %.16s...", receipt);
#endif
    bool closed = move_mountpoint("/old/dev", "/dev") && !umount("/old/proc") &&
                  !umount("/old/sys") && !umount("/old/home") && !umount("/old");
    check(closed, "Home and " SYSTEM_NAME " root unmounted");
    if (ok && id == 'A') {
        int fd = open(state, O_WRONLY | O_NOFOLLOW);
#ifdef SHARE_CHECK
        const char *next = "C", *message = "Single boot complete";
        id = 'C';
#else
        const char *next = "B", *message = "Next boot is read-only";
#endif
        bool saved = fd >= 0 && pwrite(fd, next, 1, 32) == 1 && !fsync(fd);
        check(fd >= 0 && !close(fd) && saved, message);
    }
    check(!umount("/outer") && !umount("/usb"), "NTFS and USB unmounted");
    return ok ? id : 0;
}
