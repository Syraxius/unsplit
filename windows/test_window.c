#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "window.h"

#ifdef NDEBUG
#error Build these tests with assertions enabled
#endif

static void test_io(unsigned op, unsigned len)
{
    const uint64_t starts[] = {0, 1, US_COUNT - 65535, US_COUNT - 1,
                               US_COUNT, UINT32_MAX, UINT64_MAX};
    const uint32_t sizes[] = {0, 1, 2, 255, 65535, 65536, UINT32_MAX};
    unsigned width = len == 10 ? 4 : 8;
    for (unsigned i = 0; i < sizeof starts / sizeof *starts; i++) {
        for (unsigned j = 0; j < sizeof sizes / sizeof *sizes; j++) {
            uint64_t lba = starts[i], end;
            uint32_t count = sizes[j], bytes = count * US_SECTOR;
            if (len == 10 && (count > UINT16_MAX || lba > UINT32_MAX)) continue;
            uint8_t cdb[16] = {op, 8}, copy[16]; /* FUA */
            us_put(cdb + 2, width, lba);
            us_put(cdb + (width == 4 ? 7 : 10), width / 2, count);
            memcpy(copy, cdb, sizeof cdb);
            assert(us_command(cdb, len - 1, bytes) == US_REJECT);
            assert(us_command(cdb, len, bytes ^ 1) == US_REJECT);
            US_ACTION action = us_command(cdb, len, bytes);
            if (lba < US_COUNT && (end = lba + count) <= US_COUNT) {
                assert(action == US_IO);
                assert(us_get(cdb + 2, width) == US_GUARD + lba);
                assert(end + US_GUARD <= US_BACKING - US_GUARD);
                assert(cdb[1] == 8);
                us_restore(cdb);
            } else assert(action == US_REJECT);
            assert(!memcmp(copy, cdb, sizeof cdb));
        }
    }
}

static void test_capacity(unsigned op, unsigned width, unsigned len)
{
    uint8_t cdb[16] = {op, op == 0x9e ? 0x10 : 0};
    uint8_t reply[32] = {0};
    unsigned n = width + 4;
    assert(us_command(cdb, len, n - 1) == US_REJECT);
    assert(us_command(cdb, len, n) == US_CAPACITY);
    if (op == 0x9e) {
        cdb[1]++;
        assert(us_command(cdb, len, n) == US_REJECT);
    }
    us_put(reply, width, US_BACKING - 1);
    us_put(reply + width, 4, 4096);
    assert(!us_capacity(op, reply, n));
    us_put(reply + width, 4, US_SECTOR);
    assert(!us_capacity(op, reply, n - 1));
    assert(!us_capacity(op, NULL, n));
    assert(us_capacity(op, reply, n));
    assert(us_get(reply, width) == US_COUNT - 1);
    assert(us_get(reply + width, 4) == US_SECTOR);
    assert(!us_capacity(op, reply, n));
}

int main(void)
{
    uint64_t target = 0;
    assert(us_map(0, US_COUNT, &target) && target == US_GUARD);
    assert(!us_map(1, UINT64_MAX, &target));
    assert(!us_map(UINT64_MAX, 2, &target));
    test_io(0x28, 10);
    test_io(0x2a, 10);
    test_io(0x88, 16);
    test_io(0x8a, 16);
    test_capacity(0x25, 4, 10);
    test_capacity(0x9e, 8, 16);
    assert(us_command(NULL, 0, 0) == US_REJECT);
    uint8_t reject[] = {0x08, 0x0a, 0x41, 0x42, 0x93, 0xff};
    for (unsigned i = 0; i < sizeof reject; i++) {
        uint8_t cdb[16] = {reject[i]};
        assert(us_command(cdb, 16, 0) == US_REJECT);
    }
    uint8_t flush[10] = {0x35};
    assert(us_command(flush, 10, 0) == US_PASSTHROUGH);
    puts("PASS Unsplit mapping, CDB bounds, retry restoration and capacity");
}
