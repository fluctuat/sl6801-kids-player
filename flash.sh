#!/bin/bash
# Backup, flash and restore for the SL6801 player in ROM bootloader mode (USB 301a:2800).
#
# Bootloader mode: switch the player fully off, hold VOL, plug the USB cable in, keep holding
# ~5 s. The screen stays black. Use a direct USB port, not a hub.
#
#   ./flash.sh backup <out.bin>   read the 2 MiB flash twice and keep it only if both reads match
#   ./flash.sh write  <image.bin> write every 4 KB sector that differs (settings area untouched),
#                                 verify each sector by read-back, then compare the whole chip
#
# Restore the original firmware: ./flash.sh write <your-backup.bin>
#
# SMTLINK = path to smtlink_dump from https://github.com/ilyakurdyukov/smartlink_flash
# (on macOS it needs root to detach the mass-storage driver: SMTLINK="sudo /path/smtlink_dump").
set -u
SMTLINK="${SMTLINK:-smtlink_dump}"
ID="--id 301a:2800"
cmd="${1:-}"; file="${2:-}"
[ -n "$cmd" ] && [ -n "$file" ] || { sed -n '2,15p' "$0"; exit 1; }
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
fail() { echo "*** $*" >&2; exit 1; }

case "$cmd" in
backup)
  [ -e "$file" ] && fail "$file exists"
  $SMTLINK --wait 15 $ID init flash_id read_flash 0 2M "$W/a.bin" read_flash 0 2M "$W/b.bin" || fail "read failed"
  [ "$(wc -c < "$W/a.bin")" -eq 2097152 ] || fail "readback length is not 2 MiB"
  cmp -s "$W/a.bin" "$W/b.bin" || fail "the two reads differ: unstable USB link, try another port or cable"
  cp "$W/a.bin" "$file" && shasum -a 256 "$file" && echo "backup OK: $file"
  ;;
write)
  [ -f "$file" ] || fail "no such image: $file"
  $SMTLINK --wait 15 $ID init flash_id read_flash 0 2M "$W/before.bin" || fail "initial read failed; nothing written"
  SECTORS=$(python3 -I - "$W/before.bin" "$file" "$W" <<'PY'
import sys
a = open(sys.argv[1], 'rb').read(); b = open(sys.argv[2], 'rb').read(); w = sys.argv[3]
assert len(a) == 2 * 1024 * 1024, 'initial readback length %d != 2 MiB' % len(a)
assert len(b) >= 0x1fc000, 'image too small'
assert a[:0xd000] == b[:0xd000], 'bootloader area differs from the image: refusing (wrong device or image?)'
out = []
for s in range(0, 0x1fc000, 0x1000):              # 0x1fc000.. = settings (PSMP), never written
    if a[s:s + 0x1000] != b[s:s + 0x1000]:
        open('%s/want_%06X.bin' % (w, s), 'wb').write(b[s:s + 0x1000]); out.append('%06X' % s)
print(' '.join(out))
PY
) || fail "chip check failed; nothing written"
  echo "sectors to write: ${SECTORS:-none}"
  for s in $SECTORS; do
    $SMTLINK $ID write_flash 0x$s 0 0x1000 "$W/want_$s.bin" read_flash 0x$s 0x1000 "$W/after_$s.bin" || fail "sector 0x$s write failed"
    cmp -s "$W/after_$s.bin" "$W/want_$s.bin" || fail "sector 0x$s differs after write"
    echo "sector 0x$s written and verified"
  done
  $SMTLINK $ID read_flash 0 2M "$W/after.bin" || fail "final read failed"
  python3 -I - "$W/after.bin" "$file" <<'PY' || fail "final chip verification failed"
import sys
a = open(sys.argv[1], 'rb').read(); b = open(sys.argv[2], 'rb').read()
if len(a) != 2 * 1024 * 1024:
    sys.exit('final readback length %d != 2 MiB' % len(a))
if len(b) < 0x1fc000:
    sys.exit('image too small (%d bytes)' % len(b))
n = sum(1 for i in range(0x1fc000) if a[i] != b[i])
if n != 0:
    sys.exit('WARNING: %d bytes differ' % n)
print('DONE: chip matches the image')
PY
  echo "Unplug the player and switch it on (long press)."
  ;;
*) fail "unknown command $cmd" ;;
esac
