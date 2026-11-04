# sl6801-kids-player

A firmware patch that turns a cheap no-name MP3 player into a simple music player for a young
child. You pick a category, then a song. There are no menus to get lost in, and no clock
screensaver.

It patches the player's own firmware in place. The stock system, audio engine and file handling
are all kept; the patch replaces two screens and fixes a few behaviours. It takes about 5 KB of
new code and a few dozen changed bytes.

> **Status:** works on one device with firmware `yp3_2.0.43`, used daily. Any other firmware
> version is refused by the build. Flashing can brick the player, but the ROM bootloader below
> has always recovered it. Use at your own risk.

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

- **Category screen** (replaces the home icon grid): left/right move the highlight, Play starts
  that category.
- **Player screen** (replaces "now playing"), black background:
  - top: the song title, the artist from the MP3's ID3 tag (in blue), a progress bar and the time;
  - bottom, below a blue line: a 4-row list limited to the current category. Left/right move the
    highlight and wrap around within the category. Nothing plays until Play is pressed. Play
    starts the highlighted song, or pauses/resumes if it is the one already playing. `>` marks the
    playing song.
  - Hold Play to go back to the categories; the music keeps playing.
- **Volume:** the stock behaviour (hold VOL, then prev/next). The bar is drawn horizontal, solid
  and boxed, and previous = quieter, next = louder.
- **No clock screensaver.**

A short demo video: *(to come)*.

## The device

| | |
|---|---|
| Sold as | "Portable MP3 Player – 1.8 inch colour screen, Bluetooth, FM radio, e-books, recording", e.g. the Kebidumei mini MP3 player ([example listing](https://shopee.com.my/product/1432004273/26703327330)). The box says *audio Play* with a "Rock Star" picture. Many identical units are sold under other names. |
| Front | 1.8" 128×160 colour screen, click wheel with **M** (top), **VOL** (bottom), **prev**, **next** and **play/pause** (centre) |
| Stock UI | 3×3 icon grid: music, video, sound recording, radio, e-book, picture, game, set up, file |
| SoC | Smartlink / JointsBee **SL6801** (ARMv7-M Cortex-M class, Thumb-2), FreeRTOS + **LVGL 8.3** |
| Firmware | **`yp3_2.0.43`** (FIRM partition build stamp 2311031556) |
| Flash | 2 MiB SPI NOR, id `0x14851485`, memory-mapped at `0xC00000` |
| USB | `301a:2801` in normal use (mass storage for the microSD card), `301a:2800` in ROM bootloader mode |
| Storage | microSD card (FAT); the firmware keeps its indexes in `DBROOT/` on the card |

To check that yours is the same: plug it in, look for USB id `301a:2801`, then take a backup
(below). `firmware/build.py` refuses any dump whose FIRM CRC is not `0xdd05` or whose patched
sites don't hold the expected stock bytes.

## Requirements

- macOS or Linux, Python 3, `clang` with the ARM target (Apple's `/usr/bin/clang` works)
- [`smartlink_flash`](https://github.com/ilyakurdyukov/smartlink_flash) by Ilya Kurdyukov. Build it
  and point `SMTLINK` at `smtlink_dump`. On macOS it needs root to detach the mass-storage driver:
  `export SMTLINK="sudo /path/to/smtlink_dump"`.
- A direct USB port. Hubs caused unstable reads.

## Use

1. **Enter bootloader mode:** switch the player fully off, hold **VOL**, plug the cable in, and keep
   holding for about 5 s. The screen stays black.
2. **Back up your own firmware.** It is not distributed here, and you need it to build and to
   restore.
   ```bash
   ./flash.sh backup stock-2M.bin
   ```
3. **Prepare the card.** Put your MP3s in one folder per category (1 to 5, in order):
   ```bash
   python3 card/build_card.py ~/my-music out
   ```
   This writes `out/MUSIC/001 Title.mp3 …` and `firmware/categories.json`. Copy `MUSIC/` to the
   card's root, delete the card's `DBROOT/` folder, and make sure no macOS `._*` files end up on
   the card (`dot_clean -m /Volumes/<card>`). The player lists those files as songs.
4. **Build** (offline, from your backup):
   ```bash
   python3 firmware/build.py stock-2M.bin -o patched-2M.bin
   ```
5. **Flash** (bootloader mode again):
   ```bash
   ./flash.sh write patched-2M.bin
   ```
   Only the sectors that differ are written. Each is verified by reading it back, and the whole chip
   is compared at the end. The settings area is never touched.
6. Unplug the player and switch it on with a long press. The first start after a card change
   takes a few seconds while the player rebuilds its index.

**Restore the original firmware:** `./flash.sh write stock-2M.bin` in bootloader mode.

**Changing the music later:** rerun steps 3 to 5. Category sizes are compiled into the firmware,
so if a category gains or loses songs, rebuild and reflash. Renaming songs within the same counts
needs no reflash.

## How it was done

[`docs/REVERSING.md`](docs/REVERSING.md) has the firmware map: flash layout and CRC, tasks and
queues, the page system, the media database, playback commands, keys and volume, every hook with
its address, and the bugs met along the way.

## Credits

- [smartlink_flash](https://github.com/ilyakurdyukov/smartlink_flash): the USB bootloader protocol
  and the tool everything here relies on.
- [OpenHuilian](https://github.com/spacedouut/OpenHuilian) and [OpenPod](https://github.com/zeroproj/openpod):
  notes and a custom firmware for related Smartlink devices. OpenPod targets a different
  `yp3_2.0.43` build; **do not flash it on this player**.
- Reverse engineering with Ghidra and radare2.

## License

The code in this repository is MIT licensed. The stock firmware belongs to its vendor and is not
included. You build from your own backup.
