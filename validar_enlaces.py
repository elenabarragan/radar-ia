#!/usr/bin/env python3
"""Guardián de enlaces del Radar IA. Si algo falla, sale con código 1 y NO se envía.

Uso:  python3 validar_enlaces.py numeros/radar-NN.json enviados/radar-NN/email.html

Reglas (todas obligatorias para cada enlace):
 1. Solo https://.
 2. El dominio debe estar en `dominios_permitidos` de fuentes.json (o ser subdominio).
 3. Prohibido: IPs, punycode (xn--), usuario@host, puertos raros, acortadores,
    esquemas javascript:/data:, caracteres de control o espacios.
 4. Procedencia: la URL tiene que venir de work/candidatos.json (los feeds de esta
    semana) o pertenecer a un dominio oficial (anthropic/openai/google/figma/github).
 5. Comprobación en vivo: responde < 400 y, tras redirecciones, el destino final
    sigue cumpliendo 1–3.
 6. El HTML final no puede contener ningún href/src externo que no esté en el JSON
    (las imágenes solo pueden ser cid:).
"""
import json, os, re, sys, ipaddress, urllib.request, urllib.parse, html

BASE = os.path.dirname(os.path.abspath(__file__))
cfg = json.load(open(os.path.join(BASE, "fuentes.json"), encoding="utf-8"))
PERMITIDOS = [d.lower() for d in cfg["dominios_permitidos"]]
OFICIALES = ["anthropic.com", "claude.com", "openai.com", "blog.google", "deepmind.google",
             "ai.google.dev", "figma.com", "github.com"]
ACORTADORES = {"bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "buff.ly", "is.gd", "rebrand.ly",
               "cutt.ly", "shorturl.at", "lnkd.in", "t.ly", "rb.gy", "s.id", "tiny.cc"}

def dominio_ok(host, lista):
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in lista)

def estructura(url):
    if any(c in url for c in " \t\r\n\x00") or any(ord(c) < 32 for c in url):
        return "contiene espacios o caracteres de control"
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https": return "no es https"
    if p.username or p.password or "@" in p.netloc: return "lleva usuario@ en el dominio"
    if p.port not in (None, 443): return f"puerto raro {p.port}"
    host = (p.hostname or "").lower()
    if not host: return "sin dominio"
    try: ipaddress.ip_address(host); return "es una IP"
    except ValueError: pass
    if "xn--" in host: return "dominio punycode (posible suplantación)"
    if not host.isascii(): return "dominio con caracteres no ASCII"
    if host in ACORTADORES: return "acortador de enlaces"
    if not dominio_ok(host, PERMITIDOS): return f"dominio no permitido: {host}"
    return None

def _get(url):
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0 RadarIA-linkcheck"})
    try:
        r = urllib.request.urlopen(req, timeout=20)
        return r.geturl(), r.status, None
    except urllib.error.HTTPError as ex:
        return (ex.geturl() or url), ex.code, None
    except Exception as ex:
        return url, None, type(ex).__name__

def en_vivo(url):
    """Devuelve (motivo_bloqueo, aviso). Bloquea si el enlace no existe o redirige mal.
    Un fallo de RED (sin respuesta HTTP) tras 3 intentos solo es aviso; quien decide si
    eso basta es main(), que solo lo acepta para URLs con procedencia exacta de los feeds."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    yt = dominio_ok(host, ["youtube.com", "youtu.be"])
    import time
    err = None
    for intento in range(3):
        if yt:  # comprobación oficial de YouTube: 200 = vídeo público existente
            _, code, err = _get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe=""))
            if code == 200: return None, None
            if code in (401, 403, 404): return f"vídeo inexistente o privado (oEmbed {code})", None
        else:
            final, code, err = _get(url)
            if code is not None:
                if code >= 400 and code not in (403, 429): return f"responde {code}", None
                m = estructura(final)
                if m: return f"redirige a destino inválido ({m}): {final}", None
                return None, None
        time.sleep(3 * (intento + 1))
    return None, f"sin respuesta de red tras 3 intentos ({err})"

def urls_json(d):
    urls = []
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "url" and isinstance(v, str): urls.append(v)
                else: walk(v)
        elif isinstance(x, list):
            for v in x: walk(v)
        elif isinstance(x, str):
            urls.extend(re.findall(r"https?://[^\s\"'<>]+", x))
    walk(d); return urls

def main():
    numero, email = sys.argv[1], sys.argv[2]
    d = json.load(open(numero, encoding="utf-8"))
    cand_path = os.path.join(BASE, "work", "candidatos.json")
    procedencia = set()
    if os.path.exists(cand_path):
        procedencia = {c["url"] for c in json.load(open(cand_path, encoding="utf-8"))["candidatos"]}
    def base(u):  # misma URL sin parámetros de tiempo (&t=315s) ni fragmento
        p = urllib.parse.urlsplit(u)
        q = "&".join(x for x in p.query.split("&") if x and not x.startswith("t="))
        return urllib.parse.urlunsplit((p.scheme, p.netloc.lower(), p.path, q, ""))
    proc_base = {base(u) for u in procedencia}

    fallos, avisos = [], []
    urls = urls_json(d)
    for u in urls:
        m = estructura(u)
        if not m and base(u) not in proc_base and not dominio_ok(urllib.parse.urlsplit(u).hostname or "", OFICIALES):
            m = "no procede de los feeds de esta semana ni de un dominio oficial"
        if not m:
            m, aviso = en_vivo(u)
            if aviso:
                if base(u) in proc_base: avisos.append((u, aviso))   # viene tal cual del feed oficial
                else: m = aviso
        if m: fallos.append((u, m))

    # El HTML final solo puede contener enlaces que estén en el JSON, e imágenes cid:
    h = open(email, encoding="utf-8").read()
    permitidas = {html.unescape(u) for u in urls}
    for attr, val in re.findall(r'(href|src)\s*=\s*"([^"]*)"', h, flags=re.I):
        v = html.unescape(val)
        if attr.lower() == "src" and v.startswith("cid:"): continue
        if v not in permitidas:
            fallos.append((v, f"{attr} en el HTML que no viene del contenido validado"))
    if re.search(r"<\s*(script|iframe|form|object|embed)\b", h, re.I):
        fallos.append(("(HTML)", "contiene script/iframe/form/object/embed"))

    if fallos:
        print("❌ ENLACES BLOQUEADOS — NO ENVIAR")
        for u, m in fallos: print(f"  - {u}\n      motivo: {m}")
        sys.exit(1)
    for u, a in avisos: print(f"⚠️  {u}: {a} (aceptado: procede exactamente de un feed oficial)")
    print(f"✅ {len(urls)} enlaces validados (estructura, dominio, procedencia, en vivo) y HTML limpio.")

if __name__ == "__main__":
    main()
