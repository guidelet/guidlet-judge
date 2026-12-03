"""Sinh bộ nhận diện Guidelet OJ: logo, favicon, ảnh chia sẻ, minh hoạ. Chạy: .venv/bin/python brand/make.py"""
from pathlib import Path
import cairosvg
OUT = Path(__file__).parent / "out"; OUT.mkdir(exist_ok=True)
TEAL, TEAL_D, AMBER, INK, PAPER, MUTED, LINE = "#3e63dd", "#2f4fb8", "#f2a93b", "#1d2330", "#f7f8fa", "#667085", "#e4e7ec"

def glyph(stroke="#fff", hole=TEAL, goal=AMBER, sw=5.5):
    # chữ g = một đường đi: đỉnh xuất phát (vòng) → thân → điểm đích (cam)
    return (f'<g fill="none" stroke="{stroke}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">'
            f'<circle cx="28.5" cy="27" r="10.5"/><path d="M39 17 V40 a11 11 0 0 1 -11 11 h-4"/></g>'
            f'<circle cx="39" cy="15.5" r="4.6" fill="{stroke}"/><circle cx="39" cy="15.5" r="2" fill="{hole}"/>'
            f'<circle cx="21" cy="51" r="4.6" fill="{goal}"/>')

MARK = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="{TEAL}"/>{glyph()}</svg>'
MARK_FLAT = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{glyph(stroke=TEAL, hole="#fff")}</svg>'
(OUT / "mark.svg").write_text(MARK); (OUT / "favicon.svg").write_text(MARK); (OUT / "mark-flat.svg").write_text(MARK_FLAT)
for n, size in (("favicon-32.png", 32), ("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
    cairosvg.svg2png(bytestring=MARK.encode(), write_to=str(OUT / n), output_width=size, output_height=size)

def lockup(ink, chip_bg, chip_fg):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 290 64" width="290" height="64">'
            f'<svg x="0" y="0" width="64" height="64" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="{TEAL}"/>{glyph()}</svg>'
            f'<text x="80" y="43" font-family="Be Vietnam Pro" font-weight="700" font-size="34" letter-spacing="-0.6" fill="{ink}">guidelet</text>'
            f'<rect x="234" y="17" width="44" height="28" rx="7" fill="{chip_bg}"/>'
            f'<text x="256" y="37" text-anchor="middle" font-family="JetBrains Mono" font-weight="700" font-size="16" fill="{chip_fg}">OJ</text></svg>')
for name, args in (("logo-light", (INK, "#eef2fd", TEAL)), ("logo-dark", ("#e6ebe7", "#222a42", "#8fa8ff"))):
    svg = lockup(*args); (OUT / f"{name}.svg").write_text(svg)
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(OUT / f"{name}.png"), output_width=870, output_height=192)

# Ảnh chia sẻ 1200x630: đồ thị đường đi lặp lại hình chữ g, dải verdict như bảng kết quả.
nodes = [(760, 150), (880, 110), (1010, 160), (1080, 280), (980, 360), (860, 330), (800, 450), (930, 520), (1070, 480)]
edges = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (1, 5), (2, 4)]
path = [0, 1, 5, 6, 7, 8]
def e(a, b, col, w, op=1): (x1, y1), (x2, y2) = nodes[a], nodes[b]; return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="{w}" stroke-linecap="round" opacity="{op}"/>'
g = "".join(e(a, b, LINE, 4) for a, b in edges)
g += "".join(e(path[i], path[i + 1], TEAL, 9) for i in range(len(path) - 1))
for i, (x, y) in enumerate(nodes):
    if i == path[0]: g += f'<circle cx="{x}" cy="{y}" r="17" fill="{TEAL}"/><circle cx="{x}" cy="{y}" r="7" fill="#fff"/>'
    elif i == path[-1]: g += f'<circle cx="{x}" cy="{y}" r="19" fill="{AMBER}"/>'
    elif i in path: g += f'<circle cx="{x}" cy="{y}" r="12" fill="#fff" stroke="{TEAL}" stroke-width="6"/>'
    else: g += f'<circle cx="{x}" cy="{y}" r="10" fill="#fff" stroke="{LINE}" stroke-width="4"/>'
sq = "".join(f'<rect x="{90 + i * 26}" y="470" width="20" height="20" rx="4" fill="{c}"/>' for i, c in enumerate(["#2b8a57"] * 13 + [AMBER] + [LINE] * 6))
OG = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630"><rect width="1200" height="630" fill="{PAPER}"/>{g}'
      f'<svg x="90" y="96" width="96" height="96" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="{TEAL}"/>{glyph()}</svg>'
      f'<text x="206" y="168" font-family="Be Vietnam Pro" font-weight="700" font-size="64" letter-spacing="-1.5" fill="{INK}">guidelet</text>'
      f'<rect x="478" y="122" width="74" height="48" rx="10" fill="#eef2fd"/><text x="515" y="156" text-anchor="middle" font-family="JetBrains Mono" font-weight="700" font-size="26" fill="{TEAL}">OJ</text>'
      f'<text x="90" y="290" font-family="Be Vietnam Pro" font-weight="700" font-size="46" fill="{INK}">Luyện giải thuật,</text>'
      f'<text x="90" y="350" font-family="Be Vietnam Pro" font-weight="700" font-size="46" fill="{INK}">có trợ lý chỉ ra bạn sai ở đâu.</text>'
      f'<text x="90" y="410" font-family="Be Vietnam Pro" font-weight="500" font-size="24" fill="{MUTED}">Kho đề tiếng Việt · chấm tự động · gợi ý từng bậc</text>'
      f'{sq}<text x="90" y="530" font-family="JetBrains Mono" font-weight="600" font-size="18" fill="{MUTED}">TLE ở test 14 → trợ lý đo độ phức tạp: O(n²)</text></svg>')
(OUT / "og.svg").write_text(OG); cairosvg.svg2png(bytestring=OG.encode(), write_to=str(OUT / "og.png"))
print("ok", sorted(p.name for p in OUT.iterdir()))
