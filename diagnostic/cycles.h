/* Direct-kernel QEMU lab only. This entry point is excluded from the USB images. */
#include <sys/stat.h>
#include <sys/sysmacros.h>

static const unsigned long limits = MS_NODEV | MS_NOSUID | MS_NOEXEC | MS_NOATIME;

static bool volume_mount(bool ro) {
    return !mount("/dev/fixture", "/outer", "ntfs3", limits | (ro ? MS_RDONLY : 0),
                  ro ? "" : "sparse");
}

static bool fixture(void) {
    const char *const drivers[] = {"hkdf", "nvme-auth", "nvme-keyring", "nvme-core", "nvme", "ntfs3"};
    for (size_t i = 0; i < sizeof drivers / sizeof *drivers; ++i)
        if (!load_module(drivers[i])) return false;
    for (int i = 0; i < 100 && access("/sys/block/nvme0n1/dev", F_OK); ++i) usleep(20000);
    if (!contains("/sys/class/nvme/nvme0/serial", "UNSPLIT-CYCLES") ||
        !contains("/sys/class/nvme/nvme0/model", "QEMU NVMe") ||
        !contains("/sys/block/nvme0n1/size", POOL_MIB == 512 ? "1048576\n" : "524288\n") ||
        !access("/sys/block/nvme0n1/nvme0n1p1", F_OK)) return false;
    FILE *device = fopen("/sys/block/nvme0n1/dev", "re");
    if (!device) return false;
    unsigned major_id, minor_id;
    bool found = fscanf(device, "%u:%u", &major_id, &minor_id) == 2;
    fclose(device);
    if (!found || mknod("/dev/fixture", S_IFBLK | 0600, makedev(major_id, minor_id))) return false;
    return volume_mount(true) && contains("/outer/UNSPLIT.LAB", "UNSPLIT-CYCLES-v1\n") &&
           !umount("/outer");
}

static bool cycle(unsigned previous, unsigned next) {
    struct volume inner = {"/outer/root.ext4", "/dev/loop1", "/inner", "ext4", -1, false};
    int64_t before, written;
    if (!volume_mount(false)) return false;
    if (!previous) {
        if (!pattern("/outer/keep", 4096, true) || !seed() ||
            !attach(&inner, false) || !pattern("/inner/keep", 4096, true) || !detach(&inner))
            return false;
    } else {
        if (!pattern("/outer/keep", 4096, false) || !attach(&inner, false) ||
            !pattern("/inner/keep", 4096, false) ||
            !seeded_pattern("/inner/sample", PAYLOAD, false, previous) ||
            !discard() || !detach(&inner)) return false;
    }
    if (umount("/outer") || !volume_mount(true) || !available(&before) ||
        !attach(&inner, true) || !pattern("/inner/keep", 4096, false) ||
        !access("/inner/sample", F_OK) || errno != ENOENT ||
        !detach(&inner) || umount("/outer")) return false;
    written = before;
    if (next && (!volume_mount(false) || !attach(&inner, false) ||
                 !seeded_pattern("/inner/sample", PAYLOAD, true, next) ||
                 !detach(&inner) || !available(&written) || umount("/outer"))) return false;
    line("CYCLE %u %u %lld %lld", previous, next, (long long)before, (long long)written);
    return true;
}

int main(void) {
    if (getpid() != 1 || access("/unsplit-probe", F_OK)) return 1;
    check(!mount("sysfs", "/sys", "sysfs", MS_RDONLY | limits, NULL) &&
          !mount("proc", "/proc", "proc", MS_RDONLY | limits, NULL) &&
          contains("/sys/class/dmi/id/sys_vendor", "QEMU") && isolated(), "QEMU before discovery");
    unsigned previous = 0, next = 0;
    char command[512] = {0};
    FILE *stream = fopen("/proc/cmdline", "re");
    if (stream) {
        if (!fgets(command, sizeof command, stream)) ok = false;
        fclose(stream);
    }
    const char *args = strstr(command, "unsplit.lab=");
    check(args && sscanf(args, "unsplit.lab=%u,%u", &previous, &next) == 2 &&
          (previous || next) && (!next || next == previous + 1), "lab request");
    if (ok) check(fixture(), "private NTFS fixture");
    if (ok) check(cycle(previous, next), "verify, trim and write");
    line("LAB %s", ok ? "PASS" : "CHECK");
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
