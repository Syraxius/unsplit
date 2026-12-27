/* Read-only preflight for the disposable WinPE fixture. DiskPart may run
 * only after "blank" has matched this particular synthetic PhysicalDrive0. */
#include <windows.h>
#include <winioctl.h>
#include <stdio.h>
#include <string.h>
#include "window.h"

static int matches(const BYTE *buf, DWORD size, DWORD offset, const char *expected)
{
    if (!offset || offset >= size) return 0;
    const char *s = (const char *)buf + offset;
    const char *end = memchr(s, '\0', size - offset);
    if (!end) return 0;
    while (end > s && end[-1] == ' ') end--;
    printf("identity = %.*s\n", (int)(end - s), s);
    return (size_t)(end - s) == strlen(expected) && !memcmp(s, expected, end - s);
}

static int inspect(HANDLE h, const char *mode)
{
    STORAGE_PROPERTY_QUERY query = {StorageDeviceProperty, PropertyStandardQuery, {0}};
    static union {
        STORAGE_DEVICE_DESCRIPTOR desc;
        DRIVE_LAYOUT_INFORMATION_EX layout;
        BYTE bytes[65536];
    } buf;
    DWORD got;
    GET_LENGTH_INFORMATION length;
    int control = !strcmp(mode, "control");
    int blank = !strcmp(mode, "blank");
    if (!blank && !control && strcmp(mode, "readback")) return 2;

    if (!DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof query,
                         &buf, sizeof buf, &got, NULL) || got < sizeof buf.desc ||
        !matches(buf.bytes, got, buf.desc.ProductIdOffset, "UNSPLITLAB") ||
        !matches(buf.bytes, got, buf.desc.SerialNumberOffset, "UNSPLIT-TEST-0001"))
        return 3;
    if (!DeviceIoControl(h, IOCTL_DISK_GET_LENGTH_INFO, NULL, 0,
                         &length, sizeof length, &got, NULL)) return 4;
    printf("PhysicalDrive0 bytes = %llu\n", (unsigned long long)length.Length.QuadPart);
    if (length.Length.QuadPart != (LONGLONG)(control ? US_BACKING : US_COUNT) * US_SECTOR)
        return 5;
    if (!DeviceIoControl(h, IOCTL_DISK_GET_DRIVE_LAYOUT_EX, NULL, 0,
                         &buf, sizeof buf, &got, NULL)) return 6;
    printf("layout = %u, entries = %lu\n", (unsigned)buf.layout.PartitionStyle,
           buf.layout.PartitionCount);
    if (control) return 0;
    if (blank) {
        /* This WinPE build also reports a zero disk as empty MBR. */
        if (buf.layout.PartitionCount ||
            (buf.layout.PartitionStyle != PARTITION_STYLE_RAW &&
             buf.layout.PartitionStyle != PARTITION_STYLE_MBR)) return 7;
        for (int i = 0; i < 2; i++) {
            LARGE_INTEGER pos;
            pos.QuadPart = i ? length.Length.QuadPart - sizeof buf : 0;
            if (!SetFilePointerEx(h, pos, NULL, FILE_BEGIN) ||
                !ReadFile(h, buf.bytes, sizeof buf, &got, NULL) || got != sizeof buf)
                return 8;
            for (DWORD j = 0; j < got; j++) if (buf.bytes[j]) return 9;
        }
    } else if (buf.layout.PartitionStyle != PARTITION_STYLE_GPT ||
               buf.layout.PartitionCount != 3) return 10;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    HANDLE h = CreateFileA("\\\\.\\PhysicalDrive0", GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                           OPEN_EXISTING, 0, NULL);
    int status = h == INVALID_HANDLE_VALUE ? 1 : inspect(h, argv[1]);
    if (status) printf("FAIL %s check %d, last error %lu\n", argv[1], status, GetLastError());
    else printf("PASS %s\n", argv[1]);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    return status;
}
