"""Publicación en TikTok, Instagram Reels y YouTube Shorts mediante la API de Upload-Post."""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import requests

from .config import env
from . import yt_api, hosting, ig_api
if TYPE_CHECKING:  # solo para anotaciones: así «--status» no necesita la animación
    from .script import Part

API = "https://api.upload-post.com/api"


class LimitReached(RuntimeError):
    """No quedan publicaciones en el plan de Upload-Post: no tiene sentido seguir generando vídeos."""


def report(ids: list[str]) -> None:
    """Muestra cómo acabó cada publicación (sin publicar nada). Solo plataforma, resultado, enlace y error."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    for rid in ids:
        for key in ("request_id", "job_id"):
            try:
                r = requests.get(f"{API}/uploadposts/status", headers=headers, params={key: rid}, timeout=60)
                st = r.json()
            except (requests.RequestException, ValueError) as e:
                print(f"  {rid}: error consultando ({e})")
                break
            if r.status_code == 404 or str(st.get("status", "")).lower() == "not_found":
                continue
            state = str(st.get("status", "")).lower()
            print(f"  {rid} ({key}): estado={st.get('status')} {st.get('message') or st.get('error') or ''}")
            if state not in ("completed", "failed", "error", "partial", "partially_completed"):
                print("    (pendiente: aún no es su hora de publicación)")
                break
            for res in st.get("results") or []:
                ok = "OK " if res.get("success") else "ERROR"
                print(f"    [{ok}] {res.get('platform')}: {res.get('post_url') or res.get('url') or ''} "
                      f"{res.get('error_message') or res.get('message') or res.get('error') or ''}"[:600])
            break
        else:
            print(f"  {rid}: Upload-Post no lo encuentra")


# Avisos que ya no se publican (los guiones antiguos en cola aún los llevan)
_DROP = re.compile(r"\s*\(?(Recreaci[oó]n animada basada en hechos reales|Di[aá]logos recreados[^.)\n]*)\.?\)?", re.I)


def _clean(text: str) -> str:
    return _DROP.sub("", text).strip()


def _yt_desc(text: str, limit: int = 4900) -> str:
    """YouTube cuenta el límite de 5000 en bytes UTF-8 (tildes y emojis ocupan más): recorta por bytes, a final de línea."""
    b = (text or "").encode("utf-8")
    if len(b) <= limit:
        return text
    cut = b[:limit].decode("utf-8", "ignore")
    return cut[:cut.rfind("\n")] if "\n" in cut[limit // 2:] else cut


def publish_youtube(video: Path, title: str, description: str, tags: list[str], cfg: dict, key: str,
                    scheduled_at: Optional[datetime] = None, thumb: Optional[Path] = None) -> dict:
    """Vídeo largo solo en YouTube (recopilaciones), programado a la hora indicada."""
    pcfg = cfg["publish"]
    if yt_api.configured(cfg):  # API oficial de YouTube, sin pasar por Upload-Post
        return {"success": True,
                "youtube": yt_api.upload(video, title[:100], _yt_desc(description), list(tags), cfg,
                                         scheduled_at=scheduled_at, thumb=thumb)}
    ai = "true" if pcfg.get("label_as_ai", False) else "false"
    fields = [("user", cfg["channel"]["profile"]), ("platform[]", "youtube"), ("title", title[:100]),
              ("youtube_title", title[:100]), ("youtube_description", _yt_desc(description)),
              ("privacyStatus", pcfg.get("youtube_privacy", "public")), ("selfDeclaredMadeForKids", "false"),
              ("containsSyntheticMedia", ai), ("defaultLanguage", "es"), ("defaultAudioLanguage", "es"),
              ("external_id", key)]
    fields += [("tags[]", t) for t in tags]
    if scheduled_at is not None:
        fields += [("scheduled_date", scheduled_at.strftime("%Y-%m-%dT%H:%M:%S")),
                   ("timezone", pcfg.get("timezone", "Europe/Madrid"))]
    else:
        fields.append(("async_upload", "true"))
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}", "Idempotency-Key": key}
    files = {"video": (video.name, open(video, "rb"), "video/mp4")}
    if thumb and thumb.exists():
        files["thumbnail"] = (thumb.name, open(thumb, "rb"), "image/jpeg")
    try:
        r = requests.post(f"{API}/upload", headers=headers, data=fields, files=files, timeout=3600)
    finally:
        for f in files.values():
            f[1].close()
    if r.status_code >= 400:
        raise RuntimeError(f"Upload-Post respondió {r.status_code}: {r.text[:1000]}")
    result = r.json()
    print("  Upload-Post:", json.dumps(result, ensure_ascii=False)[:800])
    return result


def list_accounts(profile: str) -> None:
    """Cuentas conectadas a un perfil de Upload-Post, con su enlace público."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    r = requests.get(f"{API}/uploadposts/users/{profile}", headers=headers, timeout=60)
    if r.status_code >= 400:
        print(f"  {profile}: error {r.status_code} {r.text[:200]}")
        return
    data = r.json()
    prof = data.get("profile") or data.get("user") or data
    accounts = prof.get("social_accounts") or {}
    for platform, acc in sorted(accounts.items()):
        if not isinstance(acc, dict) or not acc:
            continue
        handle = (acc.get("handle") or "").lstrip("@")
        uid = acc.get("username") or ""
        url = {"instagram": f"https://www.instagram.com/{handle}/" if handle else "",
               "tiktok": f"https://www.tiktok.com/@{handle}" if handle else "",
               "youtube": f"https://www.youtube.com/@{handle}" if handle else f"https://www.youtube.com/channel/{uid}",
               "facebook": f"https://www.facebook.com/{uid}" if uid else ""}.get(platform, "")
        warn = "  ⚠ hay que reconectarla" if acc.get("reauth_required") else ""
        print(f"  {platform:10} {acc.get('display_name') or ''} (@{handle}) {url}{warn}")


_AI_FLAGS = ("is_aigc", "containsSyntheticMedia", "is_ai_generated", "made_with_ai",
             "facebook_is_ai_generated", "threads_is_made_with_ai")


def unlabel_scheduled(profile: str) -> None:
    """Quita la etiqueta de IA y el aviso de recreación de las publicaciones ya programadas del perfil."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    r = requests.get(f"{API}/uploadposts/schedule", headers=headers,
                     params={"profile_username": profile, "limit": 100}, timeout=60)
    r.raise_for_status()
    jobs = r.json().get("scheduled_posts") or []
    print(f"  {len(jobs)} publicaciones programadas en {profile}")

    def clean(v):
        if isinstance(v, str):
            return _clean(v) if _DROP.search(v) else v
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return v

    for job in jobs:
        jid = job.get("job_id")
        if job.get("profile_username") not in (None, profile):
            continue
        fields = dict(job.get("fields") or {})
        for k in _AI_FLAGS:
            if k in fields or k in ("is_aigc", "containsSyntheticMedia", "is_ai_generated"):
                fields[k] = False
        body = {"fields": clean(fields)}
        for k in ("caption", "description", "title"):
            if isinstance(job.get(k), str) and _DROP.search(job[k]):
                body["caption" if k == "description" else k] = _clean(job[k])
        if job.get("platform_content"):
            body["platform_content"] = clean(job["platform_content"])
        resp = requests.patch(f"{API}/uploadposts/schedule/{jid}", headers=headers, json=body, timeout=60)
        ok = resp.status_code < 300
        print(f"  [{'OK ' if ok else 'ERROR'}] {job.get('scheduled_date')} {jid}"
              + ("" if ok else f" → {resp.status_code} {resp.text[:200]}"))


REVISION_DIR = Path("state/revision")


def _review_record(video: Path, cfg: dict, video_id: str, scheduled_at: datetime, script: Part,
                   plataforma: str = "youtube") -> None:
    """Deja el vídeo subido en privado y apunta lo necesario para revisarlo antes de programarlo.

    Genera una hoja de fotogramas (para mirar el vídeo de verdad, no el nombre del archivo) y un
    JSON con el id, el canal y la hora prevista. Nada se publica hasta que esa hoja se aprueba.
    """
    ch = yt_api.channel_key(cfg)
    REVISION_DIR.mkdir(parents=True, exist_ok=True)
    base = REVISION_DIR / f"{ch}-{video_id or 'sin-id'}"
    sheet = base.with_suffix(".jpg")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
             "-vf", "select='eq(n\\,0)+eq(n\\,45)+eq(n\\,90)+eq(n\\,135)',scale=270:-1,tile=2x2",
             "-frames:v", "1", str(sheet)], check=True, timeout=120)
    except Exception as e:  # la hoja es una ayuda; si falla, el vídeo se queda igualmente en privado
        print(f"  Revisión: no se pudo generar la hoja de fotogramas ({e})")
    record = {
        "canal": ch,
        "plataforma": plataforma,
        "video_id": video_id,
        "titulo": script.youtube_title[:100],
        "hora_prevista": scheduled_at.isoformat(),
        "video": str(video),
        "hoja": str(sheet) if sheet.exists() else None,
        "estado": ("publicado en Instagram, pendiente de mirar" if plataforma == "instagram"
                   else "pendiente de revisión"),
    }
    (base.with_suffix(".json")).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    if plataforma == "instagram":
        print(f"  Revisión: reel {video_id} ya publicado en Instagram, pendiente de mirar ({sheet.name})")
    else:
        print(f"  Revisión: {video_id} subido en privado, pendiente de mirar ({sheet.name})")


def _hashtags(script: Part, brand: str = "") -> str:
    tags = ["#" + t.lstrip("#").replace(" ", "") for t in script.hashtags][:6]
    if brand and brand.lower() not in (t.lower() for t in tags):
        tags.append(brand)
    return " ".join(tags)


def _caption(script: Part, total_parts: int = 1, book: bool = False, brand: str = "", tag_line: str = "") -> str:
    tags = _hashtags(script, brand)
    follow = f"\n\nSígueme para la parte {script.part_number + 1}" if script.part_number < total_parts else \
        (f"\n\n{tag_line}" if tag_line else "")
    books = "\n\n📚 El libro de esta historia, en el enlace de mi perfil." if book else ""
    return f"{_clean(script.caption)}{follow}{books}\n\n{tags}".strip()


def publish(video: Path, script: Part, cfg: dict, idempotency_key: str, total_parts: int = 1,
            scheduled_at: Optional[datetime] = None, book: bool = False, tag_line: str = "",
            playlist_id: str = "") -> dict:
    """Publica ya o, con scheduled_at, deja la publicación programada en Upload-Post a esa hora exacta."""
    pcfg, ch = cfg["publish"], cfg["channel"]
    platforms = ch["platforms"]
    ai = "true" if pcfg.get("label_as_ai", True) else "false"
    brand = cfg["channel"].get("hashtag", "")
    caption = _caption(script, total_parts, book and bool(cfg["channel"].get("links_page", True)), brand, tag_line)

    # YouTube va directo con su API si el canal tiene credenciales; el resto sigue en Upload-Post.
    direct_yt = "youtube" in platforms and yt_api.configured(cfg)
    if "youtube" in platforms and not direct_yt:
        # Antes, sin credenciales, el canal caía en Upload-Post (de pago y en pausa) y las franjas
        # se perdían sin decir por qué. Mejor parar aquí con el motivo claro.
        raise RuntimeError(f"YouTube directo sin configurar para {yt_api.channel_key(cfg)}: "
                           f"falta el secreto {yt_api.token_env_for(yt_api.channel_key(cfg))}")
    yt_result: Optional[dict] = None
    if direct_yt:
        follow = (f"\n\n▶ Sígueme para la parte {script.part_number + 1}." if script.part_number < total_parts else "")
        if not follow and tag_line:
            follow = f"\n\n▶ {tag_line}"
        desc = f"{_clean(script.youtube_description)}{follow}\n\n{_hashtags(script, brand)}"
        cover = video.parent / "portada.jpg"
        revisar = bool(pcfg.get("youtube_review", True))
        yt_result = yt_api.upload(
            video, script.youtube_title[:100], _yt_desc(desc),
            [t.lstrip("#") for t in script.hashtags], cfg,
            scheduled_at=None if revisar else scheduled_at,
            thumb=cover if (cover.exists() and pcfg.get("youtube_thumbnail", False)) else None,
            playlist_id=playlist_id, hold_private=revisar)
        if revisar and scheduled_at is not None:
            _review_record(video, cfg, (yt_result or {}).get("video_id") or
                           (yt_result or {}).get("id", ""), scheduled_at, script)
        platforms = [p for p in platforms if p != "youtube"]

    # Instagram también va directo con su API oficial si la cuenta está conectada: se deja el vídeo
    # en una URL pública, Instagram se lo descarga y se publica el reel. La revisión es DESPUÉS de
    # publicar (Joan lo aceptó así): se mira la hoja de fotogramas y, si el vídeo no es el suyo, se
    # borra a mano, porque la API no permite borrar.
    ig_result: Optional[dict] = None
    if "instagram" in platforms and ig_api.configured(cfg) and hosting.configured():
        name = f"{ch['name']}-{idempotency_key}.mp4"
        url = hosting.upload(video, name)
        try:
            ig_result = ig_api.upload(video, caption, cfg, url)
        finally:
            hosting.remove(name)
        if pcfg.get("instagram_review", True):
            _review_record(video, cfg, (ig_result or {}).get("media_id", ""),
                           scheduled_at or datetime.now(timezone.utc), script, plataforma="instagram")
        platforms = [p for p in platforms if p != "instagram"]

    if not platforms:  # canal solo de YouTube (o YouTube + Instagram ya hechos): sin Upload-Post
        results = [r for r in (yt_result, ig_result) if r]
        return {"success": True, "youtube": yt_result, "instagram": ig_result,
                "final_status": {"status": "scheduled" if scheduled_at is not None else "completed",
                                 "results": results}}

    fields: list[tuple[str, str]] = [("user", ch["profile"]), ("title", script.youtube_title[:100])]
    fields += [("platform[]", p) for p in platforms]
    fields.append(("external_id", idempotency_key))
    if scheduled_at is not None:
        fields += [("scheduled_date", scheduled_at.strftime("%Y-%m-%dT%H:%M:%S")),
                   ("timezone", pcfg.get("timezone", "Europe/Madrid"))]
    else:
        # Modo síncrono: la propia subida espera al resultado (1 sola llamada por publicación).
        fields.append(("async_upload", "false"))
    if "tiktok" in platforms:
        fields += [("tiktok_title", caption[:2200]), ("is_aigc", ai)]
    if "instagram" in platforms:
        fields += [("instagram_title", caption[:2200]), ("media_type", "REELS"),
                   ("share_to_feed", "true"), ("is_ai_generated", ai)]
    if "youtube" in platforms:
        # YouTube lleva su propia descripción (pensada para el buscador), no la de Instagram repetida
        follow = (f"\n\n▶ Sígueme para la parte {script.part_number + 1}." if script.part_number < total_parts else "")
        if not follow and tag_line:
            follow = f"\n\n▶ {tag_line}"
        desc = f"{_clean(script.youtube_description)}{follow}\n\n{_hashtags(script, brand)}"
        fields += [("youtube_title", script.youtube_title[:100]), ("youtube_description", _yt_desc(desc)),
                   ("privacyStatus", pcfg.get("youtube_privacy", "public")),
                   ("selfDeclaredMadeForKids", "false"), ("containsSyntheticMedia", ai)]
        fields += [("tags[]", t.lstrip("#")) for t in script.hashtags]
        if playlist_id:  # la docs usa los dos nombres: se mandan ambos
            fields += [("youtube_playlist_id", playlist_id), ("playlist_id", playlist_id)]

    first = (getattr(script, "first_comment", "") or "").strip()
    if first and any(p in platforms for p in ("instagram", "youtube")):  # TikTok no lo admite
        fields.append(("first_comment", first[:500]))

    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}", "Idempotency-Key": idempotency_key}
    files = {"video": (video.name, open(video, "rb"), "video/mp4")}
    cover = video.parent / "portada.jpg"
    if cover.exists():  # portada diseñada: Instagram, TikTok y (si el canal está verificado) YouTube
        if "instagram" in platforms:
            files["cover_image"] = (cover.name, open(cover, "rb"), "image/jpeg")
        if "tiktok" in platforms:
            files["tiktok_cover_image"] = (cover.name, open(cover, "rb"), "image/jpeg")
        if "youtube" in platforms and pcfg.get("youtube_thumbnail", False):
            files["thumbnail"] = (cover.name, open(cover, "rb"), "image/jpeg")
    try:
        r = requests.post(f"{API}/upload", headers=headers, data=fields, files=files, timeout=1200)
    finally:
        for f in files.values():
            f[1].close()
    if r.status_code == 429 and "limit" in r.text:
        raise LimitReached(f"Upload-Post: límite del plan alcanzado ({r.text[:300]})")
    if r.status_code >= 400:
        raise RuntimeError(f"Upload-Post respondió {r.status_code}: {r.text[:2000]}")
    result = r.json()
    print("  Upload-Post:", json.dumps(result, ensure_ascii=False)[:1500])

    if scheduled_at is not None:
        ok = bool(result.get("success", True)) and bool(result.get("job_id") or result.get("request_id"))
        result["final_status"] = {"status": "scheduled" if ok else "failed", "results": []}
        if yt_result:
            result["final_status"]["results"].append(yt_result)
            result["youtube"] = yt_result
        return result

    request_id = result.get("request_id")
    # Si Upload-Post pasa la subida a segundo plano (tarda demasiado), se espera a la confirmación final.
    if request_id and not result.get("results"):
        result["final_status"] = wait_for_status(request_id, headers, interval=45)
    else:
        result["final_status"] = _sync_status(result)
    if yt_result:
        fs = result.get("final_status") or {}
        fs.setdefault("results", []).append(yt_result)
        result["final_status"] = fs
        result["youtube"] = yt_result
    return result


def _sync_status(result: dict) -> dict:
    """Traduce la respuesta síncrona al mismo formato que la consulta de estado."""
    res = result.get("results") or {}
    items = res.items() if isinstance(res, dict) else [(r.get("platform"), r) for r in res]
    rows = []
    for platform, r in items:
        r = r if isinstance(r, dict) else {}
        ok = bool(r.get("success", result.get("success")))
        rows.append({"platform": platform, "success": ok,
                     "post_url": r.get("url") or r.get("post_url"), "message": r.get("error") or r.get("message")})
        print(f"  [{'OK ' if ok else 'ERROR'}] {platform}: {rows[-1]['post_url'] or rows[-1]['message'] or ''}")
    if not rows:
        return {"status": "completed" if result.get("success") else "failed", "results": []}
    return {"status": "completed", "results": rows}


def wait_for_status(request_id: str, headers: dict, timeout_s: int = 900, interval: int = 20) -> dict:
    """Consulta el estado hasta que termina (TikTok e Instagram procesan el vídeo en segundo plano)."""
    deadline = time.time() + timeout_s
    status: dict = {}
    while time.time() < deadline:
        time.sleep(interval)
        try:
            r = requests.get(f"{API}/uploadposts/status", headers=headers,
                             params={"request_id": request_id}, timeout=60)
            status = r.json()
        except (requests.RequestException, ValueError) as e:
            print(f"  estado: error consultando ({e}), reintento")
            continue
        state = str(status.get("status", "")).lower()
        print(f"  estado: {state or json.dumps(status, ensure_ascii=False)[:300]}")
        if state in {"completed", "failed", "not_found"}:
            break
    for res in status.get("results") or []:
        ok = "OK " if res.get("success") else "ERROR"
        print(f"  [{ok}] {res.get('platform')}: {res.get('post_url') or res.get('message') or ''}")
    return status


RETRYABLE = ("rate limit", "retry", "temporar", "timeout", "timed out", "try again", "internal", "503", "502", "500",
             "unavailable", "quota")


def post_results(rid: str) -> list[dict] | None:
    """Resultado por red de una publicación ya hecha (None si aún no se ha publicado o no se encuentra)."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    for key in ("job_id", "request_id"):
        try:
            r = requests.get(f"{API}/uploadposts/status", headers=headers, params={key: rid}, timeout=60)
            st = r.json()
        except (requests.RequestException, ValueError):
            return None
        if r.status_code == 404 or str(st.get("status", "")).lower() == "not_found":
            continue
        if str(st.get("status", "")).lower() not in ("completed", "failed", "error", "partial", "partially_completed"):
            return None
        return st.get("results") or []
    return None


def failed_platforms(result: dict) -> list[str]:
    status = result.get("final_status") or {}
    if status and str(status.get("status")).lower() not in {"completed", "scheduled"}:
        return [str(status.get("status"))]
    return [r.get("platform", "?") for r in status.get("results") or [] if not r.get("success")]


_METRICS = {"views": ("views", "view_count", "video_views", "plays", "play_count", "impressions", "reach"),
            "likes": ("likes", "like_count", "likes_count"),
            "comments": ("comments", "comment_count", "comments_count"),
            "shares": ("shares", "share_count", "shares_count")}


def _metrics(obj) -> dict:
    """Busca en la respuesta (sea cual sea su forma) visualizaciones, me gusta, comentarios y compartidos."""
    found = {k: 0 for k in _METRICS}

    def walk(o):
        if isinstance(o, dict):
            for key, val in o.items():
                kl = str(key).lower()
                for m, names in _METRICS.items():
                    if kl in names and isinstance(val, (int, float)):
                        found[m] = max(found[m], int(val))
                walk(val)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(obj)
    return found


_ACCOUNT: dict = {}  # últimos datos de cada cuenta vistos en las estadísticas (por red)


def post_stats(request_id: str, show_raw: bool = False) -> dict | None:
    """Estadísticas de una publicación (todas sus redes): {"instagram": {"views": .., ...}, ...}."""
    import time as _t
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    for attempt in range(5):  # Upload-Post limita las consultas por minuto: espera lo que pide y repite
        r = requests.get(f"{API}/uploadposts/post-analytics/{request_id}", headers=headers, timeout=60)
        if r.status_code != 429:
            break
        try:
            wait = float(r.json().get("retry_after_seconds") or 30)
        except ValueError:
            wait = 30
        _t.sleep(min(wait, 75) + attempt * 5)
    _t.sleep(1.5)  # sin ráfagas: las cinco marcas consultan a la vez
    if show_raw:  # estructura de la respuesta (sin los textos largos), para revisar de dónde sale cada cifra
        try:
            def slim(o):
                if isinstance(o, dict):
                    return {k: slim(v) for k, v in o.items() if not (isinstance(v, str) and len(v) > 60)}
                if isinstance(o, list):
                    return [slim(x) for x in o[:3]]
                return o
            print("  respuesta de ejemplo:", r.status_code, json.dumps(slim(r.json()), ensure_ascii=False)[:6000])
        except ValueError:
            print("  respuesta de ejemplo:", r.status_code, r.text[:1500])
    if r.status_code >= 400:
        print(f"  sin estadísticas ({r.status_code}) {request_id[:8]}: {r.text[:160]}")
        return None
    data = r.json()
    out = {}
    container = data.get("platforms") or data.get("results") or data.get("analytics") or data
    if isinstance(container, dict):
        for platform in ("instagram", "youtube", "tiktok", "facebook"):
            if platform in container:
                pdata = container[platform] or {}
                # solo las cifras del vídeo: la respuesta también trae totales de la cuenta (profile_snapshot_*)
                pm = pdata.get("post_metrics") if isinstance(pdata, dict) else None
                if pm is None and isinstance(pdata, dict):
                    pm = {k: v for k, v in pdata.items() if not str(k).startswith("profile_snapshot")}
                m = {"views": int(pm.get("views") or pm.get("plays") or pm.get("video_views") or 0),
                     "likes": int(pm.get("likes") or 0), "comments": int(pm.get("comments") or 0),
                     "shares": int(pm.get("shares") or 0)} if isinstance(pm, dict) else _metrics(pm)
                if isinstance(pm, dict):  # retención: cuánto se ve cada vídeo (lo que más pesa para que lo repartan)
                    aw = pm.get("avg_watch_seconds") or pm.get("average_time_watched") or \
                        pm.get("average_view_duration_seconds")
                    if aw:
                        m["avg_watch_s"] = round(float(aw), 1)
                    if pm.get("full_video_watched_rate") is not None:  # TikTok: fracción que lo ve entero
                        m["finish_pct"] = round(float(pm["full_video_watched_rate"]) * 100, 1)
                    if pm.get("average_view_percentage") is not None:  # YouTube: % medio visto
                        m["view_pct"] = round(float(pm["average_view_percentage"]), 1)
                    if pm.get("reels_skip_rate") is not None:  # Instagram: % que lo pasa en los primeros segundos
                        m["skip_pct"] = round(float(pm["reels_skip_rate"]), 1)
                    if pm.get("new_followers") is not None:
                        m["new_followers"] = int(pm["new_followers"] or 0)
                if isinstance(pm, dict):
                    for k in ("saves", "reach"):
                        if pm.get(k) is not None:
                            m[k] = int(pm.get(k) or 0)
                out[platform] = m
                snap = pdata.get("profile_snapshot_latest") if isinstance(pdata, dict) else None
                if isinstance(snap, dict):  # datos de la cuenta (seguidores, alcance...), no del vídeo
                    _ACCOUNT[platform] = {k: snap.get(k) for k in ("followers", "reach", "views", "impressions", "profileViews")
                                          if snap.get(k) is not None}
    elif isinstance(container, list):
        for item in container:
            if isinstance(item, dict) and item.get("platform"):
                out[str(item["platform"]).lower()] = _metrics(item)
    if not out:
        out["total"] = _metrics(data)
    return out


def _post_extra(endpoint: str, fields: list, files: dict, key: str) -> dict:
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}", "Idempotency-Key": key}
    try:
        r = requests.post(f"{API}/{endpoint}", headers=headers, data=fields, files=files, timeout=600)
    finally:
        for f in files.values():
            f[1].close()
    if r.status_code >= 400:
        raise RuntimeError(f"Upload-Post respondió {r.status_code}: {r.text[:600]}")
    result = r.json()
    print("  Upload-Post:", json.dumps(result, ensure_ascii=False)[:600])
    return result


def publish_story(video: Path, cfg: dict, key: str, scheduled_at: datetime) -> dict:
    """El mismo vídeo como historia de Instagram (24 h), programada un rato después del reel."""
    fields = [("user", cfg["channel"]["profile"]), ("platform[]", "instagram"), ("media_type", "STORIES"),
              ("title", "story"), ("external_id", key),
              ("scheduled_date", scheduled_at.strftime("%Y-%m-%dT%H:%M:%S")),
              ("timezone", cfg["publish"].get("timezone", "Europe/Madrid"))]
    return _post_extra("upload", fields, {"video": (video.name, open(video, "rb"), "video/mp4")}, key)


def publish_carousel(images: list[Path], car, cfg: dict, key: str, scheduled_at: datetime,
                     platforms: list[str]) -> dict:
    """Carrusel de imágenes en Instagram y en TikTok (modo foto, con música automática)."""
    brand = cfg["channel"].get("hashtag", "")
    tags = ["#" + t.lstrip("#").replace(" ", "") for t in car.hashtags][:6]
    if brand and brand.lower() not in (t.lower() for t in tags):
        tags.append(brand)
    auto = cfg["publish"].get("autodm") or {}
    dm = (f"\n\n💬 Comenta {auto.get('keyword', 'GUIA')} y te envío por privado todas las guías."
          if auto.get("enabled") else "")
    caption = f"{car.caption.strip()}{dm}\n\n{' '.join(tags)}"
    fields: list = [("user", cfg["channel"]["profile"]), ("title", car.title[:90]),
                    ("description", caption[:2200]), ("external_id", key),
                    ("scheduled_date", scheduled_at.strftime("%Y-%m-%dT%H:%M:%S")),
                    ("timezone", cfg["publish"].get("timezone", "Europe/Madrid"))]
    fields += [("platform[]", p) for p in platforms]
    if "instagram" in platforms:
        fields += [("media_type", "IMAGE")]
    if "tiktok" in platforms:
        fields += [("tiktok_title", car.title[:90]), ("tiktok_description", caption[:4000]),
                   ("auto_add_music", "true"), ("photo_cover_index", "0")]
    files = [("photos[]", (p.name, open(p, "rb"), "image/jpeg")) for p in images]
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}", "Idempotency-Key": key}
    try:
        r = requests.post(f"{API}/upload_photos", headers=headers, data=fields, files=files, timeout=600)
    finally:
        for _, f in files:
            f[1].close()
    if r.status_code >= 400:
        raise RuntimeError(f"Upload-Post respondió {r.status_code}: {r.text[:600]}")
    result = r.json()
    print("  Upload-Post:", json.dumps(result, ensure_ascii=False)[:600])
    return result


def ensure_autodm(cfg: dict) -> bool:
    """Regla de Instagram de la marca: quien comenta la palabra clave recibe un DM con el enlace a las guías.
    Si ya existe una regla con esa palabra, no hace nada (Upload-Post no permite editarlas: se borra y se crea)."""
    ch = cfg["channel"]
    auto = cfg["publish"].get("autodm") or {}
    if not auto.get("enabled") or "instagram" not in ch["platforms"]:
        print("AutoDM desactivado para esta marca.")
        return True
    kw = auto.get("keyword", "GUIA")
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    r = requests.get(f"{API}/uploadposts/autodms/rules", headers=headers,
                     params={"profile_username": ch["profile"]}, timeout=60)
    print(f"  reglas actuales: {r.status_code} {r.text[:600]}")
    if r.status_code < 300:
        for rule in r.json().get("rules") or []:
            if kw.lower() in [k.lower() for k in rule.get("trigger_keywords") or []]:
                print(f"  Ya existe la regla «{kw}» ({rule.get('rule_id')}, {rule.get('status')}).")
                return True
    url = f"{auto.get('base_url', '').rstrip('/')}/{ch['id']}/#guias"
    body = {"profile_username": ch["profile"], "triggers": ["comment"], "trigger_keywords": [kw],
            "reply_message": ch.get("autodm_message") or auto.get("message", "¡Aquí tienes todas las guías! 👇"),
            "buttons": [{"title": auto.get("button", "Ver las guías"), "url": url}],
            "per_user_cooldown_hours": int(auto.get("cooldown_hours", 24))}
    r = requests.post(f"{API}/uploadposts/autodms/rules", headers=headers, json=body, timeout=60)
    print(f"  crear regla «{kw}» → {url}: {r.status_code} {r.text[:600]}")
    return r.status_code < 300


def ensure_playlist(cfg: dict, fmt: str) -> str:
    """Id de la lista de YouTube del formato (la crea si no existe). Se guarda en data/<marca>/playlists.json."""
    from .config import channel_data
    title = (cfg["channel"].get("playlists") or {}).get(fmt)
    if not title:
        return ""
    path = channel_data(cfg) / "playlists.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if cache.get(fmt, {}).get("title") == title:
        return cache[fmt]["id"]
    user = cfg["channel"]["profile"]
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    pid = ""
    r = requests.get(f"{API}/uploadposts/youtube/playlists", headers=headers,
                     params={"user": user, "max_results": 50}, timeout=60)
    if r.status_code < 300:
        for it in r.json().get("items") or []:
            if (it.get("snippet") or {}).get("title", "").strip().lower() == title.lower():
                pid = it.get("id", "")
    if not pid:
        desc = f"{title}. {cfg['channel'].get('tagline', '')} Un vídeo nuevo cada día."
        r = requests.post(f"{API}/uploadposts/youtube/playlists", headers=headers, timeout=60,
                          json={"user": user, "title": title[:150], "description": _yt_desc(desc),
                                "privacy_status": "public", "default_language": "es"})
        print(f"  lista de YouTube «{title}»: {r.status_code} {r.text[:300]}")
        if r.status_code < 300:
            pid = ((r.json().get("playlist") or {}).get("id")) or ""
    if pid:
        cache[fmt] = {"id": pid, "title": title}
        path.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return pid


def start_reply_monitor(cfg: dict, platform: str, post_id: str) -> dict:
    """Upload-Post contesta en público a cada comentario de ese vídeo (rota entre las frases de la marca)."""
    msgs = list(cfg["channel"].get("comment_replies") or [])[:5]
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    body = {"platform": platform, "post_id": post_id, "profile_username": cfg["channel"]["profile"],
            "reply_message": msgs[0], "reply_messages": msgs[1:], "monitoring_interval": 15}
    r = requests.post(f"{API}/uploadposts/autodms/start", headers=headers, json=body, timeout=60)
    print(f"  respuestas en {platform} ({post_id}): {r.status_code} {r.text[:300]}")
    try:
        return {"ok": r.status_code < 300, **r.json()}
    except ValueError:
        return {"ok": False, "error": r.text[:300]}


def scheduled_jobs(profile: str) -> list[dict]:
    """Publicaciones de este perfil que siguen programadas en Upload-Post."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    r = requests.get(f"{API}/uploadposts/schedule", headers=headers,
                     params={"profile_username": profile, "limit": 100}, timeout=60)
    r.raise_for_status()
    jobs = r.json().get("scheduled_posts") or []
    return [j for j in jobs if j.get("job_id") and j.get("profile_username") in (None, profile)]


def cancel_scheduled(job_id: str) -> bool:
    """Borra de Upload-Post una publicación programada (todavía no publicada)."""
    headers = {"Authorization": f"Apikey {env('UPLOAD_POST_API_KEY')}"}
    r = requests.delete(f"{API}/uploadposts/schedule/{job_id}", headers=headers, timeout=60)
    print(f"  Upload-Post: {r.status_code} {r.text[:300]}")
    return r.status_code < 300
