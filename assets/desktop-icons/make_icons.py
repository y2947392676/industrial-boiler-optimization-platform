"""Desktop shortcut icons drawn from the platform design tokens (frontend/src/v2/styles.css), 2026-12-09, Claude.
Run: D:/anaconda3/python.exe -I assets/desktop-icons/make_icons.py"""
from pathlib import Path
from PIL import Image, ImageDraw
OUT = Path(__file__).resolve().parent
BG, LINE = '#222326', '#4a4d53'            # --surface, --line-strong
OK, BLUE, NEUTRAL = '#6be3a6', '#3aa0ff', '#babcbf'   # --ok, --wall-blue, --text-2
S = 1024                                    # draw large, downsample for crisp edges

def base():
    im = Image.new('RGBA', (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((48, 48, S - 48, S - 48), radius=200, fill=BG, outline=LINE, width=28)
    return im, d

def play(d, c):  d.polygon([(380, 290), (380, 734), (760, 512)], fill=c)
def stop(d, c):  d.rounded_rectangle((330, 330, 694, 694), radius=48, fill=c)
def globe(d, c, w=52):
    box = (262, 262, 762, 762)
    d.ellipse(box, outline=c, width=w)
    d.ellipse((402, 262, 622, 762), outline=c, width=w - 8)
    d.line((262, 512, 762, 512), fill=c, width=w - 8)
    d.arc((300, 300, 724, 560), 200, 340, fill=c, width=w - 16)
    d.arc((300, 464, 724, 724), 20, 160, fill=c, width=w - 16)
def slash(d, c): d.line((250, 774, 774, 250), fill=BG, width=110); d.line((250, 774, 774, 250), fill=c, width=56)

ICONS = {
    'platform-start': lambda d: play(d, OK),
    'platform-stop': lambda d: stop(d, NEUTRAL),
    'share-start': lambda d: globe(d, BLUE),
    'share-stop': lambda d: (globe(d, NEUTRAL), slash(d, NEUTRAL)),
}
for name, draw in ICONS.items():
    im, d = base(); draw(d)
    im = im.resize((256, 256), Image.LANCZOS)
    im.save(OUT / f'{name}.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    im.save(OUT / f'{name}.png')
print('ok')
