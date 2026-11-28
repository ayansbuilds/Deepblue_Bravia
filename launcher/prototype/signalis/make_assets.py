#!/usr/bin/env python3
"""Build the Signalis theme's images, fonts and sounds from your own installed copy of SIGNALIS.
None of the output is part of this repository (git ignores it): it is rose-engine's work, used here with their
permission for a private, non-commercial home setup. Do not share the built files.

  ./make_assets.py "<SIGNALIS install>/SIGNALIS_Data"     (the folder holding data.unity3d and StreamingAssets)

Needs UnityPy and Pillow (pip install UnityPy Pillow). Sounds also need ffmpeg and vgmstream-cli (https://vgmstream.org),
on PATH or named by VGMSTREAM=<path to vgmstream-cli>; without them the page keeps its own synthesised sounds.
Writes about 4 MB next to this file.
"""
import io, os, re, shutil, subprocess, sys, tempfile
import UnityPy
from PIL import Image

OUT = os.path.dirname(os.path.abspath(__file__))

# game texture name -> file the page loads
TEXTURES = {
    'Title': 'title',                            # the main menu's background
    '_Signalis_titlecard': 'titlecard',          # SIGNALIS wordmark
    'Title_credit_rose_engine': 'credit',
    'Crosses_FullScreen_mainMenu': 'crosses',
    'mainMenuButtonBG': 'menubtn',
    'inventory_screenBorder': 'invborder',
    'Inventory_items-empty': 'slot',
    'Icon_Selected_Border': 'slotsel',
    'Inventory_box_header': 'boxheader',
    'Screen_vignette': 'vignette',
    'NoiseAndGrain': 'grain',
    'Screen_background_reddish': 'reddish',
    'radio': 'radio',
    'radio_arrows': 'radioarrows',
    'LSTR_logo': 'lstr',
    'Replika_logos': 'replika',
    'Penrose_logo': 'penrose',
    'S23Logo': 's23',
    'Save_Icon_228x128_png': 'saveicon',
    'Health_border': 'healthborder',
    'arrow_items': 'arrow',
}
# only the free pixel fonts: Futura and DIN are licensed to the game by their foundries, so the page uses Jost instead
# sounds, found by their name inside the game's FMOD banks: page sound -> (bank, name starts with)
SOUNDS = {
    'sfx-move': ('UI', 'scroll1'),
    'sfx-page': ('UI', 'ui_SoundPack04 - Scroll'),
    'sfx-ok': ('UI', 'UI_SCI-FI_Confirm_Wet'),
    'sfx-back': ('UI', 'bleep_low'),
    'sfx-start': ('UI', 'StartSelect,UI'),
    'music': ('UI', 'Toteninsel'),      # looped on the title screen
}
FONTS = {'visitor2': 'visitor', 'munro_small': 'munro', 'Perfect DOS VGA 437': 'dos', 'monoMMM_5': 'mono'}
# the title screen's close-up eye, built from its layers so the page can move the iris and blink:
# page file -> (game texture, crop box in that texture or None for all of it)
EYE = {
    'eye-face': ('eyecloseup_face', None),             # 1024x1024, with a see-through eye hole
    'eye-hair': ('eyecloseup_hair', None),
    'eye-white': ('eyecloseup_eyeWhite', None),        # 640x640
    'eye-iris': ('eyecloseup_pupil', (5, 3, 215, 213)),
    'eye-core': ('eyecloseup_pupil', (249, 115, 283, 147)),
    'eye-dot': ('eyecloseup_pupil', (247, 77, 279, 96)),      # the highlight on the cornea
    'eye-shine': ('eyecloseup_shine', (169, 354, 489, 419)),
    # the blink, in order: lid edge dropping a little, lid a third down, shut
    'eye-lid1': ('eyecloseup_lid', (37, 729, 652, 948)),
    'eye-lid2': ('eyecloseup_lid', (29, 411, 717, 647)),
    'eye-lid3': ('eyecloseup_lid', (31, 68, 765, 345)),
}
EYE_SIZE = {'eyecloseup_face': 1024, 'eyecloseup_hair': 1024, 'eyecloseup_lid': 1024, 'eyecloseup_eyeWhite': 640,
            'eyecloseup_pupil': 640, 'eyecloseup_shine': 640}


def unity(data_dir):
    env = UnityPy.load(os.path.join(data_dir, 'data.unity3d'))
    best, eye = {}, {}
    for obj in env.objects:
        t = obj.type.name
        if t == 'Texture2D':
            tex = obj.read()
            out = TEXTURES.get(tex.m_Name)
            if out and tex.m_Width * tex.m_Height > best.get(out, (0,))[0]:
                best[out] = (tex.m_Width * tex.m_Height, tex)
            if EYE_SIZE.get(tex.m_Name) == tex.m_Width == tex.m_Height:  # other textures share some of these names
                eye[tex.m_Name] = tex.image.convert('RGBA')
        elif t == 'Font':
            f = obj.read()
            out = FONTS.get(f.m_Name)
            if out and f.m_FontData:
                data = bytes(f.m_FontData)
                ext = 'otf' if data[:4] == b'OTTO' else 'ttf'
                open(os.path.join(OUT, f'{out}.{ext}'), 'wb').write(data)
                print('font ', out)
    for out, (_, tex) in sorted(best.items()):
        tex.image.convert('RGBA').save(os.path.join(OUT, out + '.png'))
        print('image', out, f'{tex.m_Width}x{tex.m_Height}')
    missing = set(TEXTURES.values()) - set(best)
    if missing: print('not found:', ', '.join(sorted(missing)))
    for out, (name, box) in EYE.items():
        if name not in eye: print('not found:', name); continue
        img = eye[name].crop(box) if box else eye[name]
        if out == 'eye-iris':
            img = split_reticle(img)
        img.save(os.path.join(OUT, out + '.png'))
        print('image', out)


def split_reticle(iris):
    """The iris texture has the little orange reticle at its centre, but the game draws it higher up, on its own.
    Save it as eye-ret.png and paint its spot in the iris over with the dark around it."""
    box = (96, 91, 114, 117)
    px = iris.load()
    ret = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
    for y in range(box[1], box[3]):
        fill = px[box[0] - 1, y]                       # the iris's own colour just left of the reticle
        for x in range(box[0], box[2]):
            r, g, b, a = px[x, y]
            if max(r, g, b) > 70:                      # part of the reticle (orange ring, cyan dot)
                ret.putpixel((x - box[0], y - box[1]), (r, g, b, a))
            px[x, y] = fill
    ret.save(os.path.join(OUT, 'eye-ret.png'))
    print('image eye-ret')
    return iris


def tool(name, env=None):
    path = os.environ.get(env) if env else None
    return path if path and os.path.isfile(path) else shutil.which(name)


def sounds(data_dir):
    vgm, ffmpeg = tool('vgmstream-cli', 'VGMSTREAM'), tool('ffmpeg')
    if not vgm or not ffmpeg:
        print('sounds skipped: needs', ' and '.join(n for n, t in [('vgmstream-cli', vgm), ('ffmpeg', ffmpeg)] if not t))
        return
    run = lambda *a: subprocess.run(a, capture_output=True, text=True, errors='replace').stdout
    names = {}  # bank -> [stream names], 1-based like vgmstream's -s
    for bank in sorted({b for b, _ in SOUNDS.values()}):
        path = os.path.join(data_dir, 'StreamingAssets', bank + '.bank')
        count = int(re.search(r'stream count: (\d+)', run(vgm, '-m', path)).group(1))
        names[bank] = [re.search(r'stream name: (.*)', run(vgm, '-m', '-s', str(i), path)).group(1).strip()
                       for i in range(1, count + 1)]
    with tempfile.TemporaryDirectory() as tmp:
        for out, (bank, prefix) in SOUNDS.items():
            hit = next((i for i, n in enumerate(names[bank], 1) if n.startswith(prefix)), None)
            if not hit: print('not found:', bank, prefix); continue
            wav = os.path.join(tmp, out + '.wav')
            run(vgm, '-s', str(hit), '-o', wav, os.path.join(data_dir, 'StreamingAssets', bank + '.bank'))
            q = '3' if out == 'music' else '5'
            subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', wav, '-c:a', 'libvorbis', '-q:a', q,
                            os.path.join(OUT, out + '.ogg')], check=True)
            print('sound', out, '<-', names[bank][hit - 1])


if __name__ == '__main__':
    if len(sys.argv) != 2 or not os.path.isfile(os.path.join(sys.argv[1], 'data.unity3d')):
        sys.exit(__doc__)
    unity(sys.argv[1])
    sounds(sys.argv[1])
