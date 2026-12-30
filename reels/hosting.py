"""Deja un vídeo en una URL pública para que Instagram se lo pueda descargar.

Instagram no recibe el archivo: se descarga el vídeo de una URL pública en el momento de
crear el contenedor. Por eso cada vídeo que va a Instagram se sube antes al repositorio
público `auto-reels-media` (servido por GitHub Pages) y se borra de allí cuando ya está
publicado, para no acumular archivos.
"""
from __future__ import annotations

import base64
import os
import time
from pathlib import Path

import requests

REPO = "equipimpulsodigital-jpg/auto-reels-media"
BASE = "https://equipimpulsodigital-jpg.github.io/auto-reels-media/media"
API = "https://api.github.com"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def token() -> str:
    """Token con permiso de escritura en el repositorio de medios."""
    return _env("MEDIA_REPO_TOKEN") or _env("GH_TOKEN")


def configured() -> bool:
    return bool(token())


def public_url(name: str) -> str:
    return f"{BASE}/{name}"


def _headers() -> dict:
    return {"Authorization": f"token {token()}", "Accept": "application/vnd.github+json"}


def upload(video: Path, name: str, timeout_s: int = 240) -> str:
    """Sube el vídeo al repositorio público y devuelve la URL cuando ya responde.

    GitHub Pages tarda entre 20 y 90 segundos en publicar un archivo nuevo; se espera a que
    la URL devuelva 200 para no mandarle a Instagram una dirección que todavía da 404.
    """
    if not configured():
        raise RuntimeError("Falta MEDIA_REPO_TOKEN (token para el repositorio de medios)")
    size = video.stat().st_size
    if size > 40 * 1024 * 1024:
        raise RuntimeError(f"El vídeo pesa {size/1e6:.1f} MB; el límite de este camino es 40 MB")
    path = f"media/{name}"
    body = {
        "message": f"Vídeo para Instagram: {name}",
        "content": base64.b64encode(video.read_bytes()).decode("ascii"),
        "branch": "main",
    }
    url = public_url(name)
    # Si el archivo ya está (reintento), no se vuelve a subir: se comprueba si responde.
    if requests.get(url, timeout=30).status_code == 200:
        return url
    r = requests.put(f"{API}/repos/{REPO}/contents/{path}", headers=_headers(), json=body, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"Repositorio de medios respondió {r.status_code}: {r.text[:300]}")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if requests.get(url, timeout=30).status_code == 200:
                return url
        except Exception:
            pass
        time.sleep(5)
    raise RuntimeError(f"La URL pública no respondió en {timeout_s}s: {url}")


def remove(name: str) -> bool:
    """Borra el vídeo del repositorio público (después de publicarlo en Instagram)."""
    if not configured():
        return False
    path = f"media/{name}"
    r = requests.get(f"{API}/repos/{REPO}/contents/{path}", headers=_headers(), timeout=60)
    if r.status_code >= 400:
        return False
    sha = r.json().get("sha")
    if not sha:
        return False
    d = requests.delete(f"{API}/repos/{REPO}/contents/{path}", headers=_headers(),
                        json={"message": f"Ya publicado: {name}", "sha": sha, "branch": "main"}, timeout=60)
    return d.status_code < 400
