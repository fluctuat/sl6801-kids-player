# Reverse-engineering notes: SL6801, firmware yp3_2.0.43

All addresses are **XIP addresses**: flash offset + `0xC00000`. `FUN_xxxxxx` names are Ghidra's
defaults for functions at that address. Everything here was read from this one firmware build. Some
of it is inference, which is flagged where it matters.

Tools: [smartlink_flash](https://github.com/ilyakurdyukov/smartlink_flash) for dumping and
writing, Ghidra headless (language `ARM:LE:32:Cortex`, raw binary loaded at `0xC00000`) and
radare2 (`r2 -a arm -b 16 -m 0xC00000 dump.bin`).

## 1. Flash layout

| Flash offset | What |
|---|---|
| `0x000000` | `HLKJ` second-stage bootloader |
| `0x00D000` | partition table. Entry `FIRM`: offset `0xE000`, length `0x192B18`, **CRC16 at `0xD01C`** |
| `0x00E000` | `FIRM`: the application (code, read-only data, initial RAM images) |
| `0x1A0B18`–`0x1A0FFF` | zero padding after FIRM, outside the CRC |
| `0x1A1000` | `TONE` partition (`alarm1.mp3` …, `0x2038` bytes) |
| `0x1A3038`–`0x1FBFFF` | **≈356 KB erased (0xFF), not in any partition**: the patch's code goes at `0x1A4000` |
| `0x1FC000` | `PSMP` settings (volume, language …). Never written. |

The CRC is CRC16-CCITT, init `0xFFFF`, over `FIRM` (stock value `0xDD05`). The bootloader checks
only this CRC; there is no signature. Any edit inside `FIRM` therefore needs the CRC updated.
Code placed in the erased area needs nothing.

**ROM bootloader:** hold VOL while plugging in USB → device `301a:2800`. Reading and writing work
through `smtlink_dump`, which erases each 4 KB sector before writing it. This is the recovery path
for any bad patch.

## 2. Runtime

- 128×160 portrait, RGB565 with **LV_COLOR_16_SWAP = 1** (colours are byte-swapped: blue `0x001F`
  is written `0x1F00`). LVGL 8.3, 40 KB heap (`lv_mem_init` at `0xd586a8`).
- Fonts: the UI text font at RAM `0x819C78` (15 px, 1 bpp, ASCII + full Latin‑1 + CJK) and an
  ASCII-only montserrat‑18 at `0xCDF3B0`.
- FreeRTOS tasks (descriptor id → role):
  - **3 ViewTask** `0xcf8840`, 16 KB stack: the LVGL loop and all page code.
  - **0xb PreTask** `0xcf8730` → `FUN_d0f320`, the "presenter"/app logic: page handlers,
    playback commands.
  - **9 MgrTask** `0xd40534`, **4 KB stack**: DBS replies and the callback table.
  - **10 DbsTask** `0xd3fef0`, 16 KB stack: media database / folder scans.
  - **8**: the player (decoder) task.
- UI → app: `FUN_d23aac(page, type, idx, ctrl)` posts an event to the PreTask.
- App → UI: a `0x414`-byte message `{u16 page, u16 kind, u16 idx, u16 ctrl, u16 len, …, u32 value
  @+0xC, u32 strlen @+0x10, char str[] @+0x14}` sent with `FUN_d0de2c(msg)` + `FUN_d0de94()`.
  The stock buffer is `0x8238F9`.
- The view context pointer is at `*(u32*)0x81CE2C`:
  - `+0x38` is the volume bar object (non‑zero while it is shown);
  - `+0x9C + 4*page` are the per-page structs, freed generically by the teardown `FUN_d23f3c`.

## 3. Pages

`FUN_d240ac(page)` tears down the current page and calls the page's create function. Each page
also has an "event reply" handler, reached through thunks after the jump table at `0xd244d4`.

| Page | Stock create / reply | Patched to |
|---|---|---|
| 1 home grid | `bl FUN_d2f154` @ `0xd24128`, `b.w FUN_d2f4b4` @ `0xd24624` | category chooser |
| 4 now playing | `bl FUN_d32418` @ `0xd2414a`, `b.w FUN_d3285c` @ `0xd2463c` | split player/list page |
| 0x22 folder list | `FUN_d072d0` (app side) | unchanged, unused |
| 0x48 screen clock | opened by `FUN_d0eb10` | `FUN_d0eb10` → `bx lr` |

A create function returns 0 on success; on failure the page switch silently leaves an empty
screen. Keys reach a page through an `LV_EVENT_KEY` callback on the screen object, which is added
to the default group, exactly as stock page 4 does. Key codes:

- `0x14` prev, `0x13` next, `0x0A` play;
- `0xA1` long play;
- `0x85`/`0x88` long prev/next, `0x86`/`0x89` their release;
- `0x81` M, `0xA0` VOL.

On the player page the patch sends both M and long Play to the stock "back" event
`FUN_d23aac(4, 1, 0, 0x15)`, which the app answers by opening page 1 (the category chooser).

## 4. Media database and playback (the part that took longest)

The player never plays "a file". It plays an **index into a playlist file** on the card:

- `0:\DBROOT\db_folder<depth>.db` is the browse index of a folder, built by `FUN_d6de1c` /
  `FUN_d6de4c(path)`. Records are 0x204 bytes: header record 0 holds the folder path; then full
  path @0, display name @0xFF, type flags @0x200 (`0x10000` audio, `0x200000` directory).
- `0:\DBROOT\db_fpl.db` is the **folder playlist**: the audio-only copy of one browse index,
  built **only** by `FUN_d6dec0(path)`.
- `FUN_d01144(idx)` copies the folder path from `0x81BE68` to `0x81BCD0`, reads record `idx` of
  `db_fpl.db` (`FUN_d6df20`), sets mode 5, starts playback (`FUN_cff27c(0)`) and opens page 4.
  If the playlist wasn't built for that folder it shows *"Unsupported Files"*, which is misleading:
  nothing is wrong with the MP3s.
- The stock "pick a song in a folder" path: page 0x22 OK → DBS opcode 4 → `FUN_d6dec0(dir)` +
  `FUN_d6dfa8(file)` → callback 4 = `FUN_d01144(index)`.
- Playback state lives at `0x81BC84`:
  - `+0` mode (5 = folder);
  - `+0x20` = `0x81BCA4` current index;
  - `+0x24` = `0x81BCA8` count;
  - `0x81BC88` elapsed seconds.
- Player commands go through `FUN_cff27c(cmd)`: 0 play {mode, index, elapsed}, 1 stop, 2/3
  pause/resume, 4 prev, 5 next.
- **The DBS mutex** (`*(*(u32*)0x81DC08) + 0x5C`) is taken with an infinite timeout by every
  `FUN_d6dexx` wrapper. The DbsTask also posts progress toasts to the UI with a **blocking** queue
  send while holding it. So the **ViewTask must never call a DBS function**, or a running scan
  deadlocks the UI. In this patch the page asks the app task, which reads and sends the data back
  as label messages.
- The DBS callback table is filled by `FUN_d3f350(i, fn)`. Callback 3 ("folder scanned") is a
  literal at `0xd0dc6c`; the patch points it at its own `cb3_play`.

## 5. Volume

- The key task handles the volume keys itself (`0xcfd2xx`–`0xcfe9xx`):
  - `FUN_cfc7dc(0x24)` steps the volume up and `FUN_cfc7dc(0x23)` steps it down (±5, range
    0..100);
  - it then sends `{0, state, type, level}` with `FUN_cfcaa8(8, msg)` to the player and
    `FUN_cfcaa8(0xb, msg)` to the presenter.
- On a long VOL press the presenter builds the bar `FUN_d21d7c` (12×94, right edge), puts it in its
  own key group (so prev/next go to it), and stores it at ctx+0x38.
- The patch:
  - swaps the 12 `movs r0,#0x23/#0x24` before `FUN_cfc7dc`, so previous = down;
  - resizes and recentres the bar (104×20);
  - recolours it;
  - hooks `lv_bar_set_range` (`0xd21e18`) to add an opaque box, border and padding;
  - hooks the icon `lv_obj_align` (`0xd21e62`) to hide the icon.

Driving the volume directly from the page (sending only the queue‑8 message) worked but was
flaky. Combined with the stock long-press mode it could freeze the player, so the patch keeps the
stock mode.

## 6. All patched sites

| Address | Stock | Patch |
|---|---|---|
| `0xd2414a` | `bl FUN_d32418` | `bl page_create` |
| `0xd2463c` | `b.w FUN_d3285c` | `b.w page_reply` |
| `0xd0915e` | `bhi.w 0xd0957c` (page‑4 app ctrl switch, ctrl > 8) | `bhi.w app_ctrl_hook`: ctrl 9 play index, 10 names, 11 artist; others → stock |
| `0xd24128` | `bl FUN_d2f154` | `bl welcome_create` (category page) |
| `0xd24624` | `b.w FUN_d2f4b4` | `b.w welcome_reply` |
| `0xd0dc6c` | `.word 0xd00fd9` (DBS callback 3) | `.word cb3_play` |
| `0xd0ec3c` | `ldrb r3,[r4,9]` | `movs r3,#1` (idle clock trigger returns early) |
| `0xd0eb10` | `push {r4,lr}` | `bx lr` (no screen‑clock page) |
| `0xd21dd0` | `mov.w r1,#0x1f00` | `movw r1,#0x7b1a` (bar blue) |
| `0xd21dfc`/`0xd21dfe` | size 12×94 | 104×20 |
| `0xd21e06`/`0xd21e0a` | align RIGHT_MID, y 10 | CENTER, 0 |
| `0xd21e18` | `bl lv_bar_set_range` | `bl volbar_style` |
| `0xd21e60`/`0xd21e62` | icon align | `bl volbar_icon` (hide) |
| 12 × `movs r0,#0x23/0x24` | volume direction | swapped |
| `0xD01C` (flash) | CRC `0xDD05` | recomputed |
| `0xda4000…` | erased | ~5 KB of code from `firmware/page.c` |

## 7. Pitfalls met along the way

- **"Unsupported Files" at autoplay:** `db_fpl.db` was never built. `FUN_d6dec0` is the missing
  step; `FUN_d6def0` only counts.
- **Wrong prototype:** `FUN_d21c1c` (page container) takes the parent screen in r0. Declaring it
  `void(void)` passed garbage, and the device hung on a half-drawn menu. Check every prototype
  against a stock call site.
- **UI task + DBS mutex:** see §4; it froze or deadlocked when a scan was running.
- **Skip storm then reboot:** sending play (cmd 0) while a song was playing made the player retry
  "next" in a loop. Stop (cmd 1) first, then play, and let the player's own status messages refresh
  the page.
- **App ignores events for a page it doesn't consider current:** a request posted from inside
  `page_create` is dropped, so re-ask from the reply handler until it is answered.
- **Battery icon** lives on `lv_layer_sys` and is white. Recolouring it on every message made it
  flicker; a dark page background avoids the problem.
- **Flashing:** write every sector that differs from the target, not a precomputed list. A sector
  that an earlier patch changed and the new one restores would otherwise be skipped.
- macOS `._*` sidecar files on the card are listed as songs and sort first.
