"""画 app/static/icon.ico：深绿圆角方块，白色「P」子。

用 Pillow 画而不是放一个二进制文件进来：改颜色/形状不用重新找图。
运行：python scripts/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (62, 92, 70, 255)
EN = (255, 255, 255, 255)
FONTS = Path(r"C:\Windows\Fonts")
OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icon.ico"


def _font(name: str, px: int):
    try:
        return ImageFont.truetype(str(FONTS / name), px)
    except OSError:
        return ImageFont.load_default()


def _centered(d, cx, cy, text, font, fill):
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    d.text((cx - (l + r) / 2, cy - (t + b) / 2), text, font=font, fill=fill)


def draw_icon(size: int) -> Image.Image:
    s = size * 4  # 4 倍超采样再缩回去，边缘才不锯齿
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=BG)
    _centered(d, s * 0.50, s * 0.48, "P", _font("segoeuib.ttf", int(s * 0.72)), EN)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images = [draw_icon(n) for n in sizes]
    images[-1].save(OUT, format="ICO", sizes=[(n, n) for n in sizes])
    print(f"写好了: {OUT}")


if __name__ == "__main__":
    main()
