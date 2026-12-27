/* Check only the Windows hibernation filename. Even readdir() on NTFS3
 * can instantiate unrelated junctions and change their in-memory metadata.
 * Keep the case-sensitive mount and the old C-locale case-insensitive test.
 * The fixed name has 11 letters, so at most 2048 lookups are needed. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef UNSPLIT_RESTART
#include <string.h>

/* Only for the restart paths. The caller also verifies the request,
 * Windows shutdown time, servicing state and the NTFS read-write probe. */
static int inactive(int dir, const char *name, const struct stat *st) {
    if (!S_ISREG(st->st_mode) || st->st_nlink!=1 || st->st_size < (16<<20)) return 0;
    int fd=openat(dir,name,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if (fd<0) return 0;
    unsigned char page[4096], blank[4096]={0};
    struct stat now;
    int ok=!fstat(fd,&now) && st->st_dev==now.st_dev && st->st_ino==now.st_ino &&
        read(fd,page,sizeof page)==sizeof page &&
        (!memcmp(page,blank,sizeof page) || !memcmp(page,"WAKE",4));
    close(fd);
    return ok;
}
#endif

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int dir = open(argv[1], O_DIRECTORY | O_NOFOLLOW | O_RDONLY | O_CLOEXEC);
    if (dir < 0) {
        perror("Cannot open Windows root");
        return 2;
    }
    char name[] = "hiberfil.sys";
#ifdef UNSPLIT_RESTART
    int seen=0;
#endif
    for (;;) {
        struct stat st;
        if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW | AT_NO_AUTOMOUNT) == 0) {
#ifdef UNSPLIT_RESTART
            if (seen++ || !inactive(dir,name,&st)) {
                fputs("Resume Windows before switching to Linux.\n", stderr);
                return 1;
            }
#else
            fputs("Hibernation file present.\n", stderr);
            return 1;
#endif
        } else if (errno != ENOENT) {
            perror("Cannot exclude Windows hibernation");
            return 2;
        }
        /* Advance one spelling, using the letters as a binary counter. */
        char *p = name;
        for (; *p; ++p) {
            if (*p == '.') continue;
            if (*p >= 'a') {
                *p -= 'a' - 'A';
                break;
            }
            *p += 'a' - 'A';
        }
        if (!*p) return 0;
    }
}
