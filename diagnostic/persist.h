/* Paired USB checks only. No partitioning, formatting or writable internal disk path. */
#include <sys/stat.h>
#include <sys/sysmacros.h>

#ifdef SHARE_CHECK
#define USB_DIR "/usb/UNSPLIT6"
#elif defined(DESKTOP_CHECK)
#define USB_DIR "/usb/UNSPLIT5"
#elif defined(SYSTEM_CHECK)
#define USB_DIR "/usb/UNSPLIT4"
#else
#define USB_DIR "/usb/UNSPLIT3"
#endif
static const char pool[] = USB_DIR "/POOL.IMG";
static const char state[] = "/outer/USBTEST";
static const unsigned long restrict_mount = MS_NODEV | MS_NOSUID | MS_NOEXEC | MS_NOATIME;
static struct volume host = {pool, "/dev/loop0", "/outer", "ntfs3", -1, false};
static struct volume guest = {"/outer/root.ext4", "/dev/loop1", "/inner", "ext4", -1, false};
static unsigned char token[32];
static bool usb_mounted;

static bool exact_file(const char *path, void *data, size_t size) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return false;
    struct stat st;
    bool valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size == (off_t)size &&
                 read(fd, data, size) == (ssize_t)size;
    return !close(fd) && valid;
}

static bool sysfs_equals(const char *path, const char *expected) {
    char value[64];
    FILE *file = fopen(path, "re");
    if (!file) return false;
    bool match = fgets(value, sizeof value, file) && !strcmp(value, expected);
    return !fclose(file) && match;
}

static bool usb_device(bool vm) {
    if (!isolated() || !load_module("nls_iso8859-1") || !load_module("ntfs3") ||
        !load_module("usb-storage") || !load_module("uas")) return false;
    for (int i = 0; i < 150 && access("/sys/block/sda/sda1/dev", F_OK); ++i) usleep(100000);
    char path[512];
    ssize_t len = readlink("/sys/block/sda", path, sizeof path - 1);
    if (len < 1) return false;
    path[len] = 0;
    if (!strstr(path, "/usb") || !sysfs_equals("/sys/block/sda/removable", "1\n") ||
        !sysfs_equals("/sys/block/sda/sda1/dev", "8:1\n") ||
        !sysfs_equals("/sys/block/sda/sda1/start", "2048\n") ||
        !access("/sys/block/sda/sda2", F_OK) || !access("/sys/block/sdb", F_OK) ||
        !access("/sys/block/nvme0n1", F_OK)) return false;
    if (!vm && (!contains("/sys/block/sda/device/model", "SanDisk 3.2Gen1") ||
                !sysfs_equals("/sys/block/sda/size", "120164352\n") ||
                !sysfs_equals("/sys/block/sda/sda1/size", "33554432\n"))) return false;
    return !mknod("/dev/paired", S_IFBLK | 0600, makedev(8, 1));
}

static bool open_pool(bool ro) {
    unsigned char tag[sizeof token];
    struct stat st;
    if (mount("/dev/paired", "/usb", "vfat", restrict_mount | (ro ? MS_RDONLY : 0),
              "umask=0077,errors=remount-ro")) return false;
    usb_mounted = true;
    return exact_file(USB_DIR "/PAIR.ID", tag, sizeof tag) &&
           !memcmp(tag, token, sizeof tag) && !lstat(pool, &st) && S_ISREG(st.st_mode) &&
           st.st_nlink == 1 && st.st_size == POOL_MIB * MIB && attach(&host, ro);
}

static bool close_pool(void) {
    if (!detach(&guest) || !detach(&host)) return false;
    if (usb_mounted && umount("/usb")) return false;
    usb_mounted = false;
    return true;
}

static int stage(void) {
    unsigned char info[sizeof token + 1];
    if (!exact_file(state, info, sizeof info) || memcmp(info, token, sizeof token) ||
        !pattern("/outer/keep", 4096, false)) return 0;
    int id = info[sizeof token];
    return id >= 'A' && id <= 'C' ? id : 0;
}

#ifndef SYSTEM_CHECK
static bool sample_ok(int id) {
    if (!pattern("/inner/keep", 4096, false)) return false;
    if (id == 'B') return pattern("/inner/sample", PAYLOAD, false);
    return access("/inner/sample", F_OK) && errno == ENOENT;
}

static bool advance(int id) {
    if (!open_pool(false) || stage() != id || !attach(&guest, false) || !sample_ok(id))
        return false;
    if (id == 'A') {
        if (!pattern("/inner/sample", PAYLOAD, true)) return false;
    } else if (id != 'B' || !discard()) return false;
    if (!detach(&guest)) return false;
    int fd = open(state, O_WRONLY | O_NOFOLLOW);
    if (fd < 0) return false;
    unsigned char next = id + 1;
    bool good = pwrite(fd, &next, 1, sizeof token) == 1 && !fsync(fd);
    return !close(fd) && good && close_pool();
}

static int persistent(bool vm) {
    int id = 0;
    int64_t before = 0, after = 0;
    check(usb_device(vm), "Single removable USB partition");
    if (ok) check(exact_file("/pair.id", token, sizeof token) && open_pool(true) &&
                  (id = stage()) && available(&before), "Paired scratch image, read-only");
    if (ok) check(attach(&guest, true) && sample_ok(id) && close_pool(),
                  id == 'B' ? "Previous boot: every byte verified" : "Initial markers and sample state");
    if (ok && id == 'C') {
        line("  COMPLETE     Read-only recheck. No new trial.");
        return id;
    }
    if (ok) {
        line(id == 'A' ? "  1 / 2     WRITE" : "  2 / 2     VERIFY AND RECLAIM");
        check(advance(id), id == 'A' ? "Write and sync 32 MiB" : "Delete and TRIM");
    }
    if (ok) check(open_pool(true) && stage() == id + 1 && available(&after) &&
                  attach(&guest, true) && sample_ok(id + 1) && close_pool(), "Final read-only verification");
    if (ok) {
        line("  USB image NTFS free KiB    %lld -> %lld", (long long)before / 1024,
             (long long)after / 1024);
        check(id == 'A' ? before - after >= PAYLOAD : after - before >= PAYLOAD - MIB,
              "Expected change in free space");
    }
    if (!ok) {
        line("  Stage stopped, errno %d", errno);
        sync();
        if (!close_pool()) line("  CHECK  Unmount failed");
        sync();
    }
    return ok ? id : 0;
}
#endif
