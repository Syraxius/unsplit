/* Unsplit GRUB EFI GOP display observer. Included after efi_gop.c's headers.
   Keep measurements local to this boot. Never draw or save the logo. */
#ifndef UNSPLIT_OBSERVER_TEST
#include <grub/acpi.h>
#include <grub/env.h>
#include <grub/time.h>
#endif

#define US_SAMPLE_MS 33
#define US_QUIET_MS 300
#define US_LIMIT_MS 2500
#define US_MAX_PIXELS (1024U * 1024U)

struct us_region
{
  grub_uint32_t x, y, w, h;
};

typedef struct grub_efi_gop_blt_pixel us_pixel;

/* Only read the BMP dimensions, and only within a firmware-owned RAM
   descriptor. A missing, rotated or invalid table uses a central sample. */
static int
us_bmp_size (grub_uint64_t addr, struct us_region *r)
{
  grub_efi_uintn_t bytes = 0, stride = 0, pos;
  grub_uint8_t *map;
  int ok = 0;

  if (addr < 4096 || addr > ~(grub_addr_t) 0 - 26
      || grub_efi_get_memory_map (&bytes, 0, 0, &stride, 0) < 0
      || !bytes || bytes > 256 * 1024)
    return 0;
  bytes += 4096;
  map = grub_malloc (bytes);
  if (!map)
    return 0;
  if (grub_efi_get_memory_map (&bytes, (grub_efi_memory_descriptor_t *) map,
                               0, &stride, 0) == 1
      && stride >= sizeof (grub_efi_memory_descriptor_t) && bytes >= stride)
    for (pos = 0; pos <= bytes - stride; pos += stride)
      {
        const grub_efi_memory_descriptor_t *d = (const void *) (map + pos);
        const grub_uint8_t *bmp;
        if (d->type != GRUB_EFI_BOOT_SERVICES_DATA
            || (d->attribute & GRUB_EFI_MEMORY_RP)
            || addr < d->physical_start
            || ((addr - d->physical_start + 25) >> 12) >= d->num_pages)
          continue;
        bmp = (const grub_uint8_t *) (grub_addr_t) addr;
        if (bmp[0] == 'B' && bmp[1] == 'M'
            && grub_get_unaligned32 (bmp + 14) >= 40)
          {
            r->w = grub_get_unaligned32 (bmp + 18);
            r->h = grub_get_unaligned32 (bmp + 22);
            ok = 1;
          }
        break;
      }
  grub_free (map);
  return ok;
}

static int
us_logo_region (struct us_region *r, grub_uint32_t w, grub_uint32_t h)
{
  const grub_uint8_t *t = grub_acpi_find_table ("BGRT");
  grub_uint8_t sum = 0;
  unsigned i;
  if (!t || grub_get_unaligned32 (t + 4) != 56)
    return 0;
  for (i = 0; i < 56; i++)
    sum += t[i];
  if (sum || grub_get_unaligned16 (t + 36) != 1 || t[38] != 1 || t[39])
    return 0;
  r->x = grub_get_unaligned32 (t + 48);
  r->y = grub_get_unaligned32 (t + 52);
  return r->x < w && r->y < h && us_bmp_size (grub_get_unaligned64 (t + 40), r)
         && r->w && r->h && r->w <= w - r->x && r->h <= h - r->y
         && r->w <= US_MAX_PIXELS / r->h;
}

static int
us_same (us_pixel a, us_pixel b)
{
  return a.red == b.red && a.green == b.green && a.blue == b.blue;
}

/* Retain the theme's default if the border is patterned or too bright
   for its light text. The fourth byte of a GOP pixel is unspecified. */
static void
us_background (const us_pixel *p, const struct us_region *r)
{
  char rgb[8];
  unsigned x, y;
  if (p->red > 48 || p->green > 48 || p->blue > 48)
    return;
  for (x = 0; x < r->w; x++)
    if (!us_same (*p, p[x]) || !us_same (*p, p[(r->h - 1) * r->w + x]))
      return;
  for (y = 0; y < r->h; y++)
    if (!us_same (*p, p[y * r->w]) || !us_same (*p, p[(y + 1) * r->w - 1]))
      return;
  grub_snprintf (rgb, sizeof rgb, "#%02x%02x%02x", (unsigned) p->red,
                 (unsigned) p->green, (unsigned) p->blue);
  grub_env_set ("us_splash_bg", rgb);
}

static const char *
us_watch (struct grub_efi_gop *output, struct us_region *r, us_pixel *frames,
          grub_uint64_t start)
{
  grub_efi_boot_services_t *bs = grub_efi_system_table->boot_services;
  grub_efi_simple_input_interface_t *input = grub_efi_system_table->con_in;
  unsigned n = r->w * r->h, i, polls;
  us_pixel *prev = 0, *cur = frames;
  grub_uint64_t changed = 0, due = 0;

  /* CheckEvent leaves the keystroke for GRUB. Also cap the number of
     polls in case the platform clock makes no progress. */
  if (!bs || !input || !input->wait_for_key || !bs->check_event || !bs->stall)
    return "unsupported";
  for (polls = 0; polls < US_LIMIT_MS; polls++)
    {
      grub_uint64_t elapsed = grub_get_time_ms () - start;
      grub_efi_status_t key;
      if (elapsed >= US_LIMIT_MS)
        break;
      key = bs->check_event (input->wait_for_key);
      if (key == GRUB_EFI_SUCCESS)
        return "key";
      if (key != GRUB_EFI_NOT_READY)
        return "unsupported";
      if (elapsed < due)
        {
          if (bs->stall (1000) != GRUB_EFI_SUCCESS)
            return "unsupported";
          continue;
        }
      due = elapsed + US_SAMPLE_MS;
      if (output->blt (output, cur, GRUB_EFI_BLT_VIDEO_TO_BLT_BUFFER,
                       r->x, r->y, 0, 0, r->w, r->h, 0) != GRUB_EFI_SUCCESS)
        return "unsupported";
      elapsed = grub_get_time_ms () - start;
      if (elapsed >= US_LIMIT_MS)
        break;
      if (!prev)
        changed = elapsed;
      else
        {
          for (i = 0; i < n; i++)
            if (!us_same (cur[i], prev[i]))
              {
                changed = elapsed;
                break;
              }
          if (elapsed - changed >= US_QUIET_MS)
            {
              us_background (cur, r);
              return "stable";
            }
        }
      prev = cur;
      cur = cur == frames ? frames + n : frames;
    }
  return "timeout";
}

static void
us_observe (struct grub_efi_gop *output)
{
  struct us_region r;
  us_pixel *frames;
  grub_uint32_t w = output->mode->info->width, h = output->mode->info->height;
  grub_uint64_t start = grub_get_time_ms ();
  grub_err_t saved = grub_errno;
  const char *result = "unsupported";
  char elapsed[24];
  int bgrt;

  if (!grub_env_get ("us_settle"))
    return;
  grub_env_unset ("us_settle");
  grub_env_unset ("us_splash_bg");
  bgrt = us_logo_region (&r, w, h);
  if (!bgrt)
    {
      r.w = w / 2;
      r.h = h / 2;
      while (r.h && r.w > US_MAX_PIXELS / r.h)
        {
          r.w /= 2;
          r.h /= 2;
        }
      r.x = (w - r.w) / 2;
      r.y = (h - r.h) / 2;
    }
  if (output->blt && r.w && r.h)
    {
      frames = grub_malloc (2 * r.w * r.h * sizeof (*frames));
      if (frames)
        {
          result = us_watch (output, &r, frames, start);
          grub_free (frames);
        }
    }
  grub_snprintf (elapsed, sizeof elapsed, "%llu",
                 (unsigned long long) (grub_get_time_ms () - start));
  grub_env_set ("us_splash_ms", elapsed);
  grub_env_set ("us_splash_region", bgrt ? "bgrt" : "center");
  grub_env_set ("us_splash_result", result);
  grub_errno = saved;
}
