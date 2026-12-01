#!/usr/bin/env python3
"""Descarga los feeds de fuentes.json y guarda los candidatos recientes.

Uso:  python3 fetch_feeds.py [dias=10]   ->  work/candidatos.json
Cada candidato: fuente, tema, fecha, titulo, url, descripcion (recortada).
Las URLs de candidatos.json son la "lista blanca de procedencia" que usa
validar_enlaces.py: un enlace que no salga de aquí (o de un dominio oficial) no se envía.
"""
import json, os, re, sys, html, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

BASE = os.path.dirname(os.path.abspath(__file__))
NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}
dias = int(sys.argv[1]) if len(sys.argv) > 1 else 10
corte = datetime.now(timezone.utc) - timedelta(days=dias)
cfg = json.load(open(os.path.join(BASE, "fuentes.json"), encoding="utf-8"))

def limpio(s, n=1200):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()[:n]

out, errores = [], []
for f in cfg["feeds"]:
    try:
        req = urllib.request.Request(f["url"], headers={"User-Agent": "RadarIA/1.0 (+feed reader)"})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=25).read())
    except Exception as ex:
        errores.append(f'{f["nombre"]}: {ex}'); continue
    if root.tag.endswith("feed"):
        for e in root.findall("a:entry", NS):
            d = e.findtext("a:published", namespaces=NS) or e.findtext("a:updated", namespaces=NS)
            dt = datetime.fromisoformat(d.replace("Z", "+00:00"))
            if dt < corte: continue
            link = e.find("a:link", NS).get("href")
            desc = e.findtext("media:group/media:description", namespaces=NS) or e.findtext("a:summary", namespaces=NS) or e.findtext("a:content", namespaces=NS)
            out.append({"fuente": f["nombre"], "tema": f["tema"], "fecha": dt.date().isoformat(),
                        "titulo": e.findtext("a:title", namespaces=NS), "url": link, "descripcion": limpio(desc)})
    else:
        for it in root.iter("item"):
            try: dt = parsedate_to_datetime(it.findtext("pubDate"))
            except Exception: continue
            if dt < corte: continue
            out.append({"fuente": f["nombre"], "tema": f["tema"], "fecha": dt.date().isoformat(),
                        "titulo": it.findtext("title"), "url": it.findtext("link"), "descripcion": limpio(it.findtext("description"))})

out.sort(key=lambda x: x["fecha"], reverse=True)
os.makedirs(os.path.join(BASE, "work"), exist_ok=True)
json.dump({"generado": datetime.now(timezone.utc).isoformat(), "dias": dias, "candidatos": out, "errores": errores},
          open(os.path.join(BASE, "work", "candidatos.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(out)} candidatos de {len(cfg['feeds'])} feeds; errores: {len(errores)}")
for x in errores: print("  !", x)
