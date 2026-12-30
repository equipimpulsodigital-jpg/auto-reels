"""Revisión antes de publicar: lista, aprueba o descarta los vídeos subidos en privado.

Cada vídeo subido con `youtube_review: true` deja un JSON y una hoja de fotogramas en
`state/revision/`. Con `--listar` se ven los pendientes; con `--aprobar <json>` se le pone la hora
de publicación que tenía prevista; con `--descartar <json>` se borra de YouTube.

Uso:
    python -m reels.revisar --listar
    python -m reels.revisar --aprobar state/revision/archivo_del_misterio-ABC123.json
    python -m reels.revisar --descartar state/revision/archivo_del_misterio-ABC123.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import yt_api

DIR = Path("state/revision")


def _cfg(canal: str) -> dict:
    """Configuración mínima para hablar con YouTube con el token de ese canal."""
    return {"channel": {"name": canal}, "publish": {}}


def _records() -> list[Path]:
    return sorted(DIR.glob("*.json")) if DIR.exists() else []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Revisión de vídeos antes de publicarlos")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--listar", action="store_true", help="ver los vídeos pendientes")
    g.add_argument("--aprobar", metavar="JSON", help="programar un vídeo revisado")
    g.add_argument("--descartar", metavar="JSON", help="borrar un vídeo que no debe publicarse")
    args = ap.parse_args(argv)

    if args.listar:
        pend = []
        for f in _records():
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("estado") == "pendiente de revisión":
                pend.append(d)
        if not pend:
            print("No hay vídeos pendientes de revisión.")
            return 0
        for d in pend:
            print(f"{d['canal']}: {d['video_id']} · {d['hora_prevista']} · {d['titulo']}")
            print(f"   hoja: {d.get('hoja')}")
        return 0

    path = Path(args.aprobar or args.descartar)
    d = json.loads(path.read_text(encoding="utf-8"))
    cfg = _cfg(d["canal"])
    vid = d["video_id"]
    if not vid:
        print("El registro no tiene id de vídeo; no se toca nada.")
        return 1

    if args.aprobar:
        when = datetime.fromisoformat(d["hora_prevista"])
        yt_api.set_publish_at(vid, when, cfg)
        d["estado"] = "aprobado"
        d["aprobado_para"] = when.isoformat()
        path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Programado {vid} ({d['canal']}) para {when.isoformat()}")
        return 0

    ok = yt_api.delete(vid, cfg)
    d["estado"] = "descartado" if ok else "error al descartar"
    path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'Borrado' if ok else 'No se pudo borrar'} {vid} ({d['canal']})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
