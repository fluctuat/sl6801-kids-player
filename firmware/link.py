#!/usr/bin/env python3
"""Minimal ARM Thumb-2 ELF relocatable -> flat binary layout tool for page.o.

usage: link.py <in.o> <base_addr_hex> <out.bin> [<out.map>]

Lays out .text then .rodata* sections at base_addr (4-byte aligned), asserts that there is no
.data/.bss, resolves every relocation clang emits for our own symbols and writes the flat
image plus a map (symbol -> address, Thumb bit set for functions). Relocation types handled:
R_ARM_ABS32, R_ARM_REL32, R_ARM_THM_CALL, R_ARM_THM_JUMP24, R_ARM_THM_MOVW_ABS_NC,
R_ARM_THM_MOVT_ABS, R_ARM_THM_JUMP19 (+ R_ARM_PREL31 only inside .ARM.exidx, which is
not emitted). Anything else aborts.
"""
import struct
import sys

R_ARM_ABS32 = 2
R_ARM_REL32 = 3
R_ARM_THM_CALL = 10
R_ARM_THM_JUMP24 = 30
R_ARM_THM_MOVW_ABS_NC = 47
R_ARM_THM_MOVT_ABS = 48
R_ARM_THM_JUMP19 = 51
R_ARM_PREL31 = 42

STT_FUNC = 2
STT_SECTION = 3


class Elf:
    def __init__(self, data):
        self.d = data
        assert data[:4] == b'\x7fELF' and data[4] == 1 and data[5] == 1, 'not ELF32 LE'
        e_machine = struct.unpack_from('<H', data, 0x12)[0]
        assert e_machine == 40, 'not ARM'
        shoff = struct.unpack_from('<I', data, 0x20)[0]
        shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 0x2e)
        self.secs = []
        for i in range(shnum):
            f = struct.unpack_from('<IIIIIIIIII', data, shoff + i * shentsize)
            self.secs.append(dict(nameoff=f[0], type=f[1], flags=f[2], addr=f[3], off=f[4],
                                  size=f[5], link=f[6], info=f[7], align=f[8], entsize=f[9]))
        strtab = self.secs[shstrndx]
        for s in self.secs:
            s['name'] = self.cstr(strtab['off'] + s['nameoff'])
        self.symtab = [s for s in self.secs if s['type'] == 2][0]
        self.symstr = self.secs[self.symtab['link']]
        self.syms = []
        for j in range(self.symtab['size'] // 16):
            n, v, sz, info, other, shndx = struct.unpack_from('<IIIBBH', data, self.symtab['off'] + j * 16)
            self.syms.append(dict(name=self.cstr(self.symstr['off'] + n), value=v, size=sz,
                                  type=info & 0xf, bind=info >> 4, shndx=shndx))

    def cstr(self, off):
        e = self.d.index(b'\0', off)
        return self.d[off:e].decode()

    def rels(self, target_index):
        for s in self.secs:
            if s['type'] == 9 and s['info'] == target_index:
                for j in range(s['size'] // 8):
                    r_off, r_info = struct.unpack_from('<II', self.d, s['off'] + j * 8)
                    yield r_off, r_info & 0xff, r_info >> 8
            assert s['type'] != 4, 'RELA sections not expected from clang ARM'


def sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def dec_bl_imm(hw1, hw2):
    S = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3ff
    J1 = (hw2 >> 13) & 1
    J2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7ff
    I1 = (~(J1 ^ S)) & 1
    I2 = (~(J2 ^ S)) & 1
    return sext((S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1), 25)


def enc_bl(hw1, hw2, off):
    assert -(1 << 24) <= off < (1 << 24) and (off & 1) == 0, 'BL/B.W out of range'
    S = (off >> 24) & 1
    I1 = (off >> 23) & 1
    I2 = (off >> 22) & 1
    J1 = ((~I1) & 1) ^ S
    J2 = ((~I2) & 1) ^ S
    hw1 = (hw1 & 0xf800) | (S << 10) | ((off >> 12) & 0x3ff)
    hw2 = (hw2 & 0xd000) | (J1 << 13) | (J2 << 11) | ((off >> 1) & 0x7ff)
    return hw1, hw2


def dec_bcond_imm(hw1, hw2):
    S = (hw1 >> 10) & 1
    imm6 = hw1 & 0x3f
    J1 = (hw2 >> 13) & 1
    J2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7ff
    return sext((S << 20) | (J2 << 19) | (J1 << 18) | (imm6 << 12) | (imm11 << 1), 21)


def enc_bcond(hw1, hw2, off):
    assert -(1 << 20) <= off < (1 << 20) and (off & 1) == 0, 'B<c>.W out of range'
    S = (off >> 20) & 1
    J2 = (off >> 19) & 1
    J1 = (off >> 18) & 1
    hw1 = (hw1 & 0xfbc0) | (S << 10) | ((off >> 12) & 0x3f)
    hw2 = (hw2 & 0xd000) | (J1 << 13) | (J2 << 11) | ((off >> 1) & 0x7ff)
    return hw1, hw2


def dec_movw_imm(hw1, hw2):
    imm4 = hw1 & 0xf
    i = (hw1 >> 10) & 1
    imm3 = (hw2 >> 12) & 7
    imm8 = hw2 & 0xff
    return (imm4 << 12) | (i << 11) | (imm3 << 8) | imm8


def enc_movw_imm(hw1, hw2, v):
    v &= 0xffff
    hw1 = (hw1 & 0xfbf0) | (((v >> 11) & 1) << 10) | ((v >> 12) & 0xf)
    hw2 = (hw2 & 0x8f00) | (((v >> 8) & 7) << 12) | (v & 0xff)
    return hw1, hw2


def link(obj_path, base, out_path, map_path=None):
    elf = Elf(open(obj_path, 'rb').read())
    d = elf.d

    # ---- layout --------------------------------------------------------------------
    order = []
    for i, s in enumerate(elf.secs):
        n = s['name']
        if n == '.text' or n.startswith('.text.'):
            order.append(i)
    for i, s in enumerate(elf.secs):
        n = s['name']
        if n == '.rodata' or n.startswith('.rodata.'):
            order.append(i)
    for s in elf.secs:
        n = s['name']
        if n == '.data' or n.startswith('.data.') or n == '.bss' or n.startswith('.bss.'):
            assert s['size'] == 0, 'page.c must not have .data/.bss (%s has %d bytes)' % (n, s['size'])
        if n.startswith('.init') or n.startswith('.fini'):
            assert s['size'] == 0, 'unexpected section %s' % n
        # .ARM.exidx (unwind "cantunwind" entries, R_ARM_PREL31 into itself) is not placed.

    image = bytearray()
    secaddr = {}
    for i in order:
        s = elf.secs[i]
        align = max(s['align'], 1)
        while (base + len(image)) % align:
            image.append(0)
        secaddr[i] = base + len(image)
        image += d[s['off']:s['off'] + s['size']]
    while len(image) % 4:
        image.append(0)

    def sym_addr(j):
        sym = elf.syms[j]
        if sym['shndx'] == 0 or sym['shndx'] >= 0xff00:
            raise SystemExit('undefined/absolute symbol in relocation: %r' % sym['name'])
        assert sym['shndx'] in secaddr, 'symbol %r lives in unplaced section %s' % (
            sym['name'], elf.secs[sym['shndx']]['name'])
        return secaddr[sym['shndx']] + sym['value'], sym

    # ---- relocations ---------------------------------------------------------------
    nrel = 0
    for i in order:
        for r_off, r_type, r_sym in elf.rels(i):
            P = secaddr[i] + r_off
            o = P - base
            S, sym = sym_addr(r_sym)
            T = 1 if sym['type'] == STT_FUNC else 0
            if r_type in (R_ARM_THM_CALL, R_ARM_THM_JUMP24):
                hw1, hw2 = struct.unpack_from('<HH', image, o)
                A = dec_bl_imm(hw1, hw2)
                if sym['type'] == STT_SECTION:
                    assert elf.secs[sym['shndx']]['name'].startswith('.text'), 'branch into non-text'
                    T = 1   # Thumb-only image
                off = ((S + A) | T) - P
                if r_type == R_ARM_THM_JUMP24:
                    assert (hw2 & 0xd000) == 0x9000
                else:
                    assert (hw2 & 0xd000) == 0xd000, 'BLX to our own code not supported'
                hw1, hw2 = enc_bl(hw1, hw2, off & ~1)
                struct.pack_into('<HH', image, o, hw1, hw2)
            elif r_type == R_ARM_THM_JUMP19:
                hw1, hw2 = struct.unpack_from('<HH', image, o)
                A = dec_bcond_imm(hw1, hw2)
                off = ((S + A) | 1) - P
                hw1, hw2 = enc_bcond(hw1, hw2, off & ~1)
                struct.pack_into('<HH', image, o, hw1, hw2)
            elif r_type in (R_ARM_THM_MOVW_ABS_NC, R_ARM_THM_MOVT_ABS):
                hw1, hw2 = struct.unpack_from('<HH', image, o)
                A = sext(dec_movw_imm(hw1, hw2), 16)
                X = (S + A) | T
                v = X & 0xffff if r_type == R_ARM_THM_MOVW_ABS_NC else (X >> 16) & 0xffff
                hw1, hw2 = enc_movw_imm(hw1, hw2, v)
                struct.pack_into('<HH', image, o, hw1, hw2)
            elif r_type == R_ARM_ABS32:
                A = struct.unpack_from('<I', image, o)[0]
                if sym['type'] == STT_SECTION and elf.secs[sym['shndx']]['name'].startswith('.text'):
                    raise SystemExit('R_ARM_ABS32 to a .text section symbol at %#x: cannot infer Thumb bit' % P)
                struct.pack_into('<I', image, o, ((S + A) | T) & 0xffffffff)
            elif r_type == R_ARM_REL32:
                A = struct.unpack_from('<I', image, o)[0]
                struct.pack_into('<I', image, o, (((S + A) | T) - P) & 0xffffffff)
            else:
                raise SystemExit('unsupported relocation type %d at %#x (sym %r)' % (r_type, P, sym['name']))
            nrel += 1

    open(out_path, 'wb').write(image)
    symbols = {}
    for sym in elf.syms:
        if sym['type'] in (STT_FUNC, 1) and sym['shndx'] in secaddr and sym['name']:
            a = secaddr[sym['shndx']] + sym['value']
            symbols[sym['name']] = a | (1 if sym['type'] == STT_FUNC else 0)
    if map_path:
        with open(map_path, 'w') as f:
            for i in order:
                s = elf.secs[i]
                f.write('section %-24s %#x size %#x\n' % (s['name'], secaddr[i], s['size']))
            for k, v in sorted(symbols.items(), key=lambda kv: kv[1]):
                f.write('%#010x %s\n' % (v, k))
            f.write('relocations applied: %d\n' % nrel)
    return image, symbols, nrel


if __name__ == '__main__':
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    img, syms, n = link(sys.argv[1], int(sys.argv[2], 16), sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
    print('image %d bytes, %d relocations' % (len(img), n))
    for k, v in sorted(syms.items(), key=lambda kv: kv[1]):
        print('%#010x %s' % (v, k))
