#!/usr/bin/env python3
"""Radar IA — genera el email a partir de un JSON de contenido.

Uso:  python3 render.py numeros/radar-01.json
Salida en enviados/radar-01/:
  email.html     -> el htmlBody para Gmail (imágenes como cid:attN)
  preview.html   -> lo mismo con rutas locales, para verlo en el navegador
  img/*.png      -> imágenes generadas con Chrome headless
  manifest.json  -> adjuntos en orden (cid:att0, att1...) con su sha256

Reglas aprendidas (dic-2026):
- El conector de Gmail elimina <head>, <style>, background CSS e imágenes de fondo.
  Solo sobreviven bgcolor / background-color.
- La usuaria lee en Gmail iOS en modo oscuro, que INVIERTE colores y les quita
  saturación. Por eso: el HTML va en claro (blanco -> sale #202124 en oscuro) y
  todo lo que es lima flúor va como IMAGEN (las imágenes no se invierten).
- Responsive sin media queries: una columna, imágenes con width fijo pequeño o 100%.
"""
import json, sys, html, os, re, hashlib, subprocess, tempfile, shutil, glob

def find_chrome():
    """Mac local, Chrome/Chromium del sistema, o el Chromium de Playwright (nube)."""
    cands = [os.environ.get("CHROME", ""),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             shutil.which("google-chrome") or "", shutil.which("google-chrome-stable") or "",
             shutil.which("chromium") or "", shutil.which("chromium-browser") or ""]
    cands += sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome")), reverse=True)
    for c in cands:
        if c and os.path.exists(c): return c
    return None

CHROME = None if os.environ.get("RADAR_SIN_IMAGENES") else find_chrome()
LIME, INK = "#C6FF3D", "#0B0B0B"
DARK_BG = "#202124"          # color en el que Gmail iOS convierte el blanco
# HTML en claro (se invierte en el móvil)
BG, CARD, LINE = "#FFFFFF", "#F2F2F2", "#E2E2E2"
TXT, SOFT, MUTED, BODY = "#000000", "#4A4A4A", "#7A7A7A", "#2E2E2E"
SERIF_WEB = "'Instrument Serif',Didot,Georgia,serif"
SANS = "Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
FONTS = '<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@500;600;700&display=swap" rel="stylesheet">'

def e(s):
    return html.escape(s).replace("&lt;i&gt;", "<i>").replace("&lt;/i&gt;", "</i>") \
        .replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")

# ---------- imágenes ----------
class Imgs:
    def __init__(self, outdir):
        self.dir = os.path.join(outdir, "img"); os.makedirs(self.dir, exist_ok=True)
        self.items = []   # (path, filename)
        self.cache = {}

    def _chrome(self, args):
        subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--virtual-time-budget=4000", "--default-background-color=00000000"] + args,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=45)

    def make(self, key, body_html, width, css="", bg="transparent"):
        """Renderiza un fragmento a PNG @2x con alto ajustado al contenido. Devuelve (cid, w, h)."""
        if key in self.cache: return self.cache[key]
        if not CHROME: return None
        page = (f'<!doctype html><html><head><meta charset="utf-8">{FONTS}<style>'
                f'html,body{{margin:0;padding:0;background:{bg};}} #r{{width:{width}px;display:flow-root;}} {css}</style></head>'
                f'<body><div id="r">{body_html}</div>'
                '<script>document.fonts.ready.then(()=>{document.title="H"+Math.ceil(document.getElementById("r").getBoundingClientRect().height)})</script>'
                '</body></html>')
        tmp = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8")
        tmp.write(page); tmp.close()
        for intento in range(2):
            try:
                return self._make(key, tmp, width)
            except subprocess.TimeoutExpired:
                subprocess.run(["pkill", "-f", "chrom"], check=False)
        os.unlink(tmp.name)
        print(f"! Chrome no respondió al generar '{key}'; uso versión sin imagen", file=sys.stderr)
        return None

    def _make(self, key, tmp, width):
        # 1) medir alto
        dom = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=4000",
                              f"--window-size={width},2000", "--dump-dom", "file://" + tmp.name],
                             capture_output=True, text=True, timeout=45).stdout
        m = re.search(r"<title>H(\d+)</title>", dom); h = int(m.group(1)) if m else 100
        # 2) captura @2x
        fn = f"{len(self.items):02d}-{re.sub(r'[^a-z0-9]+','-',key.lower())[:30]}.png"
        path = os.path.join(self.dir, fn)
        self._chrome(["--force-device-scale-factor=2", f"--window-size={width},{h}",
                      f"--screenshot={path}", "file://" + tmp.name])
        if not os.path.exists(path): raise subprocess.TimeoutExpired("chrome", 45)
        os.unlink(tmp.name)
        cid = f"att{len(self.items)}"
        self.items.append((path, fn))
        self.cache[key] = (cid, width, h)
        return self.cache[key]

def img_tag(ref, alt, href=None, full=False):
    cid, w, h = ref
    style = "display:block;border:0;outline:none;height:auto;" + (f"width:100%;max-width:{w}px;" if full else f"width:{w}px;max-width:100%;")
    t = f'<img src="cid:{cid}" width="{w}" alt="{html.escape(alt, quote=True)}" style="{style}">'
    return f'<a href="{html.escape(href, quote=True)}" style="text-decoration:none;">{t}</a>' if href else t

# ---------- piezas ----------
def spacer(h):
    return f'<tr><td height="{h}" style="height:{h}px;font-size:0;line-height:0;">&nbsp;</td></tr>'

def card(inner, pad="22px 20px"):
    return f'<tr><td bgcolor="{CARD}" style="border:1px solid {LINE};border-radius:18px;padding:{pad};">{inner}</td></tr>'

def kicker_img(I, text, color=None):
    """Etiqueta: punto lima (imagen reutilizada, 1 solo adjunto) + texto en mayúsculas."""
    dot = I.make("dot", f'<div style="width:10px;height:10px;border-radius:50%;background:{LIME};"></div>', 10)
    label = re.sub(r"^[●\s]+", "", text)
    if dot is None:
        return f'<div style="font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:{TXT};">● {html.escape(label)}</div>'
    return (f'<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
            f'<td valign="middle" width="10" style="width:10px;padding-right:9px;">{img_tag(dot, "")}</td>'
            f'<td valign="middle" style="font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:{TXT};">{html.escape(label)}</td>'
            f'</tr></table>')

def render(d, I):
    rows = []
    # barra superior (texto: se invierte bien)
    rows.append(f'''<tr><td style="padding:0 2px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td style="font-family:{SERIF_WEB};font-size:19px;color:{TXT};">◉ Radar IA</td>
<td align="right" style="font-size:11px;color:{MUTED};letter-spacing:.08em;text-transform:uppercase;">Nº {e(d["numero"])} · {e(d["fecha"])}</td>
</tr></table></td></tr>''')
    rows.append(spacer(18))
    # cabecera como imagen (serif real + punto lima), con fondo propio para verse bien también en claro
    hero = I.make("hero",
        f'<div style="background:{DARK_BG};border-radius:18px;padding:34px 18px 30px;text-align:center;font-family:\'Instrument Serif\',serif;">'
        f'<div style="font-size:42px;line-height:1.02;color:#A9A6A0;">{html.escape(d["titulo"])}</div>'
        f'<div style="font-size:42px;line-height:1.02;color:#fff;font-style:italic;">{html.escape(d["titulo_cursiva"])}<span style="color:{LIME};">.</span></div>'
        f'<div style="display:inline-block;margin-top:20px;border:1px solid #3A3B3F;border-radius:999px;padding:8px 16px;font:500 13px/1.3 Inter,sans-serif;color:#EDEBE6;">'
        f'<span style="color:{LIME};font-weight:700;">{html.escape(d["minutos"])}</span> que valen la pena · <span style="color:#8A8A8A;">{html.escape(d["recuento"])}</span></div></div>',
        380)
    if hero is None:
        rows.append(f'<tr><td align="center" style="padding:6px 4px;"><div style="font-family:{SERIF_WEB};font-size:40px;line-height:1.04;color:{SOFT};">{e(d["titulo"])}</div>'
                    f'<div style="font-family:{SERIF_WEB};font-size:40px;line-height:1.04;color:{TXT};font-style:italic;">{e(d["titulo_cursiva"])}</div>'
                    f'<div style="margin-top:14px;font-size:14px;color:{TXT};"><b>{e(d["minutos"])}</b> que valen la pena · <span style="color:{MUTED};">{e(d["recuento"])}</span></div></td></tr>')
    else:
      rows.append(f'<tr><td align="center">{img_tag(hero, d["titulo"] + " " + d["titulo_cursiva"] + " · " + d["minutos"], full=True)}</td></tr>')
    rows.append(spacer(18))
    rows.append(f'<tr><td align="center" style="padding:0 6px;font-size:15px;line-height:1.6;color:{SOFT};">{e(d["intro"])}</td></tr>')
    rows.append(spacer(26))
    # café
    bullets = "".join(
        f'<tr><td valign="top" width="20" style="width:20px;color:{TXT};font-size:15px;line-height:1.55;">→</td>'
        f'<td style="padding-bottom:10px;font-size:15px;line-height:1.55;color:{TXT};">{e(b)}</td></tr>' for b in d["cafe"])
    rows.append(card(kicker_img(I, "☕ Si solo tienes un café") +
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:12px;">{bullets}</table>'))
    rows.append(spacer(30))
    rows.append(f'<tr><td style="padding:0 2px 12px;font-size:12px;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:{MUTED};">Lo de esta semana</td></tr>')
    # items
    for it in d["items"]:
        if it.get("ver"):
            b = I.make("b-" + it["cta"],
                f'<span style="display:inline-block;background:{LIME};color:{INK};font:700 15px/1 Inter,Helvetica,sans-serif;padding:14px 22px;border-radius:999px;">{html.escape(it["cta"])}</span>', 290)
            btn = img_tag(b, it["cta"], href=it["url"]) if b else None
        if not it.get("ver") or btn is None:
            bd = "2px solid #000000" if it.get("ver") else "1px solid #BDBDBD"
            btn = (f'<table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="border:{bd};border-radius:999px;">'
                   f'<a href="{html.escape(it["url"], quote=True)}" style="display:inline-block;padding:12px 20px;color:{TXT};font-size:15px;text-decoration:none;">{e(it["cta"])}</a></td></tr></table>')
        tip = f'<div style="font-size:13px;line-height:1.5;color:{MUTED};margin-top:10px;">{e(it["tip"])}</div>' if it.get("tip") else ""
        inner = (kicker_img(I, "● " + it["seccion"]) +
                 f'<div style="font-size:12px;color:{MUTED};margin-top:6px;">{e(it["fuente"])}</div>'
                 f'<div style="font-family:{SERIF_WEB};font-style:italic;font-size:25px;line-height:1.15;color:{TXT};margin-top:12px;">{e(it["titulo"])}</div>'
                 f'<div style="font-size:15px;line-height:1.65;color:{BODY};margin-top:12px;">{e(it["resumen"])}</div>'
                 f'<div style="font-size:15px;line-height:1.65;color:{BODY};margin-top:10px;"><b style="color:{TXT};">Por qué te importa:</b> {e(it["porque"])}</div>'
                 f'<div style="margin-top:18px;">{btn}{tip}</div>')
        rows.append(card(inner)); rows.append(spacer(12))
    rows.append(spacer(18))
    # práctica como imagen lima
    p = d["practica"]
    pasos = "".join(f'<div style="display:flex;gap:10px;margin-top:8px;"><b style="min-width:22px;">{n:02d}</b><span>{e(s)}</span></div>'
                    for n, s in enumerate(p["pasos"], 1))
    prac = I.make("practica",
        f'<div style="background:{LIME};color:{INK};border-radius:18px;padding:24px 20px;font:500 15px/1.5 Inter,Helvetica,sans-serif;">'
        f'<div style="font-weight:700;font-size:12px;letter-spacing:.12em;text-transform:uppercase;">🛠 Manos a la obra · {html.escape(p["tiempo"])}</div>'
        f'<div style="font-family:\'Instrument Serif\',serif;font-size:31px;line-height:1.05;margin-top:8px;">{e(p["titulo"])}</div>'
        f'<div style="margin-top:10px;">{pasos}</div>'
        f'<div style="font-size:13px;margin-top:14px;padding-top:12px;border-top:1px solid rgba(0,0,0,.2);">📁 Para el portfolio: {e(p["portfolio"])}</div></div>',
        380)
    alt = "Manos a la obra: " + re.sub("<[^>]+>", "", p["titulo"] + ". " + " ".join(p["pasos"]))
    if prac is None:
        rows.append(card(f'<div style="font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:{TXT};">🛠 Manos a la obra · {e(p["tiempo"])}</div>'
                         f'<div style="font-family:{SERIF_WEB};font-size:28px;line-height:1.08;margin-top:8px;color:{TXT};">{e(p["titulo"])}</div>'
                         + "".join(f'<div style="font-size:15px;line-height:1.55;color:{BODY};margin-top:8px;"><b>{n:02d}</b>&nbsp; {e(x)}</div>' for n, x in enumerate(p["pasos"], 1))
                         + f'<div style="font-size:13px;line-height:1.5;color:{MUTED};margin-top:12px;">📁 Para el portfolio: {e(p["portfolio"])}</div>'))
    else:
        rows.append(f'<tr><td align="center">{img_tag(prac, alt, full=True)}</td></tr>')
    rows.append(spacer(30))
    # descartes y pie (texto)
    desc = "".join(f'<div style="margin-top:8px;"><span style="color:{SOFT};">{e(a)}</span>: {e(b)}</div>' for a, b in d["descartes"])
    rows.append(f'<tr><td style="padding:0 2px;"><div style="font-size:12px;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:{MUTED};">No ha pasado el corte</div>'
                f'<div style="font-size:14px;line-height:1.6;color:{MUTED};margin-top:4px;">{desc}</div></td></tr>')
    rows.append(spacer(30))
    rows.append(f'''<tr><td style="padding:22px 2px 6px;border-top:1px solid {LINE};">
<div style="font-family:{SERIF_WEB};font-style:italic;font-size:22px;color:{TXT};">¿Te ha servido?</div>
<div style="font-size:14px;line-height:1.6;color:{MUTED};margin-top:6px;">{e(d["cierre"])}</div>
<div style="font-size:12px;color:#ABABAB;margin-top:20px;">Radar IA · hecho a medida por Claude · nos vemos el lunes</div></td></tr>''')
    body = "\n".join(rows)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{BG}">'
            f'<tr><td align="center" bgcolor="{BG}" style="padding:20px 12px;">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{BG}" '
            f'style="max-width:560px;font-family:{SANS};color:{TXT};">\n{body}\n</table></td></tr></table>')

if __name__ == "__main__":
    src = sys.argv[1]
    d = json.load(open(src, encoding="utf-8"))
    name = os.path.splitext(os.path.basename(src))[0]
    outdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enviados", name)
    os.makedirs(outdir, exist_ok=True)
    I = Imgs(outdir)
    h = render(d, I)
    open(os.path.join(outdir, "email.html"), "w", encoding="utf-8").write(h)
    prev = h
    for i, (path, fn) in enumerate(I.items):
        prev = prev.replace(f'src="cid:att{i}"', f'src="img/{fn}"')
    open(os.path.join(outdir, "preview.html"), "w", encoding="utf-8").write(
        f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{FONTS}</head>'
        f'<body style="margin:0;background:{BG};">{prev}</body></html>')
    man = [{"cid": f"att{i}", "filename": fn, "path": path,
            "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest()} for i, (path, fn) in enumerate(I.items)]
    json.dump(man, open(os.path.join(outdir, "manifest.json"), "w"), indent=1)
    if len(man) > 10:
        sys.exit(f"ERROR: {len(man)} imágenes; el conector de Gmail admite 10 como máximo. Reduce botones 'ver'.")
    print("modo:", "con imágenes" if CHROME else "SIN imágenes (no hay Chrome)")
    print(outdir, f"{len(h.encode())} bytes html,", len(man), "imágenes,",
          sum(os.path.getsize(m["path"]) for m in man) // 1024, "KB")
