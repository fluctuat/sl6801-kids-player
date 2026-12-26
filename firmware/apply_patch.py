#!/usr/bin/env python3
"""Apply the prebuilt patch to YOUR OWN stock dump, without a compiler.

usage: python3 apply_patch.py <stock-2M.bin> [-p prebuilt/sl6801-kids-player.patch.json] [-o patched-2M.bin]

The patch file holds only this project's bytes (new code + hook instructions + the new CRC) and,
for each change, the few stock bytes it expects to replace, so it refuses any other firmware.
The prebuilt patch has the default categories from categories.json baked in; for your own
categories run build.py instead.

make mode (maintainers): python3 apply_patch.py --make <stock-2M.bin> <patched-2M.bin> -p <out.json>
"""
import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = os.path.join(HERE, 'prebuilt', 'sl6801-kids-player.patch.json')
SIZE = 2 * 1024 * 1024
FIRM_START, FIRM_LEN, FIRM_CRC_OFF = 0xe000, 0x192b18, 0xd01c


def crc16_ccitt(data, crc=0xffff):
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc


def firm_crc(img):
    return crc16_ccitt(img[FIRM_START:FIRM_START + FIRM_LEN])


def ranges(a, b):
    out, i = [], 0
    while i < SIZE:
        if a[i] != b[i]:
            j = i
            while j < SIZE and (a[j] != b[j] or (j + 1 < SIZE and a[j + 1] != b[j + 1])):
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stock')
    ap.add_argument('patched', nargs='?')
    ap.add_argument('--make', action='store_true')
    ap.add_argument('-p', '--patch', default=DEFAULT)
    ap.add_argument('-o', '--out', default='patched-2M.bin')
    a = ap.parse_args()
    with open(a.stock, 'rb') as fp:
        stock = fp.read()[:SIZE]
    if len(stock) != SIZE:
        sys.exit('dump must be the full 2 MiB flash')

    if a.make:
        if not a.patched:
            ap.error('--make requires a <patched-2M.bin> image argument')
        with open(a.patched, 'rb') as fp:
            new = fp.read()
        if len(new) != SIZE:
            sys.exit('patched image must be the full 2 MiB flash (got %d bytes)' % len(new))
        computed_crc = firm_crc(new)
        header_crc = struct.unpack_from('<H', new, FIRM_CRC_OFF)[0]
        if computed_crc != header_crc:
            sys.exit('patched image FIRM CRC mismatch: computed %#06x, header has %#06x' % (computed_crc, header_crc))
        changes = [{'offset': '%#08x' % s, 'old': stock[s:e].hex(), 'new': new[s:e].hex()} for s, e in ranges(stock, new)]
        for c in changes:                     # erased flash: no vendor bytes needed, just its length
            if set(bytes.fromhex(c['old'])) == {0xff}:
                c['old'] = 'ff*%d' % (len(c['old']) // 2)
        os.makedirs(os.path.dirname(os.path.abspath(a.patch)), exist_ok=True)
        with open(a.patch, 'w') as fp:
            json.dump({'firmware': 'yp3_2.0.43', 'stock_firm_crc16': '0xdd05', 'changes': changes},
                      fp, indent=1)
        print('%d changes, %d bytes -> %s' % (len(changes), sum(len(c['new']) // 2 for c in changes), a.patch))
        return

    with open(a.patch) as fp:
        p = json.load(fp)
    img = bytearray(stock)
    for c in p['changes']:
        off = int(c['offset'], 16)
        new = bytes.fromhex(c['new'])
        if c['old'].startswith('ff*'):
            old = b'\xff' * int(c['old'][3:])
        else:
            old = bytes.fromhex(c['old'])
        if stock[off:off + len(old)] != old:
            sys.exit('not the expected stock firmware at flash offset %#x (is this yp3_2.0.43?)' % off)
        img[off:off + len(new)] = new
    with open(a.out, 'wb') as fp:
        fp.write(img)
    print('applied %d changes -> %s' % (len(p['changes']), a.out))


if __name__ == '__main__':
    main()
