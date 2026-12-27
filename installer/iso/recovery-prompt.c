/* Local tty1 only in the signed initrd. No password on a command
 * line, in an environment variable, on the serial port or on a USB disk. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/magic.h>
#include <linux/vt.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/statfs.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

/* A console takeover can split ordinary serial writes. Emit each readiness
 * signal as a single kernel log record. Neither signal contains input. */
static int signal_ready(const char *message) {
    int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return 1;
    int failed = write(fd, message, strlen(message)) != (ssize_t)strlen(message);
    close(fd);
    return failed;
}

static int input(int fd, char *out, const char *id) {
    struct timespec started, now;
    if (clock_gettime(CLOCK_MONOTONIC, &started)) return 1;
#ifdef UNSPLIT_FIXTURE
    (void)id;
    if (dprintf(fd, "\r\nUnsplit disposable disk test\r\n"
                "Pair the test password with this virtual TPM? P to pair, Esc to cancel.\r\n") < 0) return 1;
    if (signal_ready("LAB awaiting pairing choice\n")) return 1;
#else
    if (dprintf(fd, "\r\nUnsplit   |   Experimental encrypted boot\r\n\r\n"
                "Linux administrators will be able to read and change Windows files.\r\n"
                "This PC's TPM will unlock Windows storage for this signed Linux build.\r\n"
                "A failed write can cause data loss. Have a backup and offline recovery key.\r\n"
                "Cancel unless you requested pairing and the key ID matches your copy.\r\n"
                "Match the recovery key ID   %.8s-%.4s-%.4s-%.4s-%.12s\r\n"
                "P   Pair now      Esc   Cancel\r\n",id,id+8,id+12,id+16,id+20) < 0) return 1;
    if (signal_ready("Unsplit awaiting local consent\n")) return 1;
#endif
    int n = 0, paired = 0;
    for (;;) {
        struct pollfd p = { .fd = fd, .events = POLLIN };
        struct vt_stat vt;
        if (clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec-started.tv_sec >= 300) return 1;
        int ready = poll(&p, 1, 500);
        if (ready < 0 || ioctl(fd, VT_GETSTATE, &vt) || vt.v_active != 1) return 1;
        if (!ready) continue;
        char ch;
        if (p.revents != POLLIN || read(fd, &ch, 1) != 1 || ch == 27) return 1;
        if (!paired) {
            if (ch != 'p' && ch != 'P') return 1;
            paired = 1;
#ifdef UNSPLIT_FIXTURE
            if (dprintf(fd, "Enter the 48 test digits. Never use a personal recovery key.\r\n") < 0) return 1;
            if (signal_ready("LAB masked entry ready\n")) return 1;
#else
            if (dprintf(fd, "Type the 48 recovery digits without dashes, then press Enter.\r\n") < 0) return 1;
            if (signal_ready("Unsplit masked input ready\n")) return 1;
#endif
            continue;
        }
        if (ch == '\r' || ch == '\n') return n != 48;
        if (ch == '\b' || ch == 127) {
            if (n > 0) {
                n--;
                out[n+n/6] = 0;
                if (dprintf(fd, "\b \b%s", n && !(n%6) ? "\b \b" : "") < 0) return 1;
            }
            continue;
        }
        if (ch < '0' || ch > '9' || n >= 48) return 1;
        if (n && !(n%6)) out[n+n/6-1] = '-';
        out[n+n/6] = ch;
        if (dprintf(fd, "%s*", n && !(n%6) ? " " : "") < 0) return 1;
        n++;
    }
}

int main(int argc, char **argv) {
    const char *id = NULL;
#ifdef UNSPLIT_FIXTURE
    (void)argc;
    (void)argv;
#else
    if (argc != 2 || strlen(argv[1]) != 32 ||
        strspn(argv[1],"0123456789abcdef") != 32 || strspn(argv[1],"0")==32) return 1;
    id = argv[1];
#endif
    struct statfs fs;
    struct termios old, raw;
    char value[55] = {0};
    if (prctl(PR_SET_DUMPABLE,0) || mlock(value,sizeof value) ||
        statfs("/run/secret", &fs) || fs.f_type != TMPFS_MAGIC) return 1;
    int fd = open("/dev/tty1", O_RDWR | O_NOCTTY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0 || tcgetattr(fd,&old)) return 1;
    raw = old;
    cfmakeraw(&raw);
    if (tcsetattr(fd,TCSAFLUSH,&raw)) return 1;
    int rc = input(fd,value,id);
    if (tcsetattr(fd,TCSAFLUSH,&old)) rc = 1;
    close(fd);
    if (!rc) {
        int file = open("/run/secret/startup", O_CREAT|O_WRONLY|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
        if (file < 0 || write(file,value,sizeof value) != sizeof value || close(file)) rc = 1;
    }
    explicit_bzero(value,sizeof value);
    return rc;
}
