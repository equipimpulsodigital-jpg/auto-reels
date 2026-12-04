"""Carrusel de imágenes (Instagram y modo foto de TikTok) a partir de un vídeo ya hecho, sin gastar Claude.

7 diapositivas 4:5 (1080×1350): portada con el gancho, 5 con la historia contada en frases cortas sobre
fotogramas del propio vídeo, y una final con la pregunta de dos opciones y «vídeo completo en el perfil».
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .cover import _font, _wrap
from .media import run_ffmpeg

W, H = 1080, 1350
CONTENT_SLIDES = 5


def _frame(shot: Path, at: float, out: Path) -> Image.Image:
    run_ffmpeg(["-ss", f"{max(0.0, at):.2f}", "-i", shot, "-frames:v", "1", out])
    img = Image.open(out).convert("RGB")
    out.unlink(missing_ok=True)
    # recorte 4:5 centrado un poco por encima del centro (ahí suelen estar las caras)
    scale = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    top = max(0, min(img.height - H, int(img.height * 0.42 - H / 2)))
    left = (img.width - W) // 2
    return img.crop((left, top, left + W, top + H))


def _shade(img: Image.Image, top: float, bottom: float) -> Image.Image:
    """Oscurece arriba (hasta `top`) y abajo (desde `bottom`) para que el texto se lea siempre."""
    mask = Image.new("L", (1, H))
    for y in range(H):
        t = y / H
        v = max(0.0, (top - t) / top) * 190 if top else 0
        v += max(0.0, (t - bottom) / (1 - bottom)) * 235
        mask.putpixel((0, y), int(min(235, v)))
    return Image.composite(Image.new("RGB", (W, H), (8, 8, 12)), img, mask.resize((W, H)))


def _fit(d: ImageDraw.ImageDraw, text: str, start: int, max_w: int, max_lines: int, floor: int = 46):
    text = text.replace("«", '"').replace("»", '"')  # Anton no tiene comillas angulares
    size = start
    while True:
        font = _font(size)
        lines = _wrap(d, text, font, max_w)
        if len(lines) <= max_lines or size <= floor:
            return font, size, lines
        size -= 4


def _boxed(img: Image.Image, text: str, accent: str, y: int, size: int = 120, max_lines: int = 4) -> int:
    """Texto grande negro en una caja del color de la marca, un poco girada (como la portada del vídeo)."""
    d = ImageDraw.Draw(img)
    font, size, lines = _fit(d, text.upper(), size, int(W * 0.82), max_lines, 60)
    line_h = int(size * 1.08)
    bh = line_h * len(lines) + 56
    widest = max(d.textlength(line, font=font) for line in lines)
    x0 = int((W - widest) / 2) - 40
    box = Image.new("RGBA", (W, bh + 40), (0, 0, 0, 0))
    bd = ImageDraw.Draw(box)
    bd.rounded_rectangle((x0, 20, W - x0, 20 + bh), radius=30, fill=accent)
    yy = 20 + 28
    for line in lines:
        bd.text(((W - bd.textlength(line, font=font)) / 2, yy - size * 0.06), line, font=font, fill="#111111")
        yy += line_h
    shadow = Image.new("RGBA", box.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x0 + 10, 32, W - x0 + 10, 32 + bh), radius=30, fill=(0, 0, 0, 150))
    layer = Image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)), box).rotate(-2, resample=Image.BICUBIC)
    img.paste(layer, (0, y), layer)
    return y + bh + 40


def _footer(img: Image.Image, brand: str, page: str, accent: str) -> None:
    d = ImageDraw.Draw(img)
    f = _font(40)
    d.text((56, H - 86), brand.upper(), font=f, fill="white", stroke_width=4, stroke_fill="black")
    if page:
        pw = d.textlength(page, font=f)
        d.rounded_rectangle((W - pw - 96, H - 94, W - 48, H - 30), radius=18, fill=accent)
        d.text((W - pw - 72, H - 86), page, font=f, fill="#111111")


def _groups(blocks: list, n: int) -> list[list[int]]:
    """Reparte los planos (sin el último, que es la pregunta final) en n grupos seguidos."""
    idx = list(range(max(1, len(blocks) - 1))) if len(blocks) > n else list(range(len(blocks)))
    n = min(n, len(idx))
    out, start = [], 0
    for i in range(n):
        end = start + (len(idx) - start) // (n - i)
        out.append(idx[start:end])
        start = end
    return [g for g in out if g]


def make_carousel(shots: list[Path], durations: list[float], part, cfg: dict, out_dir: Path) -> list[Path]:
    ch = cfg["channel"]
    accent = ch.get("accent_color", "#E2A84B")
    brand = ch["name"]
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "_f.png"
    groups = _groups(part.blocks, CONTENT_SLIDES)
    total = len(groups) + 2
    files: list[Path] = []

    def save(img: Image.Image, i: int) -> None:
        _footer(img, brand, f"{i}/{total}", accent)
        p = out_dir / f"{i:02d}.jpg"
        img.save(p, quality=92)
        files.append(p)

    # 1 · portada: el gancho del vídeo sobre su mejor primer plano
    from .cover import pick_frame
    f, at = pick_frame(shots, [b.framing for b in part.blocks], durations)
    img = _shade(_frame(f, at, tmp), 0.45, 0.78)
    _boxed(img, part.hook_title, accent, int(H * 0.1))
    d = ImageDraw.Draw(img)
    font = _font(54)
    hint = "Desliza →"
    d.text((W - d.textlength(hint, font=font) - 60, H - 190), hint, font=font, fill="white",
           stroke_width=5, stroke_fill="black")
    save(img, 1)

    # 2..6 · la historia, en frases cortas sobre fotogramas del vídeo
    for gi, g in enumerate(groups):
        b0 = part.blocks[g[0]]
        img = _shade(_frame(shots[g[0]], durations[g[0]] * 0.5, tmp), 0.52, 0.82)
        d = ImageDraw.Draw(img)
        text = " ".join(part.blocks[i].narration.strip() for i in g)
        font, size, lines = _fit(d, text, 84, int(W * 0.86), 5)
        line_h = int(size * 1.15)
        y = 80
        for line in lines:
            d.text(((W - d.textlength(line, font=font)) / 2, y), line, font=font, fill="white",
                   stroke_width=6, stroke_fill="black")
            y += line_h
        if b0.on_screen:  # el dato duro del plano, abajo, como sello
            sf = _font(76)
            sw = d.textlength(b0.on_screen.upper(), font=sf)
            d.rounded_rectangle(((W - sw) / 2 - 32, H - 250, (W + sw) / 2 + 32, H - 146), radius=20, fill=accent)
            d.text(((W - sw) / 2, H - 244), b0.on_screen.upper(), font=sf, fill="#111111")
        save(img, gi + 2)

    # última · la pregunta de dos opciones y el empujón al vídeo
    last = len(part.blocks) - 1
    img = _shade(_frame(shots[last], durations[last] * 0.4, tmp), 0.7, 0.75)
    question = (getattr(part, "comment_question", "") or "").strip() or "¿Qué opinas? Te leo en comentarios"
    y = _boxed(img, question, accent, int(H * 0.14), 104, 4)
    d = ImageDraw.Draw(img)
    font = _font(60)
    for line in ("Responde en comentarios", "Vídeo completo en el perfil"):
        d.text(((W - d.textlength(line, font=font)) / 2, y + 20), line, font=font, fill="white",
               stroke_width=5, stroke_fill="black")
        y += 84
    save(img, total)
    return files
