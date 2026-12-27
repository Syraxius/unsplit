/* Disposable lab only. Run after check.exe has validated PhysicalDrive0. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

#define MIB (1024ULL * 1024)
#define REQUIRE(x) do { if (!(x)) { \
    printf("FAIL line %d error %lu\n", __LINE__, GetLastError()); return 1; \
} } while (0)

/* DISK_SPACE_INFORMATION from fileapi.h, absent from Ubuntu 24.04 MinGW. */
struct space_info {
    ULONGLONG total, available, unavailable, caller_total, caller_available;
    ULONGLONG caller_unavailable, used, reserved, storage, committed, pool;
    DWORD sectors_per_unit, bytes_per_sector;
};
typedef HRESULT (WINAPI *space_fn)(LPCSTR, struct space_info *);

static int handoff(void)
{
    struct space_info info;
    space_fn query = (space_fn)GetProcAddress(GetModuleHandleA("kernel32.dll"),
                                              "GetDiskSpaceInformationA");
    REQUIRE(query && SUCCEEDED(query(NULL, &info)));
    ULONGLONG unit = (ULONGLONG)info.sectors_per_unit * info.bytes_per_sector;
    REQUIRE(unit == 4096 && info.reserved <= 65536);
    ULONGLONG kib = info.reserved * unit / 1024;
    printf("reserved_KiB=%llu available_KiB=%llu\n", kib, info.available * unit / 1024);
    FILE *f = fopen("GAP.KIB", "wb");
    REQUIRE(f && fprintf(f, "%llu\n", kib) > 0 && fclose(f) == 0);
    return 0;
}

static ULONGLONG sample(const char *label)
{
    ULARGE_INTEGER available, total, allocated;
    if (!GetDiskFreeSpaceExA(".", &available, &total, NULL) ||
        total.QuadPart != 85746249728ULL) return 0;
    allocated.QuadPart = 0;
    DWORD attrs = GetFileAttributesA("linux.img");
    if (attrs != INVALID_FILE_ATTRIBUTES) {
        if (!(attrs & FILE_ATTRIBUTE_SPARSE_FILE)) return 0;
        allocated.LowPart = GetCompressedFileSizeA("linux.img", &allocated.HighPart);
        if (allocated.LowPart == INVALID_FILE_SIZE) return 0;
    }
    printf("%s ntfs_bytes=%llu image_bytes=%llu\n", label,
           available.QuadPart, allocated.QuadPart);
    return available.QuadPart;
}

/* Set EOF on a new ordinary NTFS file. The clusters are allocated even
 * though valid data length is zero. Check the actual space before continuing. */
static DWORD reserve(const char *file, ULONGLONG bytes)
{
    LARGE_INTEGER size;
    size.QuadPart = bytes;
    HANDLE h = CreateFileA(file, GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return GetLastError();
    DWORD status = ERROR_SUCCESS;
    if (!SetFilePointerEx(h, size, NULL, FILE_BEGIN) || !SetEndOfFile(h))
        status = GetLastError();
    CloseHandle(h);
    return status;
}

int main(int argc, char **argv)
{
    REQUIRE(argc == 2);
    REQUIRE(GetFileAttributesA("..\\UNSPLIT.TXT") != INVALID_FILE_ATTRIBUTES);
    ULONGLONG before = sample("before");
    REQUIRE(before > 0);
    if (!strcmp(argv[1], "report")) return handoff();
    REQUIRE(GetFileAttributesA("W3.OK") != INVALID_FILE_ATTRIBUTES);
    if (!strcmp(argv[1], "pressure")) {
        REQUIRE(before > 4096 * MIB);
        REQUIRE(reserve("Pressure.bin", before - 160 * MIB) == ERROR_SUCCESS);
        ULONGLONG left = sample("limited");
        REQUIRE(left > 152 * MIB && left < 168 * MIB);
        DWORD status = reserve("Oversize.bin", left + 64 * MIB);
        printf("oversize error=%lu\n", status);
        REQUIRE(status == ERROR_DISK_FULL);
        REQUIRE(DeleteFileA("Oversize.bin"));
        REQUIRE(sample("after_failure") > 152 * MIB);
        return handoff();
    } else if (!strcmp(argv[1], "release")) {
        REQUIRE(GetFileAttributesA("L4.TXT") != INVALID_FILE_ATTRIBUTES);
        REQUIRE(before < 176 * MIB);
        REQUIRE(DeleteFileA("Pressure.bin"));
        REQUIRE(sample("released") > 4096 * MIB);
    } else return 2;
    return 0;
}
