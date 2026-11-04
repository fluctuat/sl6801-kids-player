#!/usr/bin/env python3
"""Build the patched firmware image from YOUR OWN stock flash dump.

usage: python3 build.py <stock-2M.bin> [-o patched-2M.bin]

Refuses to run unless the dump is the exact firmware this patch was made for (yp3_2.0.43,
FIRM CRC16 0xdd05, every patched site holding the expected stock bytes). Writes:
  build/page.o, build/page.bin, build/page.map, build/categories.h, build/category_names.h
  patched-2M.bin (or -o)
and prints the changed 4 KB sectors and the new FIRM CRC.

Addresses are XIP addresses (flash offset + 0xc00000). See ../docs/REVERSING.md.
"""
import argparse
import json
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, 'build')
XIP = 0xc00000
CODE_ADDR = 0xda4000           # erased area after the TONE partition, outside every partition
CODE_LIMIT = 0xdfc000          # PSMP (settings) starts here
SECTOR = 0x1000
FIRM_START, FIRM_LEN, FIRM_CRC_OFF = 0xe000, 0x192b18, 0xd01c
STOCK_CRC = 0xdd05

CFLAGS = ['-target', 'thumbv7m-none-eabi', '-c', '-Os', '-ffreestanding', '-fno-builtin',
          '-fno-stack-protector', '-fshort-enums', '-fno-pic', '-mthumb', '-mno-unaligned-access',
          '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', '-fno-jump-tables',
          '-Wall', '-Wextra', '-Werror']

ENTRY_POINTS = ('page_create', 'page_reply', 'app_ctrl_hook', 'app_play_index', 'welcome_create',
                'welcome_reply', 'app_send_names', 'app_send_artist', 'cb3_play', 'volbar_style',
                'volbar_icon')


def crc16_ccitt(data, crc=0xffff):
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc


def firm_crc(img):
    return crc16_ccitt(img[FIRM_START:FIRM_START + FIRM_LEN])


def bl_bytes(src, dst, link=True):
    """Thumb-2 BL (T1) or B.W (T4) from src to dst."""
    off = (dst & ~1) - (src + 4)
    assert -(1 << 24) <= off < (1 << 24)
    S = (off >> 24) & 1
    J1 = ((~(off >> 23)) & 1) ^ S
    J2 = ((~(off >> 22)) & 1) ^ S
    hw1 = 0xf000 | (S << 10) | ((off >> 12) & 0x3ff)
    hw2 = (0xd000 if link else 0x9000) | (J1 << 13) | (J2 << 11) | ((off >> 1) & 0x7ff)
    return struct.pack('<HH', hw1, hw2)


def bcond_bytes(src, dst, cond):
    """Thumb-2 conditional B<c>.W (T3), +-1 MB."""
    off = (dst & ~1) - (src + 4)
    assert -(1 << 20) <= off < (1 << 20)
    hw1 = 0xf000 | (((off >> 20) & 1) << 10) | (cond << 6) | ((off >> 12) & 0x3f)
    hw2 = 0x8000 | (((off >> 18) & 1) << 13) | (((off >> 19) & 1) << 11) | ((off >> 1) & 0x7ff)
    return struct.pack('<HH', hw1, hw2)


def expect(img, addr, old, what):
    off = addr - XIP
    got = bytes(img[off:off + len(old)])
    if got != old:
        sys.exit('not the expected firmware: %s: expected %s at %#x, found %s' % (what, old.hex(), addr, got.hex()))
    return off


def write_category_headers(cfg_path):
    cats = json.load(open(cfg_path))['categories']
    assert 1 <= len(cats) <= 5, 'the chooser page fits 1..5 categories'
    bounds, n = [0], 0
    for c in cats:
        assert c['count'] > 0 and all(32 <= ord(ch) < 127 for ch in c['name']), c
        n += c['count']
        bounds.append(n)
    with open(os.path.join(BUILD, 'categories.h'), 'w') as f:
        f.write('#define CATS %d\n' % len(cats))
        f.write('static const uint16_t CAT_BOUNDS[CATS + 1] = { %s };\n' % ', '.join(map(str, bounds)))
    with open(os.path.join(BUILD, 'category_names.h'), 'w') as f:
        f.write('static const char *const CAT_NAME[CATS] = { %s };\n'
                % ', '.join(json.dumps(c['name']) for c in cats))
    return cats, bounds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stock')
    ap.add_argument('-o', '--out', default=os.path.join(HERE, 'patched-2M.bin'))
    ap.add_argument('-c', '--categories', default=os.path.join(HERE, 'categories.json'))
    a = ap.parse_args()

    os.makedirs(BUILD, exist_ok=True)
    sys.path.insert(0, HERE)
    import link as linker

    stock = bytearray(open(a.stock, 'rb').read())
    if len(stock) < 2 * 1024 * 1024:
        sys.exit('dump must be the full 2 MiB flash')
    stock = stock[:2 * 1024 * 1024]
    if firm_crc(stock) != STOCK_CRC or struct.unpack_from('<H', stock, FIRM_CRC_OFF)[0] != STOCK_CRC:
        sys.exit('FIRM CRC is not 0xdd05: this is not stock yp3_2.0.43 (or the dump is bad)')

    cats, bounds = write_category_headers(a.categories)

    # 1. compile + link
    obj = os.path.join(BUILD, 'page.o')
    subprocess.check_call(['clang'] + CFLAGS + ['-I', BUILD, os.path.join(HERE, 'page.c'), '-o', obj])
    code, syms, nrel = linker.link(obj, CODE_ADDR, os.path.join(BUILD, 'page.bin'), os.path.join(BUILD, 'page.map'))
    for s in ENTRY_POINTS:
        assert s in syms and syms[s] & 1, 'missing Thumb symbol %s' % s
    assert CODE_ADDR + len(code) <= CODE_LIMIT
    co = CODE_ADDR - XIP
    assert all(b == 0xff for b in stock[co:co + len(code)]), 'code area is not erased in this dump'

    img = bytearray(stock)

    # 2. page 4 (now playing) and page 1 (home) replaced; app-side play/names/artist requests
    o = expect(img, 0xd2414a, bytes.fromhex('0ef065f9'), 'page 4 create (bl FUN_d32418)')
    img[o:o + 4] = bl_bytes(0xd2414a, syms['page_create'])
    o = expect(img, 0xd2463c, bytes.fromhex('0ef00eb9'), 'page 4 reply thunk (b.w FUN_d3285c)')
    img[o:o + 4] = bl_bytes(0xd2463c, syms['page_reply'], link=False)
    o = expect(img, 0xd0915e, bytes.fromhex('00f20d82'), 'page 4 app ctrl switch (bhi.w 0xd0957c)')
    img[o:o + 4] = bcond_bytes(0xd0915e, syms['app_ctrl_hook'], cond=0x8)          # HI
    o = expect(img, 0xd24128, bytes.fromhex('0bf014f8'), 'page 1 create (bl FUN_d2f154)')
    img[o:o + 4] = bl_bytes(0xd24128, syms['welcome_create'])
    o = expect(img, 0xd24624, bytes.fromhex('0af046bf'), 'page 1 reply thunk (b.w FUN_d2f4b4)')
    img[o:o + 4] = bl_bytes(0xd24624, syms['welcome_reply'], link=False)
    # DBS callback 3 ("folder scanned") -> cb3_play: builds db_fpl.db for 0:\MUSIC and plays the category
    o = expect(img, 0xd0dc6c, struct.pack('<I', 0xd00fd9), 'DBS callback 3 literal')
    struct.pack_into('<I', img, o, syms['cb3_play'] | 1)

    # 3. no clock screensaver: idle trigger returns early, and the page-0x48 open message is never built
    o = expect(img, 0xd0ec3c, bytes.fromhex('637a'), 'screen-clock idle trigger (ldrb r3,[r4,9])')
    img[o:o + 2] = bytes.fromhex('0123')                                         # movs r3,#1
    o = expect(img, 0xd0eb10, bytes.fromhex('10b5'), 'FUN_d0eb10 (open screen clock)')
    img[o:o + 2] = bytes.fromhex('7047')                                         # bx lr

    # 4. stock long-press-VOL volume mode: horizontal boxed bar, page blue, no icon, prev = down
    for addr, old_b, new_b, what in (
            (0xd21dfc, '5e22', '1422', 'volume bar height 94 -> 20'),
            (0xd21dfe, '0c21', '6821', 'volume bar width 12 -> 104'),
            (0xd21e06, '0a23', '0023', 'volume bar align y 10 -> 0'),
            (0xd21e0a, '0821', '0921', 'volume bar align RIGHT_MID -> CENTER'),
            (0xd21e60, '0521', '0721', 'volume icon align (icon is hidden anyway)')):
        o = expect(img, addr, bytes.fromhex(old_b), what)
        img[o:o + 2] = bytes.fromhex(new_b)
    o = expect(img, 0xd21dd0, bytes.fromhex('4ff4f851'), 'volume bar colour (mov.w r1,#0x1f00)')
    img[o:o + 4] = bytes.fromhex('47f61a31')                                     # movw r1,#0x7b1a
    o = expect(img, 0xd21e18, bl_bytes(0xd21e18, 0xd5bd96), 'volume bar lv_bar_set_range call')
    img[o:o + 4] = bl_bytes(0xd21e18, syms['volbar_style'])
    o = expect(img, 0xd21e62, bl_bytes(0xd21e62, 0xd4a94a), 'volume icon lv_obj_align call')
    img[o:o + 4] = bl_bytes(0xd21e62, syms['volbar_icon'])
    for addr in (0xcfd2d8, 0xcfd340, 0xcfd38e, 0xcfd44c, 0xcfd880, 0xcfd8d4, 0xcfd956,
                 0xcfdd68, 0xcfddbc, 0xcfde3e, 0xcfe816, 0xcfe9c8):              # FUN_cfc7dc(0x23/0x24)
        o = addr - XIP
        if not (img[o + 1] == 0x20 and img[o] in (0x23, 0x24)):
            sys.exit('not the expected firmware: volume step at %#x' % addr)
        img[o] = 0x47 - img[o]                                                   # 0x23 <-> 0x24

    # 5. code + CRC
    img[co:co + len(code)] = code
    crc = firm_crc(img)
    struct.pack_into('<H', img, FIRM_CRC_OFF, crc)
    assert img[0x1fc000:] == stock[0x1fc000:], 'settings (PSMP) must not change'
    open(a.out, 'wb').write(img)

    changed = sorted({i // SECTOR for i in range(len(img)) if img[i] != stock[i]})
    print('code: %d bytes at %#x, %d relocations' % (len(code), CODE_ADDR, nrel))
    print('categories: ' + ', '.join('%s %d-%d' % (c['name'], b0 + 1, b1) for c, b0, b1 in zip(cats, bounds, bounds[1:])))
    print('FIRM CRC16: %#06x (stock %#06x)' % (crc, STOCK_CRC))
    print('changed sectors: ' + ' '.join('%#08x' % (s * SECTOR) for s in changed))
    print('wrote %s' % a.out)


if __name__ == '__main__':
    main()
