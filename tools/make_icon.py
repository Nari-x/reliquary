"""Build the app icon from art/reliquary.png (1024x1024, the snake guarding a
casket, dry-brush ink on coal, rounded square already cut).

Both are the strokes only, without the dark tile (the user's choice):
reliquary.ico (16-256) - cream ink with a faint dark halo, for the window and
the taskbar; reliquary/ui/static/logo-ink.png - white alpha, which the page
paints in the theme's text colour.

Also the heart of «Поддержать» (О программе), from art/heart.png (the first
icon of the app, 256 px): its strokes only, without the tile, the grey band
behind and the keyhole badge in the corner -> reliquary/ui/static/heart-ink.png,
white alpha like the logo."""
import os

from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "art", "reliquary.png")
ICO = os.path.join(ROOT, "reliquary.ico")
LOGO = os.path.join(ROOT, "reliquary", "ui", "static", "logo-ink.png")
SIZES = [16, 24, 32, 48, 64, 128, 256]
HEART_SRC = os.path.join(ROOT, "art", "heart.png")
HEART = os.path.join(ROOT, "reliquary", "ui", "static", "heart-ink.png")
BADGE = (178, 178, 242, 242)  # the keyhole in the heart's corner, left out


CREAM = (234, 222, 197)   # the ink colour of the art
HALO = (10, 10, 10)


def ink_alpha(art, size):
    """Just the brush strokes, as alpha: the coal of the tile is ~12, the
    cream ink ~170-215. Cropped to the drawing, square, `size` px."""
    lum = art.convert("L")
    alpha = lum.point(lambda v: max(0, min(255, int((v - 30) * 255 / 150))))
    alpha = Image.composite(alpha, Image.new("L", art.size, 0), art.getchannel("A"))
    x0, y0, x1, y1 = alpha.point(lambda v: 255 if v > 40 else 0).getbbox()
    side = max(x1 - x0, y1 - y0) * 1.04
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    box = tuple(int(v) for v in (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
    return alpha.crop(box).resize((size, size), Image.LANCZOS)


def page_logo(alpha):
    """White strokes on nothing: the page paints them in the theme's text
    colour (CSS mask), so the logo looks drawn there on any theme."""
    out = Image.new("RGBA", alpha.size, (255, 255, 255, 0))
    out.putalpha(alpha)
    return out


def app_icon(alpha, size):
    """Cream strokes without a tile, for the window and the taskbar. A soft
    dark halo keeps them readable on a light taskbar; small sizes get bolder
    strokes, or the snake dissolves at 16-32 px."""
    a = alpha.resize((size, size), Image.LANCZOS)
    if size <= 48:
        a = a.point(lambda v: min(255, int(v * (1.7 if size <= 24 else 1.4))))
    grow = 3 if size <= 48 else (5 if size <= 128 else 9)
    halo = a.point(lambda v: 255 if v > 30 else 0).filter(ImageFilter.MaxFilter(grow))
    halo = halo.filter(ImageFilter.GaussianBlur(max(.5, size / 110)))
    halo = halo.point(lambda v: int(v * .85))
    out = Image.new("RGBA", (size, size), HALO + (0,))
    out.putalpha(halo)
    ink = Image.new("RGBA", (size, size), CREAM + (0,))
    ink.putalpha(a)
    return Image.alpha_composite(out, ink)


def heart_ink():
    """The heart's strokes and splashes as white alpha: the ink is ~200,
    the band behind it ~60-90, the tile ~25."""
    art = Image.open(HEART_SRC).convert("RGBA")
    a = art.convert("L").point(lambda v: max(0, min(255, int((v - 90) * 255 / 130))))
    a = Image.composite(a, Image.new("L", a.size, 0), art.getchannel("A"))
    a.paste(0, BADGE)
    return page_logo(a.crop(a.point(lambda v: 255 if v > 40 else 0).getbbox()))


def main():
    art = Image.open(SRC).convert("RGBA")
    alpha = ink_alpha(art, 1024)
    imgs = [app_icon(alpha, n) for n in SIZES]
    imgs[-1].save(ICO, sizes=[(n, n) for n in SIZES], append_images=imgs[:-1])
    page_logo(alpha.resize((256, 256), Image.LANCZOS)).save(LOGO, optimize=True)
    heart_ink().save(HEART, optimize=True)
    print(ICO)
    print(LOGO)
    print(HEART)


if __name__ == "__main__":
    main()
