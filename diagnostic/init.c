/* Checks 01 and 02 have no physical disk nodes. Checks 03 to 05 use paired USB images. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <unistd.h>

#if defined(SHARE_CHECK) && (!defined(DESKTOP_CHECK) || !defined(SYSTEM_CHECK) || !defined(PERSIST_CHECK) || !defined(STORAGE_CHECK) || defined(CYCLE_LAB))
#error Check 06 requires the paired USB desktop
#endif
#if defined(DESKTOP_CHECK) && !defined(SYSTEM_CHECK) && !defined(CYCLE_LAB)
#error Desktop checks require a paired system or a lab fixture
#endif

static int serial = -1;
static bool ok = true;

static void line(const char *format, ...) {
    char buf[192];
    va_list args;
    va_start(args, format);
    vsnprintf(buf, sizeof buf, format, args);
    va_end(args);
    dprintf(STDOUT_FILENO, "%s\n", buf);
    if (serial >= 0)
        dprintf(serial, "%s\n", buf);
}

static void check(bool value, const char *test) {
    line("  %-6s %s", value ? "OK" : "CHECK", test);
    ok = ok && value;
}

static bool contains(const char *file, const char *text) {
    FILE *stream = fopen(file, "re");
    if (!stream) return false;
    char buf[512];
    bool found = false;
    while (fgets(buf, sizeof buf, stream))
        if (strstr(buf, text)) { found = true; break; }
    fclose(stream);
    return found;
}

static bool load_module(const char *name) {
    char file[96];
    snprintf(file, sizeof file, "/drivers/%s.ko", name);
    int fd = open(file, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return false;
    int rc = syscall(SYS_finit_module, fd, "", 0);
    int err = errno;
    close(fd);
    if (rc && err != EEXIST) {
        line("  Module %s failed (%d)", name, err);
        return false;
    }
    return true;
}

#ifdef STORAGE_CHECK
#include "storage.h"
#ifdef PERSIST_CHECK
#include "persist.h"
#ifdef SYSTEM_CHECK
#include "system.h"
#endif
#endif
#else
static bool layout(unsigned *disks, unsigned *parts) {
    *disks = *parts = 0;
    unsigned mask = 0;
    DIR *dir = opendir("/sys/class/block");
    if (!dir) return false;
    struct dirent *e;
    while ((e = readdir(dir))) {
        unsigned controller, ns, partition;
        int len = -1;
        if (sscanf(e->d_name, "nvme%un%up%u%n", &controller, &ns, &partition, &len) == 3 &&
            len > 0 && e->d_name[len] == 0) {
            (*parts)++;
            if (partition >= 1 && partition <= 7) mask |= 1u << (partition - 1);
        } else if (sscanf(e->d_name, "nvme%un%u%n", &controller, &ns, &len) == 2 &&
                   len > 0 && e->d_name[len] == 0) {
            (*disks)++;
        }
    }
    closedir(dir);
    return *disks == 1 && *parts == 7 && mask == 127;
}
#endif

#ifdef CYCLE_LAB
#include "cycles.h"
#else
int main(void) {
#ifdef SYSTEM_CHECK
    int phase = 0;
    if (getpid() == 1 && !access("/run/finish", X_OK)) {
        phase = finish_system();
        goto report;
    }
#endif
    if (getpid() != 1 || access("/unsplit-probe", F_OK) != 0) return 1;
    const unsigned long flags = MS_RDONLY | MS_NOSUID | MS_NOEXEC | MS_NODEV;
    bool sys = mount("sysfs", "/sys", "sysfs", flags, NULL) == 0;
    bool proc = mount("proc", "/proc", "proc", flags, NULL) == 0;
    bool vm = sys && contains("/sys/class/dmi/id/sys_vendor", "QEMU");
    if (vm) serial = open("/dev/ttyS0", O_WRONLY | O_CLOEXEC | O_NOCTTY);
    struct utsname u = {0};
    uname(&u);
    dprintf(STDOUT_FILENO, "\033[2J\033[H\033[1;36m");
#ifdef PERSIST_CHECK
#ifdef SHARE_CHECK
    line("  UNSPLIT     /     SHARED SPACE TEST     /     06");
#elif defined(DESKTOP_CHECK)
    line("  UNSPLIT     /     UBUNTU DESKTOP TEST     /     05");
#elif defined(SYSTEM_CHECK)
    line("  UNSPLIT     /     ALPINE USB BOOT     /     04");
#else
    line("  UNSPLIT     /     USB PERSISTENCE CHECK     /     03");
#endif
    dprintf(STDOUT_FILENO, "\033[0m");
    line("  Scratch image on paired USB only. No NVMe driver included.");
#elif defined(STORAGE_CHECK)
    line("  UNSPLIT     /     RAM STORAGE CHECK     /     02");
    dprintf(STDOUT_FILENO, "\033[0m");
    line("  Scratch files in RAM only. No physical disk drivers included.");
#else
    line("  UNSPLIT     /     REMOVABLE BOOT CHECK     /     01");
    dprintf(STDOUT_FILENO, "\033[0m");
    line("  Running in RAM. No disk filesystems will be mounted.");
#endif
    line("  Kernel %s", u.release);
    line("");
    check(sys && proc, "Read-only system interfaces");
    check(sys && access("/sys/firmware/efi", F_OK) == 0, "UEFI startup");
    check(strcmp(u.release, TARGET_RELEASE) == 0, "Expected kernel");
    check(sys && (vm || contains("/sys/class/dmi/id/product_name", "GU604VI")),
          "Target model or lab VM");
#ifdef PERSIST_CHECK
#ifdef SYSTEM_CHECK
    if (ok) phase = boot_system(vm);
report:
    check(phase != 0, "Nested Linux boot");
#else
    int phase = ok ? persistent(vm) : 0;
    check(phase != 0, "USB persistence stage");
#endif
#elif defined(STORAGE_CHECK)
    check(ok && isolated(), "Only RAM and loop devices visible");
    check(ok && load_module("ntfs3"), "NTFS3 kernel driver");
    if (ok) storage();
#else
    bool ready = ok;
    static const char *const drivers[] = { "vmd", "hkdf", "nvme-auth", "nvme-keyring",
                                           "nvme-core", "nvme", "ntfs3" };
    bool modules = ready;
    if (ready)
        for (size_t i = 0; i < sizeof drivers / sizeof *drivers; i++)
            if (!load_module(drivers[i])) modules = false;
    check(modules, "VMD, NVMe and filesystem modules");
    check(proc && contains("/proc/filesystems", "\tntfs3\n"), "NTFS3 registered");
    check(proc && contains("/proc/filesystems", "\text4\n"), "ext4 registered");
    check(sys && access("/sys/module/loop", F_OK) == 0, "Loop driver present");
    unsigned disks = 0, parts = 0;
    bool expected = false;
    for (int i = 0; i < 50 && ready; i++) {
        expected = layout(&disks, &parts);
        if (expected) break;
        usleep(100000);
    }
    check(expected, "Expected NVMe layout by count only");
    line("  NVMe namespaces %u     Partitions %u", disks, parts);
#endif
    line("");
    dprintf(STDOUT_FILENO, ok ? "\033[1;32m" : "\033[1;33m");
    line("  RESULT %s", ok ? "PASS" : "CHECK");
    dprintf(STDOUT_FILENO, "\033[0m");
    line("  Photograph this screen. No installation was attempted.");
#ifdef PERSIST_CHECK
    if (!ok) line("  Stop. Unplug after power-off. Do not retry.");
    else if (phase == 'A') line("  After power-off boot this USB once more to verify.");
    else line("  Unplug USB after power-off, then start normally.");
#else
    line("  Unplug USB after power-off, then start normally.");
#endif
    line("  Automatic power-off in 60 seconds.");
    for (unsigned left = 60; left; left = sleep(left)) {}
    line("  Powering off");
    reboot(RB_POWER_OFF);
    line("  Automatic power-off failed. Use the power button.");
    for (;;) pause();
}
#endif
