#!/usr/bin/env python3
"""Build the Xenoblade 2 theme's scenes, art, font, sounds and music from your own copies of the game and the
wallpapers. None of the output is part of this repository (git ignores it): the game is Nintendo / Monolith Soft's work
and the scenes are a Workshop author's HUD-free emulator captures of its title screens. Private use on your own TV only.

  python make_assets.py --nsz <XC2 base .nsz/.nsp> [--update <XC2 update .nsz/.nsp>] --keys <prod.keys>
                        --workshop <steamapps/workshop/content/431960>

  nsz        Xenoblade Chronicles 2 (0100E95004038000), base game v0, dumped from your own copy.
  update     its update (0100E95004038800, v983040 = 2.0.2 here). Optional: the update is overlaid on the base game
             (it ships as a BKTR patch, so both are needed) and its files win.
             An .nsz is decompressed once to an .nsp in --cache (about 13 GB; --clean deletes it afterwards).
  keys       prod.keys from your own Switch (an emulator's keys folder works).
  workshop   Wallpaper Engine's workshop folder. The theme's gallery is the game's title screen as it changes through
             the story, one Workshop item per chapter (see SCENES; subscribe to them in Wallpaper Engine). Missing items
             are skipped, so the gallery holds whatever you have.

Needs: pip install nsz numpy pillow; ffmpeg on PATH; vgmstream-cli (VGMSTREAM=path, or on PATH).
Writes next to this file:
  scene-<key>.mp4 / scene-<key>-720.mp4   each title screen, 1920x1080 HEVC (the launcher draws at 1080p; 4K made the
                              TV drop frames) and a 1280x720 H.264 copy for browsers / as a fallback;  scenes.json
                              (--rife <rife-ncnn-vulkan folder> doubles them to 60 fps with RIFE v4.6 on the GPU)
  logo.png, logo-b.png        the title logo (US) and its black-rimmed version;  keyart.jpg  the title key art
  cursor.png, btn-*.png       the title cursor's light streak and the A / B / D-pad icons
  font.png, font.json         the game's menu font (standard.wifnt), Latin glyphs, as a white alpha atlas
  music.ogg                   the title music;  sfx-*.ogg   the menu sounds
  audition/                   every clip of the game's common UI sound bank, to pick the menu sounds by ear
"""
import argparse, bisect, contextlib, io, json, os, shutil, struct, subprocess, sys, tempfile, zlib

import numpy as np
from PIL import Image

OUT = os.path.dirname(os.path.abspath(__file__))
TITLE_ID = '0100E95004038000'
# The menu sounds: clips of the common UI bank (/sound/se/common.xsp, "commonNNN"). The game refers to them only by
# number (MNU_SoundSe), so they were chosen by ear from audition/; swap numbers here to change a sound.
SFX = {'move': 2, 'ok': 1, 'back': 3, 'page': 5, 'start': 10}
# The title music, "Where We Used To Be": stream/bgm/m02 (RSC_BgmList row 1, 3:09.6 like the soundtrack's track).
MUSIC = 'stream/bgm/m02.nop'
# The gallery, in story order: (key, label, Workshop item id). The title screen changes as each chapter is cleared.
SCENES = [('prologue', 'Prologue', 2956630202), ('ch01', 'Chapter 1', 2956638151), ('ch02', 'Chapter 2', 2942963527),
          ('ch03', 'Chapter 3', 2956697997), ('ch04', 'Chapter 4', 2956647937), ('ch05', 'Chapter 5', 2942968448),
          ('ch06', 'Chapter 6', 2956653792), ('ch07', 'Chapter 7', 2956705404), ('ch08', 'Chapter 8', 2956666286),
          ('ch09', 'Chapter 9', 2956672766), ('ch10', 'Chapter 10', 2956678916), ('post', 'After the Story', 2956684483),
          ('post-norex', 'After the Story II', 2956691279), ('post-nia', 'After the Story III', 2943211751)]


# ---------- the game's files: NSZ -> NSP -> program NCA -> RomFS (with the update's BKTR patch on top) ----------
def _program(nsp_path):
    from nsz.Fs import Nsp, Nca, Rom
    nsp = Nsp.Nsp(nsp_path, 'rb')
    nca = max((f for f in nsp if isinstance(f, Nca.Nca)), key=lambda f: f.size)
    for i, fs in enumerate(nca.sectionFilesystems):
        if isinstance(fs, Rom.Rom):
            return nca, i, fs
    sys.exit(f'no RomFS in {nsp_path}')


def _bucket_tree(t, esize, fmt):
    out, end = [], 0
    for b in range(struct.unpack_from('<I', t, 4)[0]):
        p = 0x4000 * (b + 1)
        _, n, end = struct.unpack_from('<IIQ', t, p)
        out += [struct.unpack_from(fmt, t, p + 16 + esize * i) for i in range(n)]
    return out, end


def section_reader(base_path, update_path, keys):
    """read(offset, size) over the program's RomFS section, and where the RomFS starts in it"""
    from nsz.nut import Keys
    with contextlib.redirect_stdout(io.StringIO()):   # nsz prints every file it opens
        Keys.load(keys)
        _, _, brom = _program(base_path)
        if not update_path:
            def read(o, n):
                brom.seek(o); return brom.read(n)
            return read, brom.ivfc.levels[-1].offset
        pnca, pi, prom = _program(update_path)
        key = pnca.sections[pi].cryptoKey
        pnca.header.seek(0x400 + 0x200 * pi); fsh = pnca.header.read(0x200)
    from Crypto.Cipher import AES
    # The patch section is AES-CTR-EX: the counter's upper half is the section's, with a per-subsection generation.
    upper = bytearray(fsh[0x140:0x148][::-1])
    raw = open(update_path, 'rb')
    sec_rel = pnca.header.sectionTables[pi].offset
    sec_abs = pnca.offset + sec_rel

    def dec(pos, n, gen):
        a = pos & ~0xF; pre = pos - a
        raw.seek(sec_abs + a); data = raw.read((pre + n + 15) & ~0xF)
        u = bytearray(upper); u[4:8] = struct.pack('>I', gen)
        c = AES.new(key, AES.MODE_CTR, nonce=b'', initial_value=bytes(u) + ((sec_rel + a) >> 4).to_bytes(8, 'big'))
        return c.decrypt(data)[pre:pre + n]
    hgen = struct.unpack('>I', upper[4:8])[0]
    r_off, r_size = struct.unpack_from('<QQ', fsh, 0x100)
    s_off, s_size = struct.unpack_from('<QQ', fsh, 0x120)
    reloc, vend = _bucket_tree(dec(r_off, r_size, hgen), 0x14, '<QQI')   # virtual -> base or patch offset
    subs, send = _bucket_tree(dec(s_off, s_size, hgen), 0x10, '<QII')    # patch offset -> counter generation
    rv, sv = [e[0] for e in reloc], [e[0] for e in subs]

    def read_patch(p, n):
        out = b''
        while n:
            i = bisect.bisect_right(sv, p) - 1
            end = subs[i + 1][0] if i + 1 < len(subs) else send
            k = min(n, end - p) if p < end else n
            out += dec(p, k, subs[i][2] if p < end else hgen); p += k; n -= k
        return out

    def read(v, n):
        out = b''
        while n:
            i = bisect.bisect_right(rv, v) - 1
            vstart, phys, is_patch = reloc[i]
            end = reloc[i + 1][0] if i + 1 < len(reloc) else vend
            k = min(n, end - v); p = phys + v - vstart
            if is_patch:
                out += read_patch(p, k)
            else:
                brom.seek(p); out += brom.read(k)
            v += k; n -= k
        return out
    return read, prom.ivfc.levels[-1].offset


def open_romfs(base_path, update_path, keys):
    rd0, base = section_reader(base_path, update_path, keys)
    rd = lambda off, n: rd0(base + off, n)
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


# ---------- bf2.arh / bf2.ard: the packed archive most of XC2's data lives in ----------
def archive(read):
    """{path: bytes-reader} for the files in bf2.ard, from bf2.arh's path trie"""
    a = bytearray(read('bf2.arh'))
    assert a[:4] == b'arh1'
    slen, nodes, soff, _, poff, _, foff, fcount, key = struct.unpack_from('<9I', a, 4)
    # the string and path tables are XORed with the header's key
    end = poff + nodes * 8
    x = np.frombuffer(bytes(a[soff:end - (end - soff) % 4]), '<u4') ^ np.uint32(key ^ 0xF3F35353)
    a[soff:soff + x.nbytes] = x.tobytes()
    strings, pt = bytes(a[soff:soff + slen]), np.frombuffer(bytes(a[poff:end]), '<i4').reshape(-1, 2)
    # a double-array trie: node j is a child of i on byte c when j == next(i) ^ c and prev(j) == i; a negative next
    # points into the string table at the rest of the path, followed by the file's index
    paths, stack = {}, [(0, b'')]
    while stack:
        i, pre = stack.pop()
        for c in range(1, 256):
            j = int(pt[i][0]) ^ c
            if 0 <= j < len(pt) and j != i and pt[j][1] == i:
                if pt[j][0] < 0:
                    o = -int(pt[j][0]); e = strings.index(b'\0', o)
                    paths[(pre + bytes([c]) + strings[o:e]).decode('latin1')] = struct.unpack_from('<I', strings, e + 1)[0]
                else:
                    stack.append((j, pre + bytes([c])))

    def get(path):
        off, csize, dsize, _, _ = struct.unpack_from('<QIIII', a, foff + 24 * paths[path])
        return unxbc1(read('bf2.ard', off, csize + (0x30 if dsize else 0)))
    return get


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


def lbim(d, surface=False):
    """the texture at the end of d; surface=True decodes the whole padded surface (for atlases laid out past h)"""
    size, _, w, h, _, _, fmt, _, _, magic = struct.unpack('<9I4s', d[-40:])
    assert magic == b'LBIM'
    kind, bpp, n = FORMATS[fmt]
    blk = 4 if kind == 'bcn' else 1
    wb, hb = -(-w // blk), -(-h // blk)
    if surface:
        hb = (len(d) - 40) // (-(-wb * bpp // 64) * 64)  # every row the data holds
        hb -= hb % 8
    lin = deswizzle(d, wb, hb, bpp)
    if kind == 'bcn':
        im = Image.frombytes('RGBA', (wb * 4, hb * 4), lin, 'bcn', n)
        return im if surface else im.crop((0, 0, w, h))
    return Image.frombytes(kind, (w, hb if surface else h), lin)


def textures(d, surface=False):
    """every texture in a .wilay layout, in file order"""
    d, out = unxbc1(d), []
    i = d.find(b'LBIM')
    while i >= 0:
        size = struct.unpack_from('<I', d, i - 36)[0]
        out.append(lbim(d[i + 4 - size:i + 4], surface))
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
    latin = [i for i, (c, _, _) in enumerate(glyphs) if c < 0x2200]   # Latin, accents, punctuation, arrows
    sdf = atlas.crop((0, 0, aw, round((max(latin) // cols + 1) * ch)))
    # The glyph edge is the field's middle; scale the field up 2x before cutting it, so edges stay smooth.
    big = np.asarray(sdf.resize((sdf.width * 2, sdf.height * 2), Image.BICUBIC)).astype(np.float32)
    alpha = np.clip((big - 118) / 16, 0, 1)
    img = Image.new('RGBA', (sdf.width * 2, sdf.height * 2), (255, 255, 255, 0))
    img.putalpha(Image.fromarray((alpha * 255).astype(np.uint8)))
    # each entry is [cell, ink left, ink right] in the 2x atlas's pixels; the page spaces glyphs ink to ink
    a2, cw2, ch2 = alpha > .35, cw * 2, ch * 2
    entries, cell = {}, lambda i: (round((i % cols) * cw2), round((i // cols) * ch2))
    for i in latin:
        x0, y0 = cell(i)
        on = np.nonzero(a2[y0:y0 + int(ch2), x0:x0 + int(cw2)].any(0))[0]
        entries[str(glyphs[i][0])] = [i, int(on[0]), int(on[-1]) + 1] if len(on) else [i, 0, 0]
    # the em, from the capital H's height (capitals are about 0.68 em, as in the XC1 font)
    x0, y0 = cell(entries[str(ord('H'))][0])
    ys = np.nonzero(a2[y0:y0 + int(ch2), x0:x0 + int(cw2)].any(1))[0]
    meta = {'cell': [cw2, ch2], 'cols': cols, 'baseline': float(ys[-1] + 1), 'size': round((ys[-1] + 1 - ys[0]) / .68, 1),
            'glyphs': entries}
    return img, meta


# ---------- sound: SAR1 banks of 'sadf' DSP-ADPCM clips, and Nintendo Opus streams ----------
def sar1(d):
    assert d[:4] == b'1RAS'
    n, table = struct.unpack_from('<II', d, 0x0C)
    out = {}
    for i in range(n):
        o, s, _ = struct.unpack_from('<3I', d, table + 0x60 * i)
        out[d[table + 0x60 * i + 12:table + 0x60 * i + 0x30].split(b'\0')[0].decode()] = d[o:o + s]
    return out


def sadf_to_dsp(d):
    """a 'sadf' clip as a standard Nintendo .dsp file vgmstream can read (mono DSP-ADPCM)"""
    assert d[:4] == b'sadf' and d[8:12] == b'dpcm'
    ch, _, size, rate, nsamp, _, lend, _ = struct.unpack_from('<8I', d, 0x18)
    assert ch == 1, 'only mono clips'
    data = d[0x100:0x100 + size]
    hdr = struct.pack('>IIIHHIII16hhhhhhhh', nsamp, size * 2, rate, 0, 0, 2, max(lend, 2), 2,
                      *struct.unpack_from('<16h', d, 0x80), 0, data[0], 0, 0, 0, 0, 0)
    return hdr.ljust(0x60, b'\0') + data


def tool(name, env):
    p = os.environ.get(env) or shutil.which(name)
    if not p:
        sys.exit(f'{name} not found: put it on PATH or set {env}=')
    return p


def to_ogg(src_bytes, ext, dst, vgm, ffmpeg, quality=6):
    with tempfile.TemporaryDirectory() as t:
        src, wav = os.path.join(t, 'a.' + ext), os.path.join(t, 'a.wav')
        open(src, 'wb').write(src_bytes)
        subprocess.run([vgm, '-o', wav, src], check=True, stdout=subprocess.DEVNULL)
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', wav, '-c:a', 'libvorbis', '-q:a', str(quality), dst],
                       check=True)


# ---------- the gallery ----------
def interpolate(src, rife, ffmpeg, tmp):
    """src at twice its frame rate, via rife-ncnn-vulkan (RIFE v4.6, on the GPU): returns a frame-pattern input"""
    fin, fout = os.path.join(tmp, 'in'), os.path.join(tmp, 'out')
    os.makedirs(fin); os.makedirs(fout)
    subprocess.run([ffmpeg, '-v', 'error', '-i', src, '-vsync', '0', '-q:v', '1', os.path.join(fin, '%08d.jpg')], check=True)
    exe = os.path.join(rife, 'rife-ncnn-vulkan.exe' if os.name == 'nt' else 'rife-ncnn-vulkan')
    subprocess.run([exe, '-i', fin, '-o', fout, '-m', os.path.join(rife, 'rife-v4.6'), '-f', '%08d.png', '-j', '2:4:4'],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.rmtree(fin)
    return ['-framerate', '60', '-i', os.path.join(fout, '%08d.png')]


def scenes(workshop, ffmpeg, force, rife=None):
    gpu = 'hevc_nvenc' in subprocess.run([ffmpeg, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
    have = []
    for key, label, wid in SCENES:
        folder = os.path.join(workshop, str(wid))
        try:
            src = os.path.join(folder, json.load(open(os.path.join(folder, 'project.json'), encoding='utf-8'))['file'])
        except (OSError, KeyError, ValueError):
            print(f'  {label}: Workshop item {wid} not downloaded, skipped'); continue
        out, out720 = os.path.join(OUT, f'scene-{key}.mp4'), os.path.join(OUT, f'scene-{key}-720.mp4')
        if force or not os.path.exists(out) or not os.path.exists(out720):
            print(f'  {label}: scene-{key}.mp4' + (' (60 fps)' if rife else ''))
            with tempfile.TemporaryDirectory(dir=os.environ.get('LOCALAPPDATA')) as tmp:
                inp = interpolate(src, rife, ffmpeg, tmp) if rife else ['-i', src]
                enc = (['-c:v', 'hevc_nvenc', '-preset', 'p7', '-tune', 'hq', '-rc', 'vbr', '-cq', '23', '-b:v', '0',
                        '-maxrate', '16M', '-bufsize', '32M'] if gpu else ['-c:v', 'libx265', '-preset', 'medium', '-crf', '21'])
                subprocess.run([ffmpeg, '-v', 'error', '-y', *inp, '-an', '-vf',
                                'scale=1920:1080:flags=lanczos,format=yuv420p', *enc, '-tag:v', 'hvc1', '-g', '120',
                                '-movflags', '+faststart', out], check=True)
                subprocess.run([ffmpeg, '-v', 'error', '-y', *inp, '-an', '-vf',
                                'scale=1280:720:flags=lanczos,format=yuv420p', '-c:v', 'libx264', '-preset', 'slow',
                                '-crf', '23', '-g', '120', '-movflags', '+faststart', out720], check=True)
        have.append({'key': key, 'label': label})
    json.dump(have, open(os.path.join(OUT, 'scenes.json'), 'w'), indent=1)
    print(f'scenes done: {len(have)} of {len(SCENES)}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--nsz', required=True)
    ap.add_argument('--update')
    ap.add_argument('--keys', required=True)
    ap.add_argument('--workshop', required=True)
    ap.add_argument('--cache', default=os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(),
                                                    'xenoblade2-theme-cache'))
    ap.add_argument('--clean', action='store_true', help='delete the decompressed .nsp files when done')
    ap.add_argument('--force-scenes', action='store_true', help='re-encode the scene videos')
    ap.add_argument('--scenes-only', action='store_true', help='only (re)build the gallery videos')
    ap.add_argument('--rife', help='rife-ncnn-vulkan folder: interpolate the scenes to 60 fps on the GPU '
                    '(use with --force-scenes to redo ones already built)')
    a = ap.parse_args()
    ffmpeg, vgm = tool('ffmpeg', 'FFMPEG'), tool('vgmstream-cli', 'VGMSTREAM')
    if a.scenes_only:
        return scenes(a.workshop, ffmpeg, a.force_scenes, a.rife)

    made = []

    def nsp_of(path):
        if not path or not path.lower().endswith('.nsz'):
            return path
        os.makedirs(a.cache, exist_ok=True)
        out = os.path.join(a.cache, os.path.basename(path)[:-4] + '.nsp')
        if not os.path.exists(out):
            print('decompressing', os.path.basename(path))
            nsz = shutil.which('nsz', path=os.path.dirname(sys.executable)) or shutil.which('nsz') or 'nsz'
            subprocess.run([nsz, '--keys', a.keys, '-D', '-o', a.cache, path], check=True, stdout=subprocess.DEVNULL)
            made.append(out)
        return out
    base, update = nsp_of(a.nsz), nsp_of(a.update)
    if TITLE_ID.lower() not in os.path.basename(base).lower():
        print(f'note: expected {TITLE_ID} (Xenoblade Chronicles 2) in the file name')
    files, read = open_romfs(base, update, a.keys)
    get = archive(read)
    save = lambda im, name: im.save(os.path.join(OUT, name + '.png'), optimize=True)

    # the title screen (mnu001): the logo, its black-rimmed version, the cursor's light streak
    save(textures(get('/menu/image/mnu001_titlelogo_us.wilay'))[0], 'logo')
    save(textures(get('/menu/image/mnu001_titlelogo_b_us.wilay'))[0], 'logo-b')
    save(textures(get('/menu/image/mnu001_cursor.wilay'))[0], 'cursor')
    # the key art is an atlas of three 256-row bands (sky, Rex and Pyra, the grass) that the layout stacks
    s = textures(get('/menu/image/mnu001_titlebg.wilay'), surface=True)[0].convert('RGB')
    art = Image.new('RGB', (1018, 720))
    art.paste(s.crop((99, 256, 1117, 512)), (0, 0)); art.paste(s.crop((131, 0, 1149, 256)), (0, 256))
    art.paste(s.crop((99, 768, 1117, 976)), (0, 512))
    art.save(os.path.join(OUT, 'keyart.jpg'), quality=92)
    # the button icons: each sits in a 62 px box at 64k-15 (the sheet's first column is cut off at its left edge, so B
    # gets its missing rim from A, whose ring is the same)
    sheet = textures(get('/menu/image/button.wilay'))[0]
    icon = lambda col, row: sheet.crop((64 * col - 15, 64 * row, 64 * col + 47, 64 * row + 64))
    b = icon(0, 1); b.paste(icon(7, 0).crop((0, 0, 16, 64)), (0, 0))
    # the direction icons fill the pair they mean: left / right (col 5), up / down (col 4)
    for name, im in [('a', icon(7, 0)), ('b', b), ('lr', icon(5, 3)), ('ud', icon(4, 3))]:
        save(im, 'btn-' + name)
    print('textures done')

    img, meta = font(get('/menu/font/standard.wifnt'))
    img.save(os.path.join(OUT, 'font.png'), optimize=True)
    json.dump(meta, open(os.path.join(OUT, 'font.json'), 'w'), separators=(',', ':'))
    print('font done:', len(meta['glyphs']), 'glyphs')

    bank = sar1(get('/sound/se/common.xsp'))
    os.makedirs(os.path.join(OUT, 'audition'), exist_ok=True)
    for name, clip in bank.items():
        dst = os.path.join(OUT, 'audition', name + '.ogg')
        if not os.path.exists(dst):
            to_ogg(sadf_to_dsp(clip), 'dsp', dst, vgm, ffmpeg)
    for slot, n in SFX.items():
        shutil.copyfile(os.path.join(OUT, 'audition', f'common{n:03d}.ogg'), os.path.join(OUT, f'sfx-{slot}.ogg'))
    to_ogg(read(MUSIC), 'nop', os.path.join(OUT, 'music.ogg'), vgm, ffmpeg, quality=5)
    print('sounds done')

    scenes(a.workshop, ffmpeg, a.force_scenes, a.rife)
    if a.clean:
        for p in made:
            os.remove(p)
    print('done:', OUT)


if __name__ == '__main__':
    main()
