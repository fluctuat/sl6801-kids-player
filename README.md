# sl6801-kids-player

*Several evenings of reverse engineering, so a five-year-old can find "Baby Shark" without opening
the e-book reader.*

This project patches the firmware of a cheap no-name MP3 player so it does one thing: play music.
Pick a category, pick a song, press play. Gone are the 3×3 icon grid (music, video, sound
recording, radio, e-book, picture, game, set up, file), the "Albums" menu that nobody wants, and the
clock screensaver that took over the moment you looked away.

Could you have bought a €30 kids' player instead? Yes. Did that stop us? Clearly not.

What it touches: the player's own firmware, in place. The stock system, audio engine and card
handling all stay. The patch swaps two screens and corrects a handful of habits, using about 5 KB
of new code and a few dozen changed bytes.

> **Status:** "works on our machine": one device, firmware `yp3_2.0.43`, used every day by a very
> demanding customer. Any other firmware version is refused. Flashing *can* brick the player; so
> far the ROM bootloader below has always brought it back. Your warranty was probably never real
> anyway.

## What it looks like

```
 at boot                         after Play                     hold VOL, then prev/next
+--------------------+          +--------------------+          +--------------------+
|  08:00         [=] |          | All the Small  [=] |          | All the Small  [=] |
| +----------------+ |          | Things             |          | Things             |
| |   Chansons     | |          | blink-182          |  (blue)  | +----------------+ |
| +----------------+ |          | ======-----------  |          | |█████████░░░░░░░| |
| |   Comptines    | |  Play    | 00:00:37           |          | +----------------+ |
| +----------------+ | -------> |--------------------| (blue)   | 00:00:37           |
| | Emilie Jolie   | |          |   Chanson finale   |          |   ...              |
| |    Songs       | | <------- | > All the Small... |          |                    |
| |   Nursery      | | hold     | [ APT            ] |  (blue)  |                    |
+--------------------+  Play    +--------------------+          +--------------------+
```

- **Category screen** (replaces the home icon grid): left/right to choose, Play to go.
- **Player screen** (replaces "now playing"), on a black background:
  - top: the song title, the artist from the MP3's ID3 tag (in blue), a progress bar and the time;
  - bottom, below a blue line: a 4-row list of the current category only, so there's no scrolling
    past 104 songs to reach song 80. Left/right move the highlight and wrap around. Nothing plays
    until Play is pressed. Play starts the highlighted song, or pauses/resumes the one already
    playing. `>` marks the song that's playing.
  - Hold Play to go back to the categories; the music keeps playing meanwhile.
- **Volume:** the stock gesture (hold VOL, then prev/next), but the bar is now horizontal, solid and
  boxed, and *previous = quieter*, like a normal human would expect.
- **No clock screensaver.** It's 2026; the child does not need a desk clock.

Demo video: *(coming soon, filmed by a parent holding the player at an awkward angle)*.

## The device

| | |
|---|---|
| Sold as | "Portable MP3 Player – 1.8 inch colour screen, Bluetooth, FM radio, e-books, recording", e.g. the Kebidumei mini MP3 player ([example listing](https://shopee.com.my/product/1432004273/26703327330)). The box says *audio Play* with a "Rock Star" skull. The same unit is sold under many other names. |
| Front | 1.8" 128×160 colour screen, click wheel with **M** (top), **VOL** (bottom), **prev**, **next** and **play/pause** (centre) |
| SoC | Smartlink / JointsBee **SL6801** (ARMv7-M, Thumb-2), FreeRTOS + **LVGL 8.3** |
| Firmware | **`yp3_2.0.43`** (FIRM build stamp 2311031556) |
| Flash | 2 MiB SPI NOR, id `0x14851485`, memory-mapped at `0xC00000` |
| USB | `301a:2801` normally (mass storage for the microSD card), `301a:2800` in ROM bootloader mode |
| Storage | microSD (FAT); the firmware keeps its indexes in `DBROOT/` on the card |

Is yours the same? Plug it in and look for USB id `301a:2801`, then take a backup (below). The
build refuses any dump whose FIRM CRC is not `0xdd05`, or whose patched spots don't contain the
expected bytes. In other words it says no politely instead of bricking.

## You will need

- macOS or Linux, Python 3
- [`smartlink_flash`](https://github.com/ilyakurdyukov/smartlink_flash) by Ilya Kurdyukov, the hero
  of this story. Build it and point `SMTLINK` at `smtlink_dump`. macOS needs root to detach the
  mass-storage driver: `export SMTLINK="sudo /path/to/smtlink_dump"`
- `clang` with the ARM target, only if you want your own categories (Apple's `/usr/bin/clang` works)
- A direct USB port. Hubs gave flaky reads, which is not what you want while rewriting flash.

## Use

1. **Bootloader mode:** switch the player fully off, hold **VOL**, plug the cable in, and keep
   holding for about 5 s. The screen stays black, as if nothing happened. Something happened.
2. **Back up your own firmware.** It isn't distributed here. You need it to patch and to restore:
   ```bash
   ./flash.sh backup stock-2M.bin
   ```
3. **Patch it**, one of two ways:
   - **Quick, no compiler** (default categories: Chansons, Comptines, Emilie Jolie, Songs,
     Nursery with 4/37/19/35/10 songs). Use this to try it, or if your card has the same shape:
     ```bash
     python3 firmware/apply_patch.py stock-2M.bin -o patched-2M.bin
     ```
   - **Your own categories:** put your MP3s in one folder per category (1 to 5 folders, in order),
     then:
     ```bash
     python3 card/build_card.py ~/my-music out          # writes out/MUSIC and firmware/categories.json
     python3 firmware/build.py stock-2M.bin -o patched-2M.bin
     ```
4. **Prepare the card:** copy `MUSIC/` to the card's root and delete the card's `DBROOT/` folder.
   Keep macOS `._*` files off the card (`dot_clean -m /Volumes/<card>`): the player happily lists
   them as songs, and they sort first.
5. **Flash** (bootloader mode again):
   ```bash
   ./flash.sh write patched-2M.bin
   ```
   Only the sectors that differ are written. Each is read back and checked, then the whole chip is
   compared. The settings area is never touched.
6. Unplug, switch on with a long press. The first start after a card change takes a few seconds
   while the player re-indexes.

**Undo everything:** `./flash.sh write stock-2M.bin` in bootloader mode.

**New music later:** rerun steps 3 to 5. Category sizes are baked into the firmware, so if a
category gains or loses songs, rebuild and reflash.

## What's in the box

| Path | |
|---|---|
| `firmware/page.c` | the new screens and helpers (C, compiled to ~5 KB of Thumb-2) |
| `firmware/build.py`, `link.py` | compile, lay out at `0xDA4000`, hook into the stock firmware, fix the CRC |
| `firmware/prebuilt/*.patch.json` | the same patch as data: our bytes, plus the ~60 stock bytes it expects to replace |
| `firmware/apply_patch.py` | applies that file to your dump |
| `card/build_card.py` | category folders → numbered `MUSIC/` folder + `categories.json` |
| `flash.sh` | backup / write through `smtlink_dump` |
| `docs/REVERSING.md` | how the firmware works and where everything was hooked |

## How it was done

[`docs/REVERSING.md`](docs/REVERSING.md) has the firmware map and every pitfall: the flash layout
and CRC, tasks and queues, the page system, the media database, playback, volume, every hook with
its address, and the bugs met along the way. One example: the player refused to play perfectly
good MP3s with "Unsupported Files" because one index file hadn't been built.

## Credits

- [smartlink_flash](https://github.com/ilyakurdyukov/smartlink_flash): the USB bootloader protocol
  and the tool everything here stands on.
- [OpenHuilian](https://github.com/spacedouut/OpenHuilian) and [OpenPod](https://github.com/zeroproj/openpod):
  notes and a custom firmware for related Smartlink devices. OpenPod targets a *different*
  `yp3_2.0.43` build; **do not flash it on this player**.
- Ghidra and radare2, for making several evenings disappear.

## Legal-ish

The vendor's firmware is not included: no stock image, no patched image. You patch your own
backup on your own device. This repository contains only original code, this project's own bytes,
and the ~60 stock bytes the patcher checks before touching anything. Reverse engineering was done
for interoperability with hardware we own. This is not legal advice; check the rules where you
live.

The code here is MIT licensed.
