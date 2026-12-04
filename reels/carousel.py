"""Carrusel diario de cada marca (Instagram + modo foto de TikTok), independiente de los vídeos.

Claude escribe un carrusel útil de guardar y compartir (trucos, pasos, datos que se explican al pasar las imágenes:
«Qué hacer en tu primera cita», «¿Y si la Luna desapareciera? Hora a hora»...). Cada diapositiva lleva una escena
dibujada con el motor de los vídeos (el presentador de la marca en un escenario) y un diseño editorial 4:5
(1080×1350): fondo liso del color de la marca, titular grande, texto corto y la ilustración en una tarjeta.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Literal, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pydantic import BaseModel, Field

from .config import ASSETS, ROOT
from .toon import catalog as K
from .toon.locations import LOCATIONS
from .toon.props import PROPS

W, H = 1080, 1350
M = 76  # margen


# ---------------------------------------------------------------- contenido (Claude)

class Scene(BaseModel):
    location: Literal[tuple(LOCATIONS)] = Field(description="Escenario donde está el presentador en esta imagen.")
    gesture: Literal[tuple(K.GESTURES)] = "explain"
    emotion: Literal[tuple(K.EMOTIONS)] = "neutral"
    mood: Literal[tuple(K.MOODS)] = "dia"
    held_prop: Optional[Literal[tuple(PROPS)]] = Field(default=None, description="Objeto en la mano (o null).")


class Slide(BaseModel):
    title: str = Field(description="Titular: 3-7 palabras con fuerza (máx. 48 caracteres).")
    text: str = Field(description="Explicación: 1-3 frases claras y concretas (máx. 190 caracteres).")
    scene: Scene = Field(description="Ilustración: el presentador en una escena que acompaña a este paso.")


class Carousel(BaseModel):
    ideas: List[str] = Field(description="PRIMERO: 5 temas de carrusel distintos; desarrolla el mejor.")
    topic: str = Field(description="Tema elegido en una línea (para no repetirlo).")
    kicker: str = Field(description="Etiqueta corta sobre el título de la portada (2-4 palabras, p. ej. «Guía rápida», «Hora a hora»).")
    title: str = Field(description="Título de la portada: promete algo concreto que se entiende al pasar las imágenes (máx. 60 caracteres).")
    subtitle: str = Field(description="Una frase bajo el título que da ganas de deslizar (máx. 90 caracteres).")
    cover_scene: Scene
    slides: List[Slide] = Field(description="5-7 pasos, trucos o momentos, en orden; cada uno se entiende solo.")
    question: str = Field(description="Pregunta final de DOS opciones para comentar (máx. 60 caracteres).")
    save_line: str = Field(description="Frase corta para que lo guarden o lo envíen (máx. 60 caracteres), p. ej. «Guárdalo para tu próxima cita».")
    caption: str = Field(description="Texto del post (sin hashtags): gancho, 2-3 líneas y la pregunta. 150-350 caracteres.")
    hashtags: List[str] = Field(description="4-6 hashtags sin '#', en español.")


def _schema() -> dict:
    s = Carousel.model_json_schema()
    s["properties"]["ideas"].update(minItems=5, maxItems=5)
    s["properties"]["slides"].update(minItems=5, maxItems=7)
    return s


def write_carousel(cfg: dict, recent: list[str]) -> Carousel:
    rules = (ROOT / "prompts" / "carrusel.md").read_text(encoding="utf-8")
    brief = cfg["channel"].get("carousel_brief", "")
    host = (cfg["channel"].get("host") or {}).get("name", "el presentador")
    system = rules.replace("{marca}", cfg["channel"]["name"]).replace("{presentador}", host) + \
        f"\n\n### LA MARCA\n{brief}\n"
    avoid = "\n".join(f"- {t}" for t in recent[-40:]) or "(ninguno)"
    user = f"Escribe el carrusel de hoy para {cfg['channel']['name']}. Temas ya publicados (no repitas):\n{avoid}"
    if not shutil.which("claude"):
        raise RuntimeError("No se encuentra Claude Code")
    cmd = ["claude", "-p", user, "--model", cfg["claude"]["model"],
           "--effort", (cfg["publish"].get("carousel") or {}).get("effort", "low"),
           "--system-prompt", system, "--json-schema", json.dumps(_schema()), "--output-format", "json",
           "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
           "--no-session-persistence"]
    last = ""
    for _ in range(2):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            last = (proc.stderr or proc.stdout)[-800:]
            continue
        if data.get("is_error") or not data.get("structured_output"):
            last = str(data.get("result") or data)[:800]
            continue
        return Carousel.model_validate(data["structured_output"])
    raise RuntimeError(f"Claude no devolvió el carrusel: {last}")


# ---------------------------------------------------------------- ilustraciones (motor de los vídeos)

def render_scene(cfg: dict, scene: Scene, w: int, h: int, seed: int = 0, cy: float = 0.8,
                 zoom: float = 1.0) -> Image.Image:
    """El presentador de la marca en un escenario, como un fotograma del vídeo (sin texto)."""
    import skia
    from .toon.episode import host_character
    from .toon.film import Ctx, Shot, draw_frame
    from .toon.draw import set_style
    host, hcfg = host_character(cfg)
    style = cfg["channel"].get("style", "caricatura")
    set_style(style)
    chars = {"_host": host} if host else {}
    brow, smile, worry, extra = K.emotion(scene.emotion)
    shot = Shot(location=scene.location, duration=1.0, framing="dos" if host else "general",
                speaker="_host" if host else None, cast=["_host"] if host else [], gesture=scene.gesture,
                brow=brow, smile=smile, worry=worry, extra=extra, mood=scene.mood, era="moderno",
                held=scene.held_prop or "", camera="static")
    # se dibuja en vertical (como el vídeo) y se recorta: así el encuadre es el mismo que en los vídeos
    VW, VH = 1080, 1920
    ctx = Ctx(VW, VH, 30, chars, {"_host": -0.04}, style=style)  # casi al centro (en «dos» va a un lado)
    info = skia.ImageInfo.Make(VW, VH, skia.ColorType.kRGBA_8888_ColorType, skia.AlphaType.kPremul_AlphaType)
    surface = skia.Surface.MakeRaster(info)
    c = surface.getCanvas()
    c.clear(skia.ColorBLACK)
    draw_frame(c, ctx, shot, 0.45 + (seed % 5) * 0.07, 14 + seed)
    img = Image.fromarray(surface.makeImageSnapshot().toarray(colorType=skia.ColorType.kRGBA_8888_ColorType)).convert("RGB")
    if zoom != 1.0:  # acerca: recorta un trozo más pequeño alrededor de (centro, cy) y lo amplía
        zw, zh = round(img.width / zoom), round(img.height / zoom)
        x0 = (img.width - zw) // 2
        y0 = max(0, min(img.height - zh, int(img.height * cy - zh / 2)))
        img = img.crop((x0, y0, x0 + zw, y0 + zh))
        cy = 0.5
    return _crop(img, w, h, cy)


# ---------------------------------------------------------------- diseño

_FONTS = {k: ASSETS / "fonts" / f"Montserrat-{k}.ttf" for k in ("ExtraBold", "Bold", "Medium")}


def _f(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(_FONTS[weight]), size)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t: float) -> tuple[int, int, int]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _wrap(d, text: str, font, max_w: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        trial = f"{cur} {w}".strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def _fit(d, text: str, weight: str, start: int, max_w: int, max_lines: int, floor: int = 30):
    size = start
    while True:
        font = _f(weight, size)
        lines = _wrap(d, text, font, max_w)
        if len(lines) <= max_lines or size <= floor:
            return font, size, lines
        size -= 2


def _lines(d, x, y, lines, font, size, fill, lead=1.2, center=False) -> int:
    for line in lines:
        lx = (W - d.textlength(line, font=font)) / 2 if center else x
        d.text((lx, y), line, font=font, fill=fill)
        y += int(size * lead)
    return y


def _crop(img: Image.Image, w: int, h: int, cy: float = 0.5) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    top = max(0, min(img.height - h, int(img.height * cy - h / 2)))
    left = (img.width - w) // 2
    return img.crop((left, top, left + w, top + h))


def _card(canvas: Image.Image, pic: Image.Image, box, radius: int = 44) -> None:
    x0, y0, x1, y1 = box
    pic = pic.resize((x1 - x0, y1 - y0)) if pic.size != (x1 - x0, y1 - y0) else pic
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 16, x1, y1 + 16), radius=radius, fill=(0, 0, 0, 110))
    sh = sh.filter(ImageFilter.GaussianBlur(20))
    canvas.paste(sh, (0, 0), sh)
    mask = Image.new("L", pic.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, *pic.size), radius=radius, fill=255)
    canvas.paste(pic, (x0, y0), mask)


class _Style:
    def __init__(self, cfg: dict):
        ch = cfg["channel"]
        self.accent = _hex(ch.get("accent_color", "#E2A84B"))
        self.bg = _mix((16, 16, 20), self.accent, 0.08)
        self.ink = (246, 244, 239)
        self.soft = _mix(self.ink, self.bg, 0.28)
        self.brand = ch["name"]


def _chrome(img, st: _Style, i: int, total: int, on_accent: bool = False) -> None:
    d = ImageDraw.Draw(img)
    fg = st.bg if on_accent else st.ink
    f = _f("Bold", 28)
    d.ellipse((M, 58, M + 18, 76), fill=st.bg if on_accent else st.accent)
    d.text((M + 32, 50), st.brand.upper(), font=f, fill=fg)
    page = f"{i}/{total}"
    d.text((W - M - d.textlength(page, font=f), 50), page, font=f, fill=fg)
    dot, gap, wide = 12, 12, 40
    x = (W - ((total - 1) * dot + wide + (total - 1) * gap)) / 2
    for k in range(1, total + 1):
        w = wide if k == i else dot
        on = st.bg if on_accent else st.accent
        off = _mix(fg, st.accent if on_accent else st.bg, 0.7)
        d.rounded_rectangle((x, H - 64, x + w, H - 52), radius=6, fill=on if k == i else off)
        x += w + gap


def make_slides(car: Carousel, cfg: dict, out_dir: Path) -> list[Path]:
    st = _Style(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(car.slides) + 2
    files: list[Path] = []

    def save(img, i, on_accent=False):
        _chrome(img, st, i, total, on_accent)
        p = out_dir / f"{i:02d}.jpg"
        img.save(p, quality=93)
        files.append(p)

    # 1 · portada
    img = Image.new("RGB", (W, H), st.bg)
    _card(img, render_scene(cfg, car.cover_scene, W - 2 * M, 640, 0), (M, 126, W - M, 766))
    d = ImageDraw.Draw(img)
    kf = _f("ExtraBold", 30)
    kick = car.kicker.upper()
    kw = d.textlength(kick, font=kf)
    d.rounded_rectangle((M, 812, M + kw + 40, 864), radius=26, fill=st.accent)
    d.text((M + 20, 820), kick, font=kf, fill=st.bg)
    sf, ss, sl = _fit(d, car.subtitle, "Medium", 38, W - 2 * M, 2, 30)
    sub_h = int(ss * 1.3) * len(sl)
    start = 84
    while True:  # el título se encoge hasta que título + subtítulo caben encima de los puntos
        tf, ts, tl = _fit(d, car.title, "ExtraBold", start, W - 2 * M, 3, 46)
        if 892 + int(ts * 1.1) * len(tl) + 22 + sub_h <= H - 96 or ts <= 46:
            break
        start = ts - 4
    y = _lines(d, M, 892, tl, tf, ts, st.ink, 1.1)
    _lines(d, M, y + 22, sl, sf, ss, st.soft, 1.3)
    af = _f("ExtraBold", 30)
    sw = d.textlength("Desliza  →", font=af)
    d.rounded_rectangle((W - M - sw - 56, 690, W - M - 16, 744), radius=27, fill=st.accent)
    d.text((W - M - sw - 36, 698), "Desliza  →", font=af, fill=st.bg)
    save(img, 1)

    # 2..n · un paso por imagen: número, titular, explicación e ilustración
    for k, s in enumerate(car.slides):
        img = Image.new("RGB", (W, H), st.bg)
        d = ImageDraw.Draw(img)
        nf = _f("ExtraBold", 40)
        num = f"{k + 1:02d}"
        d.rounded_rectangle((M, 128, M + 96, 200), radius=20, fill=st.accent)
        d.text((M + 48 - d.textlength(num, font=nf) / 2, 140), num, font=nf, fill=st.bg)
        tf, ts, tl = _fit(d, s.title, "ExtraBold", 68, W - 2 * M, 2, 46)
        y = _lines(d, M, 236, tl, tf, ts, st.ink, 1.1) + 16
        bf, bs, bl = _fit(d, s.text, "Medium", 42, W - 2 * M, 4, 32)
        y = _lines(d, M, y, bl, bf, bs, st.soft, 1.38)
        top = min(y + 44, 640)
        _card(img, render_scene(cfg, s.scene, W - 2 * M, H - 112 - top, k + 1), (M, top, W - M, H - 112))
        save(img, k + 2)

    # última · pregunta para comentar y guardar, sobre el color de la marca
    img = Image.new("RGB", (W, H), st.accent)
    d = ImageDraw.Draw(img)
    pic = render_scene(cfg, Scene(location=car.cover_scene.location, gesture="wave", emotion="contento", mood=car.cover_scene.mood), 360, 360, 9, cy=0.75, zoom=2.4)
    mask = Image.new("L", pic.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, *pic.size), fill=255)
    d.ellipse(((W - 384) / 2, 150, (W + 384) / 2, 534), fill=st.bg)
    img.paste(pic, ((W - 360) // 2, 162), mask)
    qf, qs, ql = _fit(d, car.question, "ExtraBold", 80, W - 2 * M, 4, 50)
    y = _lines(d, M, 600, ql, qf, qs, st.bg, 1.12, center=True) + 36
    cf = _f("Bold", 38)
    auto = cfg["publish"].get("autodm") or {}
    cta = f"Comenta {auto.get('keyword', 'GUIA')} y te envío todas las guías" if auto.get("enabled") \
        else "Responde en comentarios"
    y = _lines(d, M, y, [cta], cf, 38, st.bg, 1.5, center=True)
    pf = _f("Bold", 34)
    save_line = car.save_line.strip()
    pw = d.textlength(save_line, font=pf)
    d.rounded_rectangle(((W - pw) / 2 - 30, y + 24, (W + pw) / 2 + 30, y + 92), radius=34, fill=st.bg)
    d.text(((W - pw) / 2, y + 38), save_line, font=pf, fill=st.accent)
    save(img, total, on_accent=True)
    return files
