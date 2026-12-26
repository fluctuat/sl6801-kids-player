#!/usr/bin/env python3
"""Prepare the SD card layout the patched firmware expects.

usage: python3 build_card.py <source-dir> <output-dir> [--categories ../firmware/categories.json]

<source-dir> holds one sub-folder per category, in the order you want them on the player:

    source/
      1 Chansons/        *.mp3
      2 Comptines/       *.mp3
      3 Songs/           *.mp3

The folder name minus a leading number is the category name shown on the player (ASCII only,
about 11 characters fit). Inside a folder, files are sorted by name; prefix them yourself
("01 ...") to choose the order.

Writes <output-dir>/MUSIC/NNN Title.mp3 (one flat folder; the firmware sorts by file name, the
3-digit prefix keeps your order and is hidden on screen) and the categories.json the firmware
build needs (--categories). Copy MUSIC/ to the root of the card and delete the card's DBROOT/
folder so the player rebuilds its index. Never copy macOS "._*" files: the player lists them.
"""
import argparse
import json
import os
import re
import shutil
import sys

AUDIO = ('.mp3',)


def clean_title(name):
    t = os.path.splitext(name)[0]
    t = re.sub(r'^\s*\d+\s*[-.)]?\s*', '', t)          # drop your own ordering prefix
    for a, b in (('—', '-'), ('–', '-'), ('’', "'"), ('‘', "'"),
                 ('“', '"'), ('”', '"'), (' : ', ': ')):
        t = t.replace(a, b)
    t = re.sub(r'[\\/:*?"<>|]', '', t).strip()
    return t or 'Track'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('source')
    ap.add_argument('output')
    ap.add_argument('--categories', default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                         '..', 'firmware', 'categories.json'))
    a = ap.parse_args()

    dirs = sorted(d for d in os.listdir(a.source)
                  if os.path.isdir(os.path.join(a.source, d)) and not d.startswith('.'))
    if not 1 <= len(dirs) <= 5:
        sys.exit('need 1 to 5 category folders, found %d' % len(dirs))
    music = os.path.join(a.output, 'MUSIC')
    if os.path.exists(music) and os.listdir(music):
        sys.exit('%s is not empty' % music)

    plan, total = [], 0
    for d in dirs:
        files = sorted(f for f in os.listdir(os.path.join(a.source, d))
                       if f.lower().endswith(AUDIO) and not f.startswith('.'))
        if not files:
            sys.exit('category folder %r has no mp3 files' % d)
        name = re.sub(r'^\s*\d+\s*[-.)]?\s*', '', d).strip()
        if not name:
            sys.exit('category folder %r has an empty category name after stripping leading numbers' % d)
        if not all(32 <= ord(c) < 127 for c in name):
            sys.exit('category name %r must be ASCII (the 18 px font has no accents)' % name)
        total += len(files)
        if total > 999:
            sys.exit('too many tracks (%d): 3-digit prefix supports at most 999 tracks' % total)
        plan.append((d, name, files))

    os.makedirs(music, exist_ok=True)
    cats, n = [], 0
    for d, name, files in plan:
        for f in files:
            n += 1
            dst = os.path.join(music, '%03d %s.mp3' % (n, clean_title(f)))
            shutil.copyfile(os.path.join(a.source, d, f), dst)
        cats.append({'name': name, 'count': len(files)})
        print('%-14s %3d tracks (%03d-%03d)' % (name, len(files), n - len(files) + 1, n))

    with open(a.categories, 'w') as fp:
        json.dump({'categories': cats}, fp, indent=2, ensure_ascii=True)
    print('%d tracks in %s; wrote %s' % (n, music, os.path.normpath(a.categories)))


if __name__ == '__main__':
    main()
