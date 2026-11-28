#!/usr/bin/env python3
"""Build the Xenoblade theme's scene, art, font, sounds and music from your own copies of the game and the wallpaper.
None of the output is part of this repository (git ignores it): the game is Nintendo / Monolith Soft's work and the
scene is Aqryllic's Blender remake of its title screen. Private use on your own TV only.

  python make_assets.py --nsz <Xenoblade Chronicles DE .nsz or .nsp> --keys <prod.keys> --wallpaper <folder or .mp4>

  nsz        Xenoblade Chronicles: Definitive Edition (0100FF500E34A000), base game v0, dumped from your own copy.
             An .nsz is decompressed once to an .nsp in --cache (about 14 GB; --clean deletes it afterwards).
  keys       prod.keys from your own Switch (an emulator's keys folder works).
  wallpaper  Wallpaper Engine workshop item 3635785838, "Xenoblade Chronicles Title Screen Loop [Blender 3D Remake]"
             by Aqryllic: steamapps/workshop/content/431960/3635785838 (subscribe to it in Wallpaper Engine).

Needs: pip install nsz numpy pillow; ffmpeg on PATH; vgmstream-cli (VGMSTREAM=path, or on PATH).
Writes next to this file:
  scene.mp4 / scene-720.mp4   the wallpaper: its whole 10-minute loop (it ends where it starts), 1920x1080 HEVC, and a
                              1280x720 H.264 copy for browsers / as a fallback. The TV draws the launcher at 1080p, so a
                              4K scene (--4k) is scaled down anyway and made ~10% of frames stutter while moving
                              through the apps; 1080p doesn't.
  title.webm                  the game's own title movie (the X, the feathers, the logo) with its sound
  logo.png, logo-glow.png, press.png, copy.png, flare-*.png   the title screen's textures (mnu001)
  bar-on.png, bar-off.png, bar-lines.png, btn-*.png   the menus' pills and the A / B / D-pad icons
  font.png, font.json         the game's menu font (standard.wifnt), Latin glyphs, as a white alpha atlas
  music.ogg                   the title music;  sfx-*.ogg   the menu sounds
"""
import argparse, contextlib, io, json, os, re, shutil, struct, subprocess, sys, tempfile, wave, zlib

import numpy as np
from PIL import Image

OUT = os.path.dirname(os.path.abspath(__file__))
TITLE_ID = '0100FF500E34A000'
# Sounds, by Wwise media id. The menu sounds sit on the game's "system" bus in SE.bnk; the game names its UI events
# (SE_UI_MAIN_MENU_CUR, SE_UI_MAIN_MENU_OK, SE_UI_CANCEL1, SE_UI_CHANGE_PAGE, SE_UI_PRESS_ANY_KEY) but stores them
# only as hashes, so these are the system-bus clips most of those events share. Swap ids here to change a sound.
# 'open' (the Back menu) and 'start' (title screen -> apps) are the user's own picks, by ear, from the smoothest
# system-bus clips (the first guesses, 612130305 and 399302958, sounded too rough); 'back' (closing the menu) was
# rough too (574361900) and is now a warm tonal clip to pair with 'open'.
SFX = {'move': 186621660, 'ok': 612130305, 'back': 167311146, 'page': 229174251, 'open': 587255060,
       'start': 48905297}
# The title music: the one event in BGM.pck's bank that is not in the game's bgmlist table (areas, fields, battles,
# events, jingles), a 3:40 stream.
MUSIC = 736092253


# ---------- the game's files: NSZ -> NSP -> program NCA -> RomFS ----------
def open_romfs(nsp_path, keys):
    from nsz.nut import Keys
    from nsz.Fs import Nsp, Nca, Rom
    with contextlib.redirect_stdout(io.StringIO()):   # nsz prints every file it opens
        Keys.load(keys)
        nsp = Nsp.Nsp(nsp_path, 'rb')
        program = max((f for f in nsp if isinstance(f, Nca.Nca)), key=lambda f: f.size)
        rom = next(fs for fs in program if isinstance(fs, Rom.Rom))
    base = rom.ivfc.levels[-1].offset                     # the RomFS itself is the IVFC tree's last level

    def rd(off, n):
        rom.seek(base + off); return rom.read(n)
    hdr = struct.unpack('<10Q', rd(0, 80))
    assert hdr[0] == 80, 'not a RomFS'
    dmeta, fmeta, data = rd(hdr[3], hdr[4]), rd(hdr[7], hdr[8]), hdr[9]
    dirs = {}

    def dname(off):
        if off not in dirs:
            parent, _, _, _, _, n = struct.unpack_from('<6I', dmeta, off)
            name = dmeta[off + 24:off + 24 + n].decode()
            dirs[off] = name if off == 0 else (dname(parent) + '/' + name).lstrip('/')
        return dirs[off]
    files, off = {}, 0
    while off < len(fmeta):
        parent, _, doff, size, _, n = struct.unpack_from('<IIQQII', fmeta, off)
        files[(dname(parent) + '/' + fmeta[off + 32:off + 32 + n].decode()).lstrip('/')] = (data + doff, size)
        off += 32 + ((n + 3) & ~3)

    def read(path, start=0, size=None):
        o, n = files[path]
        return rd(o + start, n - start if size is None else size)
    return files, read


def unxbc1(d):
    return zlib.decompress(d[0x30:]) if d[:4] == b'xbc1' else d


# ---------- textures: LBIM (Tegra block-linear, BCn) ----------
FORMATS = {1: ('L', 1, 0), 37: ('RGBA', 4, 0), 66: ('bcn', 8, 1), 68: ('bcn', 16, 3), 77: ('bcn', 16, 7)}


def deswizzle(data, wb, hb, bpp):
    rowb = wb * bpp
    hh = hb + hb // 2                                       # tegra_swizzle's block height for mip 0
    bh = 16 if hh >= 128 else 8 if hh >= 64 else 4 if hh >= 32 else 2 if hh >= 16 else 1
    wg = -(-rowb // 64)
    y, x = np.mgrid[0:hb, 0:rowb]
    addr = ((y // (8 * bh)) * 512 * bh * wg + (x // 64) * 512 * bh + ((y % (8 * bh)) // 8) * 512
            + ((x % 64) // 32) * 256 + ((y % 8) // 2) * 64 + ((x % 32) // 16) * 32 + (y % 2) * 16 + (x % 16))
    src = np.frombuffer(data, np.uint8)
    if len(src) <= addr.max():
        src = np.pad(src, (0, addr.max() + 1 - len(src)))
    return src[addr].tobytes()


def lbim(d):
    size, _, w, h, _, _, fmt, _, _, magic = struct.unpack('<9I4s', d[-40:])
    assert magic == b'LBIM'
    kind, bpp, n = FORMATS[fmt]
    blk = 4 if kind == 'bcn' else 1
    wb, hb = -(-w // blk), -(-h // blk)
    lin = deswizzle(d, wb, hb, bpp)
    if kind == 'bcn':
        return Image.frombytes('RGBA', (wb * 4, hb * 4), lin, 'bcn', n).crop((0, 0, w, h))
    return Image.frombytes(kind, (w, h), lin)


def textures(d):
    """every texture in a .wilay layout, in file order"""
    d, out, i = unxbc1(d), [], None
    i = d.find(b'LBIM')
    while i >= 0:
        size = struct.unpack_from('<I', d, i - 36)[0]
        out.append(lbim(d[i + 4 - size:i + 4]))
        i = d.find(b'LBIM', i + 4)
    return out


# ---------- the menu font: LAFT, a distance-field glyph atlas ----------
def font(d):
    u = unxbc1(d)
    assert u[:4] == b'LAFT'
    _, _, goff, gcount = struct.unpack_from('<4I', u, 4)
    toff = struct.unpack_from('<I', u, 0x24)[0]
    aw, ah, _, _, cols, rows = struct.unpack_from('<6I', u, struct.unpack_from('<I', u, 0x2C)[0])
    glyphs = [struct.unpack_from('<HBB', u, goff + 4 * i) for i in range(gcount)]
    atlas = lbim(u[toff:])
    cw, ch = aw / cols, ah / rows
    latin = [i for i, (c, _, _) in enumerate(glyphs) if c < 0x2200]   # Latin, accents, punctuation (… and dashes), arrows
    nrows = max(latin) // cols + 1
    sdf = atlas.crop((0, 0, aw, round(nrows * ch)))
    # The glyph edge is the field's middle (128); scale the field up 2x before cutting it, so edges stay smooth.
    big = np.asarray(sdf.resize((sdf.width * 2, sdf.height * 2), Image.BICUBIC)).astype(np.float32)
    alpha = np.clip((big - 118) / 16, 0, 1)
    img = Image.new('RGBA', (sdf.width * 2, sdf.height * 2), (255, 255, 255, 0))
    img.putalpha(Image.fromarray((alpha * 255).astype(np.uint8)))
    # Glyphs sit roughly centred in their cells, so set them by their ink: each entry is [cell, ink left, ink right]
    # in the 2x atlas's pixels, and the page spaces glyphs ink to ink (plus a small gap; the space gets ~0.3 em).
    # Capitals stand 11..31 px down the cell: baseline 31.5, about a 30 px em.
    a2, cw2, ch2 = alpha > .35, cw * 2, ch * 2
    entries = {}
    for i in latin:
        x0, y0 = round((i % cols) * cw2), round((i // cols) * ch2)
        cols_on = np.nonzero(a2[y0:y0 + int(ch2), x0:x0 + int(cw2)].any(0))[0]
        l, r = (int(cols_on[0]), int(cols_on[-1]) + 1) if len(cols_on) else (0, 0)
        entries[str(glyphs[i][0])] = [i, l, r]
    meta = {'cell': [cw2, ch2], 'cols': cols, 'baseline': 31.5 * 2, 'size': 30 * 2, 'glyphs': entries}
    return img, meta


# ---------- sound: Wwise packages and banks ----------
def akpk(head):
    assert head[:4] == b'AKPK'
    _, lang, banks, streams, _ = struct.unpack_from('<5I', head, 8)

    def table(off):
        n, p, out = struct.unpack_from('<I', head, off)[0], off + 4, {}
        for _ in range(n):
            fid, block, size, start, _ = struct.unpack_from('<5I', head, p); p += 20
            out[fid] = (start * (block or 1), size)
        return out
    return table(28 + lang), table(28 + lang + banks)


def bank_media(b):
    """{media id: bytes} for the sounds a soundbank carries inside it"""
    p, chunks = 0, {}
    while p + 8 <= len(b):
        n = struct.unpack_from('<I', b, p + 4)[0]; chunks[b[p:p + 4]] = (p + 8, n); p += 8 + n
    o, n = chunks[b'DIDX']; data = chunks[b'DATA'][0]
    out = {}
    for i in range(0, n, 12):
        wid, off, size = struct.unpack_from('<3I', b, o + i)
        out[wid] = (data + off, size)
    return out


def tool(name, env):
    p = os.environ.get(env) or shutil.which(name)
    if not p:
        sys.exit(f'{name} not found: put it on PATH or set {env}=')
    return p


def to_ogg(wem, dst, vgm, ffmpeg, quality=6):
    with tempfile.TemporaryDirectory() as t:
        src, wav = os.path.join(t, 'a.wem'), os.path.join(t, 'a.wav')
        open(src, 'wb').write(wem)
        subprocess.run([vgm, '-o', wav, src], check=True, stdout=subprocess.DEVNULL)
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', wav, '-c:a', 'libvorbis', '-q:a', str(quality), dst],
                       check=True)


# ---------- the scene ----------
def scene(wallpaper, ffmpeg, force, uhd):
    if os.path.isdir(wallpaper):
        meta = json.load(open(os.path.join(wallpaper, 'project.json'), encoding='utf-8'))
        wallpaper = os.path.join(wallpaper, meta['file'])
    out, out720 = os.path.join(OUT, 'scene.mp4'), os.path.join(OUT, 'scene-720.mp4')
    w, h = (3840, 2160) if uhd else (1920, 1080)
    have = None
    if os.path.exists(out):   # re-encode when the existing scene is the other size
        probe = subprocess.run([shutil.which('ffprobe') or 'ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                '-show_entries', 'stream=height', '-of', 'csv=p=0', out], capture_output=True, text=True)
        have = probe.stdout.strip()
    gpu = subprocess.run([ffmpeg, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
    if force or have != str(h):
        print(f'scene.mp4: {w}x{h} HEVC (takes a few minutes)')
        enc = (['-c:v', 'hevc_nvenc', '-preset', 'p7', '-tune', 'hq', '-rc', 'vbr', '-cq', '25' if not uhd else '27',
                '-b:v', '0', '-maxrate', '20M', '-bufsize', '40M'] if 'hevc_nvenc' in gpu else
               ['-c:v', 'libx265', '-preset', 'medium', '-crf', '22'])
        subprocess.run([ffmpeg, '-v', 'error', '-stats', '-y', '-i', wallpaper, '-an',
                        '-vf', f'scale={w}:{h}:flags=lanczos,format=yuv420p', *enc, '-tag:v', 'hvc1',
                        '-g', '60', '-movflags', '+faststart', out], check=True)
    if force or not os.path.exists(out720):
        print('scene-720.mp4: 1280x720 H.264')
        subprocess.run([ffmpeg, '-v', 'error', '-stats', '-y', '-i', wallpaper, '-an',
                        '-vf', 'scale=1280:720:flags=lanczos,format=yuv420p', '-c:v', 'libx264', '-preset', 'slow',
                        '-crf', '24', '-g', '60', '-movflags', '+faststart', out720], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--nsz', required=True)
    ap.add_argument('--keys', required=True)
    ap.add_argument('--wallpaper', required=True)
    ap.add_argument('--cache', default=os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(),
                                                    'xenoblade-theme-cache'))
    ap.add_argument('--clean', action='store_true', help='delete the decompressed .nsp when done')
    ap.add_argument('--force-scene', action='store_true', help='re-encode the scene videos')
    ap.add_argument('--4k', dest='uhd', action='store_true', help='encode the scene at 3840x2160 instead of 1920x1080')
    a = ap.parse_args()
    ffmpeg, vgm = tool('ffmpeg', 'FFMPEG'), tool('vgmstream-cli', 'VGMSTREAM')

    nsp = a.nsz
    if nsp.lower().endswith('.nsz'):
        os.makedirs(a.cache, exist_ok=True)
        nsp = os.path.join(a.cache, os.path.basename(a.nsz)[:-4] + '.nsp')
        if not os.path.exists(nsp):
            print('decompressing the NSZ (about 14 GB, a few minutes)')
            subprocess.run([sys.executable, '-m', 'nsz', '--keys', a.keys, '-D', '-o', a.cache, a.nsz], check=True,
                           stdout=subprocess.DEVNULL)
    if TITLE_ID.lower() not in os.path.basename(nsp).lower():
        print(f'note: expected {TITLE_ID} (Xenoblade Chronicles: Definitive Edition) in the file name')
    files, read = open_romfs(nsp, a.keys)
    save = lambda im, name: im.save(os.path.join(OUT, name + '.png'), optimize=True)

    # the title screen (mnu001): the logo and its glow, "Press Any Button", the copyright line, the light flares
    t = textures(read('menu/image/mnu001_cont02_en.wilay'))
    save(t[0], 'logo'); save(t[1], 'logo-glow')
    t = textures(read('menu/image/mnu001_cont01.wilay'))
    names = {1: 'copy', 16: 'press', 12: 'flare-blue', 5: 'flare-orange', 6: 'flare-white', 14: 'line'}
    for i, n in names.items():
        save(t[i], n)
    # the menus: the pause menu's pills (green with circuitry when chosen, dark otherwise)
    t = textures(read('menu/image/common_window_menu2.wilay'))
    save(t[0], 'bar-on'); save(t[6], 'bar-off'); save(t[3], 'bar-lines')
    # the button icons, cut out one by one: each sits in a 60 px box at 64k-14 (the sheet's first column is cut off at
    # its left edge, so B gets its missing rim from A, whose ring is the same)
    sheet = textures(read('menu/image/button.wilay'))[0]
    icon = lambda col, row: sheet.crop((64 * col - 14, 64 * row, 64 * col + 46, 64 * row + 64))
    b = icon(0, 1); b.paste(icon(7, 0).crop((0, 0, 15, 64)), (0, 0))
    for name, im in [('a', icon(7, 0)), ('b', b), ('lr', icon(4, 3)), ('pad', icon(5, 3))]:
        save(im, 'btn-' + name)
    # the item menu's parchment, for the grid view
    t = textures(read('menu/image/mnu041_cont01.wilay'))
    save(t[20], 'parchment'); save(t[19], 'ornament')
    print('textures done')

    img, meta = font(read('menu/font/standard.wifnt'))
    img.save(os.path.join(OUT, 'font.png'), optimize=True)
    json.dump(meta, open(os.path.join(OUT, 'font.json'), 'w'), separators=(',', ':'))
    print('font done:', len(meta['glyphs']), 'glyphs')

    open(os.path.join(OUT, 'title.webm'), 'wb').write(read('movie/vs00title_en.webm'))

    se = read('sound/SE.bnk'); media = bank_media(se)
    for name, wid in SFX.items():
        o, n = media[wid]
        to_ogg(se[o:o + n], os.path.join(OUT, f'sfx-{name}.ogg'), vgm, ffmpeg)
    head = read('sound/BGM.pck', 0, 8); head += read('sound/BGM.pck', 8, struct.unpack_from('<I', head, 4)[0])
    _, streams = akpk(head)
    o, n = streams[MUSIC]
    to_ogg(read('sound/BGM.pck', o, n), os.path.join(OUT, 'music.ogg'), vgm, ffmpeg, quality=5)
    print('sounds done')

    scene(a.wallpaper, ffmpeg, a.force_scene, a.uhd)
    if a.clean and nsp != a.nsz:
        os.remove(nsp)
    print('done:', OUT)


if __name__ == '__main__':
    main()
