"""Publicación directa en YouTube con la API oficial (sin Upload-Post).

Cada canal autoriza una vez con su propia cuenta de Google y guarda su refresh token
en un secreto de GitHub. Aquí se cambia ese token por un access token y se sube el
vídeo con subida reanudable. Si hay hora de publicación, el vídeo se sube en privado
con `publishAt`, que es como YouTube programa un estreno.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"

CATEGORY_DEFAULT = "24"  # Entertainment


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def channel_key(cfg: dict) -> str:
    """Clave del canal para nombres de secreto y de archivo: el id (o el perfil), nunca el nombre visible.

    Ojo: `name` es el nombre de cara al público («Archivo del Misterio»), y con él los secretos
    salían como YT_REFRESH_ARCHIVO DEL MISTERIO, que no existe: el canal se quedaba sin
    credenciales y la publicación caía en Upload-Post sin avisar.
    """
    ch = cfg.get("channel", {})
    return str(ch.get("id") or ch.get("profile") or ch.get("name") or "")


def token_env_for(channel: str) -> str:
    """Nombre del secreto con el refresh token del canal (bien_contadas -> YT_REFRESH_BIEN_CONTADAS)."""
    return "YT_REFRESH_" + channel.upper().replace("-", "_").replace(" ", "_")


def configured(cfg: dict) -> bool:
    """True si hay credenciales para publicar este canal directamente en YouTube."""
    ch = cfg.get("channel", {})
    if not ch.get("youtube_direct", True):
        return False
    if not (_env("YT_CLIENT_ID") and _env("YT_CLIENT_SECRET")):
        return False
    return bool(_env(token_env_for(channel_key(cfg))))


def access_token(cfg: dict) -> str:
    """Cambia el refresh token del canal por un access token válido una hora."""
    refresh = _env(token_env_for(channel_key(cfg)))
    if not refresh:
        raise RuntimeError(f"Falta el secreto {token_env_for(channel_key(cfg))} (refresh token de YouTube)")
    r = requests.post(TOKEN_URL, data={
        "client_id": _env("YT_CLIENT_ID"),
        "client_secret": _env("YT_CLIENT_SECRET"),
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube (token) respondió {r.status_code}: {r.text[:500]}")
    return r.json()["access_token"]


def _rfc3339(when: datetime) -> str:
    """publishAt va en UTC con Z; una hora sin zona se interpreta como hora de España."""
    if when.tzinfo is None:
        from zoneinfo import ZoneInfo
        when = when.replace(tzinfo=ZoneInfo("Europe/Madrid"))
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload(video: Path, title: str, description: str, tags: list[str], cfg: dict,
           scheduled_at: Optional[datetime] = None, thumb: Optional[Path] = None,
           playlist_id: str = "", hold_private: bool = False) -> dict:
    """Sube el vídeo a YouTube. Con scheduled_at queda programado (privado + publishAt).

    Con hold_private=True se sube en privado y SIN hora: queda esperando revisión, para que
    nadie publique un vídeo que no se ha mirado antes.
    """
    pcfg = cfg["publish"]
    token = access_token(cfg)
    privacy = pcfg.get("youtube_privacy", "public")
    status: dict = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
        "license": "youtube",
    }
    if pcfg.get("label_as_ai", True):
        status["containsSyntheticMedia"] = True
    if hold_private:
        status["privacyStatus"] = "private"
    elif scheduled_at is not None:
        status["privacyStatus"] = "private"
        status["publishAt"] = _rfc3339(scheduled_at)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": [t.lstrip("#") for t in tags][:30],
            "categoryId": str(pcfg.get("youtube_category", CATEGORY_DEFAULT)),
            "defaultLanguage": "es",
            "defaultAudioLanguage": "es",
        },
        "status": status,
    }
    size = video.stat().st_size
    start = requests.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                          headers={
                              "Authorization": f"Bearer {token}",
                              "Content-Type": "application/json; charset=UTF-8",
                              "X-Upload-Content-Type": "video/mp4",
                              "X-Upload-Content-Length": str(size),
                          }, data=json.dumps(body), timeout=120)
    if start.status_code >= 400:
        raise RuntimeError(f"YouTube (inicio de subida) respondió {start.status_code}: {start.text[:1000]}")
    session = start.headers.get("Location")
    if not session:
        raise RuntimeError("YouTube no devolvió la URL de subida")

    with open(video, "rb") as f:
        up = requests.put(session, headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
                          data=f, timeout=3600)
    if up.status_code >= 400:
        raise RuntimeError(f"YouTube (subida) respondió {up.status_code}: {up.text[:1000]}")
    data = up.json()
    vid = data.get("id", "")
    print(f"  YouTube: https://youtube.com/shorts/{vid} ({status['privacyStatus']}"
          f"{' desde ' + status.get('publishAt', '') if status.get('publishAt') else ''})")

    if thumb and Path(thumb).exists():
        try:
            with open(thumb, "rb") as f:
                t = requests.post(THUMB_URL, params={"videoId": vid},
                                  headers={"Authorization": f"Bearer {token}",
                                           "Content-Type": "image/jpeg"}, data=f, timeout=300)
            if t.status_code >= 400:
                print(f"  YouTube: miniatura no aceptada ({t.status_code})")
        except requests.RequestException as e:
            print(f"  YouTube: miniatura falló ({e})")

    if playlist_id:
        try:
            requests.post("https://www.googleapis.com/youtube/v3/playlistItems",
                          params={"part": "snippet"},
                          headers={"Authorization": f"Bearer {token}"},
                          json={"snippet": {"playlistId": playlist_id,
                                            "resourceId": {"kind": "youtube#video", "videoId": vid}}},
                          timeout=120)
        except requests.RequestException as e:
            print(f"  YouTube: lista de reproducción falló ({e})")

    return {"platform": "youtube", "success": True, "post_url": f"https://youtube.com/shorts/{vid}",
            "video_id": vid, "privacy": status["privacyStatus"], "publish_at": status.get("publishAt", ""),
            "scheduled": scheduled_at is not None}


def views(video_ids: list[str], cfg: dict) -> dict:
    """Estadísticas de una lista de vídeos (para el resumen diario)."""
    if not video_ids:
        return {}
    token = access_token(cfg)
    out: dict = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        r = requests.get(VIDEOS_URL, params={"part": "statistics", "id": ",".join(chunk)},
                         headers={"Authorization": f"Bearer {token}"}, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube (estadísticas) respondió {r.status_code}: {r.text[:500]}")
        for item in r.json().get("items", []):
            st = item.get("statistics", {})
            out[item["id"]] = {"views": int(st.get("viewCount", 0) or 0),
                               "likes": int(st.get("likeCount", 0) or 0),
                               "comments": int(st.get("commentCount", 0) or 0)}
    return out


def set_publish_at(video_id: str, when: datetime, cfg: dict) -> dict:
    """Programa un vídeo que ya está subido en privado (revisión superada)."""
    token = access_token(cfg)
    r = requests.put(VIDEOS_URL, params={"part": "status"},
                     headers={"Authorization": f"Bearer {token}"},
                     json={"id": video_id,
                           "status": {"privacyStatus": "private", "publishAt": _rfc3339(when)}},
                     timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube (programar) respondió {r.status_code}: {r.text[:500]}")
    return r.json()


def delete(video_id: str, cfg: dict) -> bool:
    """Borra un vídeo (para retirar una prueba o un vídeo que no debía publicarse)."""
    token = access_token(cfg)
    r = requests.delete(VIDEOS_URL, params={"id": video_id},
                        headers={"Authorization": f"Bearer {token}"}, timeout=60)
    return r.status_code < 300
