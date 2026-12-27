/* Read only the offline SOFTWARE hive while the Windows volume is read-only.
 * Match the four registry checks in RestartRequest.ServicingRestart. A dirty
 * or unreadable hive cannot demonstrate a completed Windows update. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <hivex.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int absent(hive_h *h, hive_node_h node, const char *key) {
    errno = 0;
    return !hivex_node_get_child(h, node, key) && errno == 0;
}

static int ready(hive_h *h) {
    const char *path[] = {"Microsoft", "Windows", "CurrentVersion", NULL};
    hive_node_h node = hivex_root(h);
    for (size_t i = 0; node && path[i]; ++i)
        node = hivex_node_get_child(h, node, path[i]);
    if (!node) return 0;
    hive_node_h cbs = hivex_node_get_child(h, node, "Component Based Servicing");
    hive_node_h wu = hivex_node_get_child(h, node, "WindowsUpdate");
    if (!cbs || !wu) return 0;
    hive_node_h updates = hivex_node_get_child(h, wu, "Auto Update");
    return updates && absent(h, cbs, "RebootPending") &&
        absent(h, cbs, "RebootInProgress") && absent(h, cbs, "PackagesPending") &&
        absent(h, updates, "RebootRequired");
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int fd = open(argv[1], O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    struct stat st;
    unsigned char header[12];
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1 ||
        st.st_size < 8192 || st.st_size > (1LL << 30) ||
        read(fd, header, sizeof header) != sizeof header || memcmp(header, "regf", 4) ||
        memcmp(header + 4, header + 8, 4)) return 2;
    char file[64];
    snprintf(file, sizeof file, "/proc/self/fd/%d", fd);
    hive_h *h = hivex_open(file, 0);
    if (!h) return 2;
    int ok = ready(h);
    if (hivex_close(h) || close(fd)) return 2;
    return ok ? 0 : 1;
}
