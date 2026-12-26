#!/usr/bin/env python3
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_CARD = os.path.join(ROOT, 'card', 'build_card.py')
APPLY_PATCH = os.path.join(ROOT, 'firmware', 'apply_patch.py')
FLASH_SH = os.path.join(ROOT, 'flash.sh')

SIZE = 2 * 1024 * 1024
FIRM_START = 0xe000
FIRM_LEN = 0x192b18
FIRM_CRC_OFF = 0xd01c


def crc16_ccitt(data, crc=0xffff):
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc


class BuildCardTests(unittest.TestCase):
    def test_rejects_empty_category_name_after_prefix_strip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'src')
            out = os.path.join(tmp, 'out')
            cat_dir = os.path.join(src, '01 - ')
            os.makedirs(cat_dir)
            with open(os.path.join(cat_dir, 'song.mp3'), 'wb') as fp:
                fp.write(b'ID3')

            res = subprocess.run(
                [sys.executable, BUILD_CARD, src, out, '--categories', os.path.join(tmp, 'cats.json')],
                capture_output=True, text=True
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn('empty category name', res.stderr.lower())
            self.assertFalse(os.path.exists(os.path.join(out, 'MUSIC')))

    def test_rejects_more_than_999_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'src')
            out = os.path.join(tmp, 'out')
            cat1 = os.path.join(src, '1 Alpha')
            cat2 = os.path.join(src, '2 Beta')
            os.makedirs(cat1)
            os.makedirs(cat2)
            for i in range(500):
                open(os.path.join(cat1, f'{i:04d}.mp3'), 'wb').close()
            for i in range(500):
                open(os.path.join(cat2, f'{i:04d}.mp3'), 'wb').close()

            res = subprocess.run(
                [sys.executable, BUILD_CARD, src, out, '--categories', os.path.join(tmp, 'cats.json')],
                capture_output=True, text=True
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn('999', res.stderr)
            self.assertFalse(os.path.exists(os.path.join(out, 'MUSIC')))

    def test_builds_valid_card_and_categories_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'src')
            out = os.path.join(tmp, 'out')
            cats_path = os.path.join(tmp, 'categories.json')
            cat1 = os.path.join(src, '1 Chansons')
            os.makedirs(cat1)
            with open(os.path.join(cat1, '01 Baby Shark.mp3'), 'wb') as fp:
                fp.write(b'mp3data')

            res = subprocess.run(
                [sys.executable, BUILD_CARD, src, out, '--categories', cats_path],
                capture_output=True, text=True
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(os.path.isfile(os.path.join(out, 'MUSIC', '001 Baby Shark.mp3')))
            with open(cats_path) as fp:
                data = json.load(fp)
            self.assertEqual(data, {'categories': [{'name': 'Chansons', 'count': 1}]})


class ApplyPatchTests(unittest.TestCase):
    def _make_image(self, fill=0xff, valid_crc=True, patch_byte=None):
        img = bytearray([fill]) * SIZE
        if patch_byte is not None:
            img[FIRM_START] = patch_byte
        crc = crc16_ccitt(img[FIRM_START:FIRM_START + FIRM_LEN])
        if not valid_crc:
            crc ^= 0xffff
        struct.pack_into('<H', img, FIRM_CRC_OFF, crc)
        return bytes(img)

    def test_make_without_patched_arg_exits_cleanly_without_typeerror(self):
        with tempfile.TemporaryDirectory() as tmp:
            stock = os.path.join(tmp, 'stock.bin')
            with open(stock, 'wb') as fp:
                fp.write(self._make_image())

            res = subprocess.run(
                [sys.executable, APPLY_PATCH, '--make', stock, '-p', os.path.join(tmp, 'out.json')],
                capture_output=True, text=True
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertNotIn('TypeError', res.stderr)
            self.assertIn('--make', res.stderr)

    def test_make_rejects_short_patched_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            stock = os.path.join(tmp, 'stock.bin')
            short = os.path.join(tmp, 'short.bin')
            with open(stock, 'wb') as fp:
                fp.write(self._make_image())
            with open(short, 'wb') as fp:
                fp.write(b'\x00' * 1024)

            res = subprocess.run(
                [sys.executable, APPLY_PATCH, '--make', stock, short, '-p', os.path.join(tmp, 'out.json')],
                capture_output=True, text=True
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn('2 MiB', res.stderr)

    def test_make_rejects_bad_crc_and_accepts_valid_crc(self):
        with tempfile.TemporaryDirectory() as tmp:
            stock = os.path.join(tmp, 'stock.bin')
            bad = os.path.join(tmp, 'bad.bin')
            good = os.path.join(tmp, 'good.bin')
            patch_json = os.path.join(tmp, 'p.json')
            out_bin = os.path.join(tmp, 'rebuilt.bin')

            with open(stock, 'wb') as fp:
                fp.write(self._make_image(fill=0x00, valid_crc=True, patch_byte=0x11))
            with open(bad, 'wb') as fp:
                fp.write(self._make_image(fill=0x00, valid_crc=False, patch_byte=0x22))
            with open(good, 'wb') as fp:
                fp.write(self._make_image(fill=0x00, valid_crc=True, patch_byte=0x22))

            res_bad = subprocess.run(
                [sys.executable, APPLY_PATCH, '--make', stock, bad, '-p', patch_json],
                capture_output=True, text=True
            )
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn('CRC mismatch', res_bad.stderr)

            res_good = subprocess.run(
                [sys.executable, APPLY_PATCH, '--make', stock, good, '-p', patch_json],
                capture_output=True, text=True
            )
            self.assertEqual(res_good.returncode, 0, res_good.stderr)

            res_apply = subprocess.run(
                [sys.executable, APPLY_PATCH, stock, '-p', patch_json, '-o', out_bin],
                capture_output=True, text=True
            )
            self.assertEqual(res_apply.returncode, 0, res_apply.stderr)
            with open(good, 'rb') as fp1, open(out_bin, 'rb') as fp2:
                self.assertEqual(fp1.read(), fp2.read())


class FlashScriptTests(unittest.TestCase):
    def _write_mock_smtlink(self, path, mode):
        script = f"""#!/usr/bin/env python3
import shutil, sys
args = sys.argv[1:]
mode = {mode!r}
i = 0
while i < len(args):
    if args[i] == 'read_flash':
        off, size, out = args[i+1], args[i+2], args[i+3]
        i += 4
        if out.endswith('before.bin') and mode == 'short_before':
            open(out, 'wb').write(b'\\x00' * 4096)
        elif out.endswith('after.bin') and mode == 'final_mismatch':
            data = bytearray(2 * 1024 * 1024)
            data[0xe000] = 0x99
            open(out, 'wb').write(data)
        elif out.endswith('after.bin') and mode == 'ok':
            data = bytearray(2 * 1024 * 1024)
            data[0xe000] = 0x42
            open(out, 'wb').write(data)
        elif off == '0x00E000' and out.endswith('.bin'):
            data = bytearray(0x1000)
            data[0] = 0x42
            open(out, 'wb').write(data)
        else:
            open(out, 'wb').write(bytes(2 * 1024 * 1024))
    elif args[i] == 'write_flash':
        i += 5
    else:
        i += 1
"""
        with open(path, 'w') as fp:
            fp.write(script)
        os.chmod(path, stat.S_IRWXU)

    def test_write_fails_on_short_initial_readback_and_cleans_tempdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            mock = os.path.join(tmp, 'smtlink')
            img = os.path.join(tmp, 'img.bin')
            tmpdir = os.path.join(tmp, 'work')
            os.makedirs(tmpdir)
            self._write_mock_smtlink(mock, 'short_before')
            with open(img, 'wb') as fp:
                fp.write(bytes(SIZE))

            env = dict(os.environ, SMTLINK=mock, TMPDIR=tmpdir)
            res = subprocess.run(['bash', FLASH_SH, 'write', img], capture_output=True, text=True, env=env)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn('2 MiB', res.stderr)
            self.assertEqual(os.listdir(tmpdir), [])

    def test_write_fails_nonzero_on_final_readback_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            mock = os.path.join(tmp, 'smtlink')
            img = os.path.join(tmp, 'img.bin')
            tmpdir = os.path.join(tmp, 'work')
            os.makedirs(tmpdir)
            self._write_mock_smtlink(mock, 'final_mismatch')
            data = bytearray(SIZE)
            data[0xe000] = 0x42
            with open(img, 'wb') as fp:
                fp.write(data)

            env = dict(os.environ, SMTLINK=mock, TMPDIR=tmpdir)
            res = subprocess.run(['bash', FLASH_SH, 'write', img], capture_output=True, text=True, env=env)
            self.assertNotEqual(res.returncode, 0)
            self.assertNotIn('Unplug the player', res.stdout)
            self.assertEqual(os.listdir(tmpdir), [])

    def test_write_succeeds_on_exact_match_and_cleans_tempdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            mock = os.path.join(tmp, 'smtlink')
            img = os.path.join(tmp, 'img.bin')
            tmpdir = os.path.join(tmp, 'work')
            os.makedirs(tmpdir)
            self._write_mock_smtlink(mock, 'ok')
            data = bytearray(SIZE)
            data[0xe000] = 0x42
            with open(img, 'wb') as fp:
                fp.write(data)

            env = dict(os.environ, SMTLINK=mock, TMPDIR=tmpdir)
            res = subprocess.run(['bash', FLASH_SH, 'write', img], capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn('DONE: chip matches the image', res.stdout)
            self.assertIn('Unplug the player', res.stdout)
            self.assertEqual(os.listdir(tmpdir), [])


if __name__ == '__main__':
    unittest.main()
