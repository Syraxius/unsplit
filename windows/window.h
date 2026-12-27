#ifndef UNSPLIT_WINDOW_H
#define UNSPLIT_WINDOW_H

/* The entire translation function is shared by the kernel and the host tests.
 * Byte fields in SCSI commands and capacity replies are big-endian. */
#include <stdint.h>

#define US_SECTOR 512u
#define US_GUARD 32768u             /* 16 MiB at each end */
#define US_COUNT 167772160u         /* 80 GiB visible to the guest */
#define US_BACKING (US_COUNT + 2u * US_GUARD)

typedef enum {
    US_REJECT, US_PASSTHROUGH, US_IO, US_CAPACITY
} US_ACTION;

static inline uint64_t us_get(const uint8_t *p, unsigned bytes)
{
    uint64_t value = 0;
    while (bytes--) value = value * 256 + *p++;
    return value;
}

static inline void us_put(uint8_t *p, unsigned bytes, uint64_t value)
{
    while (bytes) {
        p[--bytes] = (uint8_t)value;
        value >>= 8;
    }
}

static inline int us_map(uint64_t lba, uint64_t count, uint64_t *physical)
{
    if (lba >= US_COUNT || count > US_COUNT - lba) return 0;
    *physical = lba + US_GUARD;
    return 1;
}

/* Use an allowlist. In particular, never send UNMAP, WRITE SAME or
 * vendor commands to an unshifted disk. Zero blocks on READ/WRITE(10/16)
 * denotes an empty transfer. READ/WRITE(6) has different semantics. */
static inline US_ACTION us_command(uint8_t *cdb, unsigned len, uint32_t bytes)
{
    unsigned width;
    uint64_t count, physical;
    if (!cdb || !len) return US_REJECT;
    switch (cdb[0]) {
    case 0x28: case 0x2a:  /* READ/WRITE(10) */
        if (len != 10) return US_REJECT;
        width = 4;
        count = us_get(cdb + 7, 2);
        break;
    case 0x88: case 0x8a:  /* READ/WRITE(16) */
        if (len != 16) return US_REJECT;
        width = 8;
        count = us_get(cdb + 10, 4);
        break;
    case 0x25:  /* READ CAPACITY(10) */
        return len == 10 && bytes >= 8 ? US_CAPACITY : US_REJECT;
    case 0x9e:  /* SERVICE ACTION IN(16), READ CAPACITY only */
        return len == 16 && cdb[1] == 0x10 && bytes >= 12 ?
            US_CAPACITY : US_REJECT;
    case 0x00: case 0x03: case 0x12: case 0x1a: case 0x1b: case 0x1e:
    case 0x35: case 0x5a: case 0x91: case 0xa0:
        /* Ready, sense, inquiry, start/stop, removal, flush, report LUNs. */
        return US_PASSTHROUGH;
    default:
        return US_REJECT;
    }
    if (count * US_SECTOR != bytes ||
        !us_map(us_get(cdb + 2, width), count, &physical)) return US_REJECT;
    us_put(cdb + 2, width, physical);
    return US_IO;
}

static inline void us_restore(uint8_t *cdb)
{
    unsigned width = cdb[0] == 0x28 || cdb[0] == 0x2a ? 4 : 8;
    us_put(cdb + 2, width, us_get(cdb + 2, width) - US_GUARD);
}

/* Fail closed for unexpected device geometry. Never advertise more capacity
 * than this particular disposable fixture has. */
static inline int us_capacity(uint8_t opcode, uint8_t *data, unsigned bytes)
{
    unsigned width = opcode == 0x25 ? 4 : 8;
    if (!data || (opcode != 0x25 && opcode != 0x9e) ||
        bytes < width + 4 || us_get(data + width, 4) != US_SECTOR ||
        us_get(data, width) != US_BACKING - 1) return 0;
    us_put(data, width, US_COUNT - 1);
    return 1;
}
#endif
