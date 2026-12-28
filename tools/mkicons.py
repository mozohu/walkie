"""產生 PWA 圖示組 → public/icons/<名稱>/（icon-192／512／512 maskable、apple-touch-icon、標頭用透明 logo、開啟畫面底色 bg）。
需要 Pillow 與 DejaVu 字型（Debian／Ubuntu：apt install python3-pil fonts-dejavu-core）。

  python3 tools/mkicons.py                          產生內建的 walkie 組，以及 tools/icon-sets.local.json 登記的各組
  python3 tools/mkicons.py <名稱> <底色> <氣泡色> <字色> <字母>
      例：python3 tools/mkicons.py myhost '#0e2a47' '#14b8a6' '#ffffff' M
  之後在 secrets.env 設 ICON_SET=<名稱>。換掉已發佈的圖示時把 server.mjs 的 ICON_V 加一，已安裝的 App 才會更新。

tools/icon-sets.local.json（選用、不公開）：{"<名稱>": ["#底色", "#氣泡色", "#字色", "字母"], …}"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
def rgb(h):
    h = h.lstrip('#'); assert len(h) == 6, f'顏色要寫成 #rrggbb：{h}'
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
SETS = {   # 底色、泡泡、字母顏色、字母
  'walkie': (rgb('#1f1f1d'), rgb('#c2410c'), rgb('#ffffff'), 'W'),   # 內建預設：深灰底、主色（橘）氣泡
}
_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icon-sets.local.json')
if os.path.exists(_local):
    for k, v in json.load(open(_local)).items(): SETS[k] = (rgb(v[0]), rgb(v[1]), rgb(v[2]), v[3])
def draw(bg, bubble, ink, letter, size, scale, rounded):
    N = 1024; im = Image.new('RGBA', (N, N), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    if rounded: d.rounded_rectangle([0, 0, N - 1, N - 1], radius=int(N * 0.22), fill=bg + (255,))
    else: d.rectangle([0, 0, N, N], fill=bg + (255,))
    c = N / 2; w = N * 0.64 * scale; h = N * 0.52 * scale
    x0 = c - w / 2; y0 = c - h / 2 - N * 0.05 * scale; x1 = c + w / 2; y1 = y0 + h
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(h * 0.3), fill=bubble + (255,))
    tx = x0 + w * 0.2
    d.polygon([(tx, y1 - 2), (tx + w * 0.2, y1 - 2), (tx - w * 0.05, y1 + h * 0.3)], fill=bubble + (255,))
    f = ImageFont.truetype(FONT, int(h * 0.78))
    bb = d.textbbox((0, 0), letter, font=f)
    d.text((c - (bb[0] + bb[2]) / 2, (y0 + y1) / 2 - (bb[1] + bb[3]) / 2), letter, font=f, fill=ink + (255,))
    return im.resize((size, size), Image.LANCZOS)
def lum(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def logo(bg, bubble, ink, letter, size=256):
    """標頭用的透明圖示：
    只留氣泡本身，沒有深色的圓角方底——那塊底在淺色主題的標頭上就是一塊突兀的黑方塊。
    氣泡用 bg／bubble 裡**比較亮**的那個，字用另一個：氣泡本來是深色的那種配色，
    照原樣去背會在深色主題的標頭上整個消失。畫完裁到內容邊界，28px 顯示時才填得滿。"""
    fill, tink = (bubble, ink) if lum(bubble) >= lum(bg) else (bg, bubble)
    N = 1024
    im = Image.new('RGBA', (N, N), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    c = N / 2; w = N * 0.78; h = N * 0.64
    x0 = c - w / 2; y0 = c - h / 2 - N * 0.06; x1 = c + w / 2; y1 = y0 + h
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(h * 0.3), fill=fill + (255,))
    tx = x0 + w * 0.2
    d.polygon([(tx, y1 - 2), (tx + w * 0.2, y1 - 2), (tx - w * 0.05, y1 + h * 0.3)], fill=fill + (255,))
    f = ImageFont.truetype(FONT, int(h * 0.78))
    bb = d.textbbox((0, 0), letter, font=f)
    d.text((c - (bb[0] + bb[2]) / 2, (y0 + y1) / 2 - (bb[1] + bb[3]) / 2), letter, font=f, fill=tink + (255,))
    im = im.crop(im.getbbox())                      # 裁掉四周的透明區
    side = max(im.size)                             # 補成正方形，排版時長寬比固定
    sq = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return sq.resize((size, size), Image.LANCZOS)



def build(name, bg, bubble, ink, letter):
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'public', 'icons', name) + '/'
    os.makedirs(out, exist_ok=True)
    draw(bg, bubble, ink, letter, 192, 1, True).save(out + 'icon-192.png')
    draw(bg, bubble, ink, letter, 512, 1, True).save(out + 'icon-512.png')
    draw(bg, bubble, ink, letter, 512, 0.78, False).save(out + 'icon-512-maskable.png')     # 內容縮在 80% 安全區
    draw(bg, bubble, ink, letter, 180, 0.9, False).convert('RGB').save(out + 'apple-touch-icon.png')
    logo(bg, bubble, ink, letter).save(out + 'logo.png')                                     # 標頭用（透明底）
    open(out + 'bg', 'w').write('#%02x%02x%02x\n' % bg)                                      # 開啟畫面底色
    print('產生', out)


if __name__ == '__main__':
    if len(sys.argv) == 6:
        n = sys.argv[1]
        assert n.replace('-', '').replace('_', '').isalnum() and n == n.lower(), '名稱只能用小寫英數、- 和 _'
        build(n, rgb(sys.argv[2]), rgb(sys.argv[3]), rgb(sys.argv[4]), sys.argv[5][:1])
    elif len(sys.argv) == 1:
        for name, (bg, bubble, ink, letter) in SETS.items(): build(name, bg, bubble, ink, letter)
    else:
        sys.exit(__doc__)
