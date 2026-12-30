"""Publicación directa en Instagram con la API oficial (Instagram API with Instagram Login).

Cada cuenta de Instagram autoriza una vez y guarda su token (60 días, renovable) en un
secreto de GitHub. No hace falta página de Facebook: el flujo es el login de empresa de
Instagram, con los permisos `instagram_business_basic` y `instagram_business_content_publish`.

Instagram no recibe el archivo: se descarga el vídeo de una URL pública, así que primero se
sube con `hosting.py` y se le pasa esa dirección.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional

import requests

GRAPH = "https://graph.instagram.com"
VERSION = (os.environ.get("IG_API_VERSION") or "v27.0").strip()
AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
TOKEN_URL = "https://api.instagram.com/oauth/access_token"
SCOPES = "instagram_business_basic,instagram_business_content_publish"
CAPTION_LIMIT = 2200


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def channel_key(cfg: dict) -> str:
    """Clave del canal (id o perfil), nunca el nombre visible."""
    ch = cfg.get("channel", {})
    return str(ch.get("id") or ch.get("profile") or ch.get("name") or "")


def token_env_for(channel: str) -> str:
    """Nombre del secreto con el token de la cuenta (bien_contadas -> IG_TOKEN_BIEN_CONTADAS)."""
    return "IG_TOKEN_" + channel.upper().replace("-", "_").replace(" ", "_")


def app_credentials() -> tuple[str, str]:
    return _env("IG_APP_ID"), _env("IG_APP_SECRET")


def token_for(channel: str) -> str:
    tok = _env(token_env_for(channel))
    if tok:
        return tok
    f = Path(".local/ig") / f"{channel}.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return ""


def configured(cfg: dict) -> bool:
    """True si hay app de Meta y token de esta cuenta."""
    ch = cfg.get("channel", {})
    if not ch.get("instagram_direct", True):
        return False
    app_id, app_secret = app_credentials()
    return bool(app_id and app_secret and token_for(channel_key(cfg)))


def authorize_url(state: str, redirect_uri: str) -> str:
    """URL que se abre para que una cuenta dé permiso (el código vuelve a redirect_uri)."""
    app_id, _ = app_credentials()
    return (f"{AUTHORIZE_URL}?client_id={app_id}&redirect_uri={redirect_uri}"
            f"&response_type=code&scope={SCOPES}&state={state}")


def exchange_code(code: str, redirect_uri: str) -> dict:
    """Cambia el código por un token corto (1 h) y luego por uno largo (60 días)."""
    app_id, app_secret = app_credentials()
    r = requests.post(TOKEN_URL, data={
        "client_id": app_id, "client_secret": app_secret, "grant_type": "authorization_code",
        "redirect_uri": redirect_uri, "code": code,
    }, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram (código) respondió {r.status_code}: {r.text[:400]}")
    short = r.json().get("access_token")
    if not short:
        raise RuntimeError(f"Instagram no devolvió token: {r.text[:300]}")
    long_r = requests.get(f"{GRAPH}/access_token", params={
        "grant_type": "ig_exchange_token", "client_secret": app_secret, "access_token": short,
    }, timeout=60)
    if long_r.status_code >= 400:
        raise RuntimeError(f"Instagram (token largo) respondió {long_r.status_code}: {long_r.text[:400]}")
    data = long_r.json()
    data["short_token"] = short
    return data


def refresh(token: str) -> dict:
    """Renueva un token largo otros 60 días (hay que hacerlo antes de que caduque)."""
    r = requests.get(f"{GRAPH}/refresh_access_token", params={
        "grant_type": "ig_refresh_token", "access_token": token,
    }, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram (renovar token) respondió {r.status_code}: {r.text[:400]}")
    return r.json()


def me(token: str) -> dict:
    """Cuenta a la que pertenece el token: id, nombre y tipo."""
    r = requests.get(f"{GRAPH}/{VERSION}/me", params={
        "fields": "user_id,username,name,account_type,followers_count,media_count",
        "access_token": token,
    }, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram (me) respondió {r.status_code}: {r.text[:400]}")
    return r.json()


def create_container(ig_id: str, video_url: str, caption: str, token: str,
                     share_to_feed: bool = True, cover_url: str = "") -> str:
    """Crea el contenedor del reel. Instagram se descarga el vídeo de `video_url`."""
    params = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption[:CAPTION_LIMIT],
        "share_to_feed": "true" if share_to_feed else "false",
        "access_token": token,
    }
    if cover_url:
        params["cover_url"] = cover_url
    r = requests.post(f"{GRAPH}/{VERSION}/{ig_id}/media", data=params, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram (contenedor) respondió {r.status_code}: {r.text[:400]}")
    return r.json()["id"]


def wait_ready(container_id: str, token: str, timeout_s: int = 900, interval: int = 10) -> str:
    """Espera a que Instagram termine de procesar el vídeo (FINISHED) y devuelve el estado."""
    deadline = time.time() + timeout_s
    last = ""
    while time.time() < deadline:
        r = requests.get(f"{GRAPH}/{VERSION}/{container_id}", params={
            "fields": "status_code,status", "access_token": token}, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"Instagram (estado) respondió {r.status_code}: {r.text[:400]}")
        data = r.json()
        last = data.get("status_code") or ""
        if last == "FINISHED":
            return last
        if last in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram no pudo procesar el vídeo: {data.get('status') or last}")
        time.sleep(interval)
    raise RuntimeError(f"Instagram seguía procesando el vídeo a los {timeout_s}s ({last})")


def publish_container(ig_id: str, container_id: str, token: str) -> str:
    """Publica el contenedor ya procesado y devuelve el id del reel."""
    r = requests.post(f"{GRAPH}/{VERSION}/{ig_id}/media_publish", data={
        "creation_id": container_id, "access_token": token}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"Instagram (publicar) respondió {r.status_code}: {r.text[:400]}")
    return r.json()["id"]


def upload(video: Path, caption: str, cfg: dict, video_url: str,
           share_to_feed: bool = True) -> dict:
    """Sube un reel: contenedor, espera a que esté listo y publicación."""
    tok = token_for(channel_key(cfg))
    if not tok:
        raise RuntimeError(f"Falta el secreto {token_env_for(channel_key(cfg))} (token de Instagram)")
    who = me(tok)
    ig_id = str(who.get("user_id") or who.get("id"))
    container = create_container(ig_id, video_url, caption, tok, share_to_feed=share_to_feed)
    wait_ready(container, tok)
    media_id = publish_container(ig_id, container, tok)
    return {"media_id": media_id, "container_id": container, "username": who.get("username"),
            "cuenta": ig_id, "url": video_url}


def dump_tokens(path: Optional[Path] = None) -> None:
    """Guarda los tokens locales en `.local/ig/` (para pruebas desde el ordenador)."""
    d = path or Path(".local/ig")
    d.mkdir(parents=True, exist_ok=True)
    for name, value in os.environ.items():
        if name.startswith("IG_TOKEN_") and value.strip():
            (d / f"{name[len('IG_TOKEN_'):].lower()}.txt").write_text(value.strip(), encoding="utf-8")
