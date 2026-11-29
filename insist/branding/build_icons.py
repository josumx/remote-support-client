#!/usr/bin/env python3
"""Genera el juego de iconos de una marca (insist/brands/<id>/icons/).

Parte de los maestros vectoriales de la marca (icon.svg, icon-small.svg,
symbol-mono.svg, logo.svg y logo-white.svg, en insist/brands/<id>/masters/) y de la
paleta «icons» de su brand.json, y escribe cada icono en insist/brands/<id>/icons/<ruta
en el árbol> conservando nombre, formato y dimensiones de los originales de RustDesk.
Nunca escribe en el árbol del cliente: eso lo hace `apply.py <id>`, que copia el juego.
Los dos iconos de 128 px de la interfaz Sciter (los que apply.py incrusta en src/ui.rs)
se guardan en _sciter/mac-128.png y _sciter/app-128.png.

Uso (desde cualquier directorio):
    python3 insist/branding/build_icons.py --brand ID                  genera todo el juego
    python3 insist/branding/build_icons.py --brand ID --only windows   solo un grupo (windows, app, android, apple)
    python3 insist/branding/build_icons.py --brand ID --check          no escribe: valida formato y dimensiones del juego
    python3 insist/branding/build_icons.py --brand ID --verify         no escribe: regenera en un directorio temporal y compara byte a byte
    python3 insist/branding/build_icons.py --brand ID --capture        copia al juego los iconos que hay ahora en el árbol
    python3 insist/branding/build_icons.py --brand ID --compare REF    tabla «original en REF» contra «juego»
    python3 insist/branding/build_icons.py --brand ID --sheet hoja.png hoja de contacto para revisar la legibilidad
    --masters DIR   maestros (por defecto, insist/brands/ID/masters)
    --out DIR       juego de iconos (por defecto, insist/brands/ID/icons)

El logotipo de la pantalla principal (flutter/assets/logo_light.png y logo_dark.png) se
genera cuando brand.json dice icons.home_logo = true.

Al generar el juego completo se escribe además _source.sha256, la huella de los cinco
maestros y de la paleta. insist/check_patches.py la recalcula: si cambian los maestros o
los colores de una marca hay que volver a generar su juego (y --verify lo comprueba).

Dependencias: python3 >= 3.8 (solo biblioteca estándar) y, para generar, verificar o
componer la hoja, rsvg-convert de librsvg >= 2.52 (`brew install librsvg` o
`apt install librsvg2-bin`). No usa Pillow ni ImageMagick. Los bytes generados dependen
de las versiones de librsvg, cairo y zlib: los iconos se generan en el equipo de
desarrollo y se versionan; CI no los regenera.
"""
import argparse, base64, hashlib, json, re, shutil, struct, subprocess, sys, tempfile, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
BRANDS = "insist/brands"
MASTER_NAMES = ("icon", "icon-small", "symbol-mono", "logo", "logo-white")
# Huella de los maestros y de la paleta con que se generó el juego completo. check_patches.py
# la recalcula (apply.icons_source_digest): un juego que ya no corresponde no se compila.
STAMP = "_source.sha256"
SMALL_MAX = 40  # hasta este tamaño (px) se usa la variante óptica pequeña
PNG_SIG = b"\x89PNG\r\n\x1a\n"
SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'

# Los fija main() a partir de --brand: carpeta de maestros y paleta «icons» de brand.json.
MASTERS = None
INK = TILE = PAPER = ACCENT = ""


def shadow():
    return ('<filter id="brand-shadow" x="-20%" y="-20%" width="140%" height="150%">'
            f'<feDropShadow dx="0" dy="14" stdDeviation="16" flood-color="{INK}" flood-opacity="0.30"/></filter>')


# ---------------------------------------------------------------- maestros

def master(name):
    """Devuelve (ancho, alto, contenido) de un maestro, sin la etiqueta <svg> raíz."""
    text = (MASTERS / f"{name}.svg").read_text(encoding="utf-8")
    text = re.sub(r"<\?xml.*?\?>|<!--.*?-->", "", text, flags=re.S)
    match = re.search(r'<svg\b[^>]*viewBox="0 0 ([\d.]+) ([\d.]+)"[^>]*>(.*)</svg>', text, re.S)
    if not match:
        sys.exit(f"{name}.svg: no se reconoce la etiqueta <svg> con viewBox")
    return float(match.group(1)), float(match.group(2)), match.group(3).strip()


def part(name, group):
    """<defs> del maestro más uno de sus grupos de primer nivel (tile o symbol)."""
    inner = master(name)[2]
    defs = re.search(r"<defs>.*?</defs>", inner, re.S)
    found = re.search(rf'<g id="{group}"[^>]*>.*?</g>', inner, re.S)
    if not found:
        sys.exit(f'{name}.svg: falta <g id="{group}">')
    return (defs.group(0) if defs else "") + found.group(0)


def variant(px):
    return "icon-small" if px <= SMALL_MAX else "icon"


def placed(inner, scale=1.0, cx=512.0, cy=512.0):
    """Escala un contenido de 1024 x 1024 alrededor de su centro y lo lleva a (cx, cy)."""
    return f'<g transform="translate({cx - 512 * scale:g} {cy - 512 * scale:g}) scale({scale:g})">{inner}</g>'


def doc(body, w=1024, h=1024):
    return f'<svg {SVG_NS} viewBox="0 0 {w:g} {h:g}">{body}</svg>'


def mono(color, scale):
    return doc(f'<g color="{color}">{placed(part("symbol-mono", "symbol"), scale)}</g>')


# ------------------------------------------------------------ composiciones

def c_icon(px):                 # loseta clara a sangre con los arcos
    return doc(master(variant(px))[2])


def c_ios(px):                  # cuadrado opaco: iOS aplica su propia máscara
    return doc(f'<rect width="1024" height="1024" fill="{TILE}"/>{part(variant(px), "symbol")}')


def c_android_legacy(px):       # loseta con margen y sombra
    return doc(f'<defs>{shadow()}</defs><g filter="url(#brand-shadow)">{placed(master(variant(px))[2], 0.86, cy=504)}</g>')


def c_android_round(px):
    return doc(f'<defs>{shadow()}</defs><circle cx="512" cy="504" r="446" fill="{TILE}" filter="url(#brand-shadow)"/>'
               f'<circle cx="512" cy="504" r="440" fill="none" stroke="{INK}" stroke-opacity="0.12" stroke-width="12"/>'
               + placed(part(variant(px), "symbol"), 0.80, cy=504))


def c_android_foreground(px):   # icono adaptable: el símbolo cabe en la zona segura (66 de 108 dp)
    return doc(placed(part("icon", "symbol"), 0.60))


def c_mac(px):                  # retícula de macOS: loseta al 80 % con sombra
    if px <= SMALL_MAX:
        return doc(placed(master("icon-small")[2], 0.90))
    return doc(f'<defs>{shadow()}</defs><g filter="url(#brand-shadow)">{placed(master("icon")[2], 0.805)}</g>')


def c_sciter_mac(px):           # 128 px dentro de un lienzo de 160, como el original
    return doc(placed(master("icon")[2], 0.80))


def c_mono_black(px):
    return mono("#000000", 0.94)


def c_mono_white(px):
    return mono("#ffffff", 0.94)


def c_logo(name, w, h, background=None, margin=0.0):
    lw, lh, inner = master(name)
    scale = min(w * (1 - 2 * margin) / lw, h * (1 - 2 * margin) / lh)
    back = f'<rect width="{w:g}" height="{h:g}" fill="{background}"/>' if background else ""
    return doc(f'{back}<g transform="translate({(w - lw * scale) / 2:g} {(h - lh * scale) / 2:g}) scale({scale:g})">{inner}</g>', w, h)


# ------------------------------------------------------------------ ráster

def rsvg(svg_text, w, h):
    result = subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h), "-f", "png"],
                            input=svg_text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0 or not result.stdout.startswith(PNG_SIG):
        sys.exit("rsvg-convert falló: " + result.stderr.decode("utf-8", "replace"))
    return result.stdout


def png_chunks(data):
    pos = 8
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        yield kind, data[pos + 8:pos + 8 + length]
        pos += 12 + length


def png_decode(data):
    """PNG de 8 bits RGB o RGBA sin entrelazado -> (ancho, alto, bytearray RGBA)."""
    idat = b""
    for kind, chunk in png_chunks(data):
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"IDAT":
            idat += chunk
    if depth != 8 or ctype not in (2, 6) or interlace:
        sys.exit("png_decode: solo se admite PNG de 8 bits RGB/RGBA sin entrelazado")
    bpp = 4 if ctype == 6 else 3
    stride = w * bpp
    raw = zlib.decompress(idat)
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(h):
        ftype = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    if bpp == 4:
        return w, h, bytearray(b"".join(rows))
    rgba = bytearray(w * h * 4)
    flat = b"".join(rows)
    rgba[0::4], rgba[1::4], rgba[2::4] = flat[0::3], flat[1::3], flat[2::3]
    rgba[3::4] = b"\xff" * (w * h)
    return w, h, rgba


def png_encode(w, h, rgba, alpha=True):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    if alpha:
        pixels, bpp, ctype = bytes(rgba), 4, 6
    else:
        buf = bytearray(w * h * 3)
        buf[0::3], buf[1::3], buf[2::3] = rgba[0::4], rgba[1::4], rgba[2::4]
        pixels, bpp, ctype = bytes(buf), 3, 2
    stride = w * bpp
    raw = b"".join(b"\x00" + pixels[y * stride:(y + 1) * stride] for y in range(h))
    return (PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def flatten(rgba, background=(255, 255, 255)):
    """Compone sobre un color opaco (los iconos de iOS no admiten canal alfa)."""
    out = bytearray(rgba)
    for i in range(0, len(out), 4):
        a = out[i + 3]
        if a != 255:
            for k in range(3):
                out[i + k] = (out[i + k] * a + background[k] * (255 - a) + 127) // 255
            out[i + 3] = 255
    return out


def render_png(comp, w, h=None, alpha=True):
    h = h or w
    data = rsvg(comp(w) if callable(comp) else comp, w, h)
    if alpha:
        return data
    _, _, rgba = png_decode(data)
    return png_encode(w, h, flatten(rgba), alpha=False)


# --------------------------------------------------------- contenedores

def ico(entries):
    """entries: lista de (px, 'bmp' | 'png', composición)."""
    images = []
    for px, kind, comp in entries:
        data = rsvg(comp(px), px, px)
        if kind == "bmp":   # DIB de 32 bits de abajo arriba + máscara AND de 1 bit
            _, _, rgba = png_decode(data)
            bgra = bytearray(rgba)
            bgra[0::4], bgra[2::4] = rgba[2::4], rgba[0::4]
            rows = [bytes(bgra[y * px * 4:(y + 1) * px * 4]) for y in reversed(range(px))]
            mask_stride = ((px + 31) // 32) * 4
            mask = b""
            for y in reversed(range(px)):
                bits = bytearray(mask_stride)
                for x in range(px):
                    if rgba[(y * px + x) * 4 + 3] == 0:
                        bits[x >> 3] |= 0x80 >> (x & 7)
                mask += bytes(bits)
            data = struct.pack("<IiiHHIIiiII", 40, px, px * 2, 1, 32, 0, px * px * 4, 0, 0, 0, 0) + b"".join(rows) + mask
        images.append((px, data))
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for px, data in images:
        out += struct.pack("<BBBBHHII", px & 255, px & 255, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(data for _, data in images)


def icns_rle(channel):
    out, i, n = bytearray(), 0, len(channel)
    while i < n:
        run = 1
        while i + run < n and channel[i + run] == channel[i] and run < 130:
            run += 1
        if run >= 3:
            out += bytes((run + 125, channel[i]))
            i += run
            continue
        end = i
        while end < n and end - i < 128:
            if end + 2 < n and channel[end] == channel[end + 1] == channel[end + 2]:
                break
            end += 1
        out += bytes((end - i - 1,)) + channel[i:end]
        i = end
    return bytes(out)


def icns(entries):
    """entries: lista de (tipo OSType, px, composición); ic04/ic05 van en ARGB comprimido."""
    body = b""
    for ostype, px, comp in entries:
        data = rsvg(comp(px), px, px)
        if ostype in ("ic04", "ic05"):
            _, _, rgba = png_decode(data)
            data = b"ARGB" + b"".join(icns_rle(bytes(rgba[k::4])) for k in (3, 0, 1, 2))
        body += ostype.encode("ascii") + struct.pack(">I", len(data) + 8) + data
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def svg_file(inner, w, h, scale, width_attr=True):
    """SVG en las unidades del original (w x h) con el maestro escalado dentro."""
    size = f' width="{w:g}" height="{h:g}"' if width_attr else ""
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!-- Generado por insist/branding/build_icons.py: no editar a mano. -->\n'
            f'<svg {SVG_NS}{size} viewBox="0 0 {w:g} {h:g}">\n<g transform="scale({scale:.10g})">\n{inner}\n</g>\n</svg>\n').encode("utf-8")


def logo_svg(name, w, h, background=None, margin=0.0, width_attr=True, viewbox=True):
    text = c_logo(name, w, h, background, margin)
    head = f'<svg {SVG_NS}' + (f' width="{w:g}" height="{h:g}"' if width_attr else "") + (f' viewBox="0 0 {w:g} {h:g}"' if viewbox else "") + ">"
    text = re.sub(r"<svg\b[^>]*>", head, text, count=1)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- Generado por insist/branding/build_icons.py: no editar a mano. -->\n' + text + "\n").encode("utf-8")


def design_sheet():
    """res/design.svg: lámina de 600 x 600 con todos los maestros."""
    logo_w, logo_h, logo_inner = master("logo")
    white_inner = master("logo-white")[2]
    scale = 250 / logo_w
    body = (
        f'<rect width="600" height="600" fill="{PAPER}"/>'
        f'<g transform="translate(30 30) scale({250 / 1024:.10g})">{master("icon")[2]}</g>'
        f'<g transform="translate(320 30) scale({120 / 1024:.10g})">{master("icon-small")[2]}</g>'
        f'<g transform="translate(470 30) scale({100 / 1024:.10g})" color="{INK}">{part("symbol-mono", "symbol")}</g>'
        f'<rect x="320" y="170" width="250" height="110" rx="12" fill="{INK}"/>'
        f'<g transform="translate(395 175) scale({100 / 1024:.10g})" color="#ffffff">{part("symbol-mono", "symbol")}</g>'
        f'<rect x="30" y="320" width="540" height="1" fill="{INK}" fill-opacity="0.15"/>'
        f'<g transform="translate(30 350) scale({scale:.10g})">{logo_inner}</g>'
        f'<rect x="310" y="340" width="260" height="126" rx="12" fill="{INK}"/>'
        f'<g transform="translate(320 {350 + 0:g}) scale({240 / logo_w:.10g})">{white_inner}</g>'
        f'<rect x="30" y="500" width="70" height="70" rx="10" fill="{ACCENT}"/>'
        f'<rect x="115" y="500" width="70" height="70" rx="10" fill="{INK}"/>'
        f'<rect x="200" y="500" width="70" height="70" rx="10" fill="{TILE}" stroke="{INK}" stroke-opacity="0.2"/>'
    )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- Generado por insist/branding/build_icons.py: no editar a mano. -->\n'
            f'<svg {SVG_NS} width="600" height="600" viewBox="0 0 600 600">\n{body}\n</svg>\n').encode("utf-8")


# ------------------------------------------------- interfaz Sciter (src/ui.rs)

# Los dos iconos de 128 px incrustados en get_icon(): primero el de macOS, luego el del resto.
# Aquí solo se generan como PNG; quien los incrusta en src/ui.rs es apply.py.
SCITER = "src/ui.rs"
SCITER_RE = re.compile(r'"data:image/png;base64,([A-Za-z0-9+/=]+)"')
SCITER_DIR = "_sciter/"
SCITER_MAC = SCITER_DIR + "mac-128.png"
SCITER_APP = SCITER_DIR + "app-128.png"


def sciter_from_tree():
    """Los dos PNG incrustados ahora mismo en src/ui.rs, por su ruta dentro del juego."""
    found = SCITER_RE.findall((ROOT / SCITER).read_text(encoding="utf-8"))
    if len(found) != 2:
        sys.exit(f"{SCITER}: se esperaban exactamente dos iconos incrustados en base64")
    return {SCITER_MAC: base64.b64decode(found[0]), SCITER_APP: base64.b64decode(found[1])}


# ------------------------------------------------------------- descripción

def describe(data, path):
    """Formato y dimensiones de un recurso, en una línea comparable."""
    if data.startswith(PNG_SIG):
        w, h, depth, ctype = struct.unpack(">IIBB", data[16:26])
        kind = {0: "gris", 2: "RGB", 3: "paleta", 4: "gris+alfa", 6: "RGBA"}.get(ctype, str(ctype))
        return f"PNG {w}x{h} {kind}"
    if data[:4] == b"\x00\x00\x01\x00":
        items = []
        for i in range(struct.unpack("<H", data[4:6])[0]):
            w, h, _, _, _, bpp, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
            kind = "png" if data[offset:offset + 8] == PNG_SIG else "bmp"
            items.append(f"{w or 256}x{h or 256}/{bpp}bpp/{kind}")
        return "ICO " + " ".join(items)
    if data[:4] == b"icns":
        items, pos = [], 8
        while pos < len(data):
            ostype = data[pos:pos + 4].decode("latin1")
            length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
            body = data[pos + 8:pos + length]
            if body.startswith(PNG_SIG):
                items.append(f"{ostype}/png{struct.unpack('>I', body[16:20])[0]}")
            else:
                items.append(f"{ostype}/{body[:4].decode('latin1').lower()}")
            pos += length
        return "ICNS " + " ".join(items)
    text = data.decode("utf-8", "replace")
    root = re.search(r"<svg\b[^>]*>", text, re.S)
    if root:
        def attr(name):
            found = re.search(rf'\s{name}="([^"]*)"', root.group(0))
            return found.group(1) if found else "-"
        box = attr("viewBox")
        if box != "-":
            box = "x".join(f"{float(v):.3f}".rstrip("0").rstrip(".") for v in box.replace(",", " ").split()[2:])
        return f"SVG ancho={attr('width')} alto={attr('height')} viewBox={box}"
    return f"? {len(data)} bytes"


def same_shape(old, new):
    """Compara formato y dimensiones; en PNG no se exige el mismo tipo de color."""
    if old.startswith("PNG") and new.startswith("PNG"):
        return old.split()[:2] == new.split()[:2]
    return old == new


# ---------------------------------------------------------------- destinos

TARGETS = []   # (grupo, ruta, descripción esperada, función que devuelve los bytes)
HOME_LOGOS = ("flutter/assets/logo_light.png", "flutter/assets/logo_dark.png")


def add(group, path, spec, produce):
    TARGETS.append((group, path, spec, produce))


def add_png(group, path, px, comp, alpha=True, h=None):
    add(group, path, f"PNG {px}x{h or px} {'RGBA' if alpha else 'RGB'}", lambda: render_png(comp, px, h, alpha))


def define_targets(home_logo):
    TARGETS.clear()
    # (a) Windows
    add("windows", "res/icon.ico", "ICO " + " ".join(f"{s}x{s}/32bpp/bmp" for s in (16, 32, 48, 64, 128)),
        lambda: ico([(s, "bmp", c_icon) for s in (16, 32, 48, 64, 128)]))
    add("windows", "res/tray-icon.ico", "ICO 32x32/32bpp/bmp", lambda: ico([(32, "bmp", c_icon)]))
    # Único tamaño, que Windows reduce para la barra de título y la de tareas: variante pequeña.
    add("windows", "flutter/windows/runner/resources/app_icon.ico", "ICO 48x48/32bpp/png",
        lambda: ico([(48, "png", lambda px: doc(master("icon-small")[2]))]))

    # (b) Recursos dentro de la app y de los paquetes
    add("app", "flutter/assets/icon.svg", "SVG ancho=- alto=- viewBox=26x26",
        lambda: svg_file(master("icon-small")[2], 26, 26, 26 / 1024, width_attr=False))
    add("app", "res/logo.svg", "SVG ancho=26 alto=26 viewBox=26x26",
        lambda: svg_file(master("icon")[2], 26, 26, 26 / 1024))
    add("app", "res/scalable.svg", "SVG ancho=32 alto=32 viewBox=32x32",
        lambda: svg_file(master("icon")[2], 32, 32, 32 / 1024))
    add("app", "res/logo-header.svg", "SVG ancho=1000 alto=286.6 viewBox=-",
        lambda: logo_svg("logo", 1000, 286.6, background=PAPER, margin=0.16, viewbox=False))
    add("app", "res/rustdesk-banner.svg", "SVG ancho=- alto=- viewBox=113.652x26",
        lambda: logo_svg("logo", 113.652, 26, width_attr=False))
    add("app", "res/design.svg", "SVG ancho=600 alto=600 viewBox=600x600", design_sheet)
    add_png("app", "res/icon.png", 1024, c_icon)
    add_png("app", "res/32x32.png", 32, c_icon)
    add_png("app", "res/64x64.png", 64, c_icon)
    add_png("app", "res/128x128.png", 128, c_icon)
    add_png("app", "res/128x128@2x.png", 256, c_icon)
    add_png("app", SCITER_MAC, 128, c_sciter_mac)
    add_png("app", SCITER_APP, 128, c_icon)
    if home_logo:   # gancho de upstream para clientes con marca: como máximo 300 x 60 lógicos
        add_png("app", HOME_LOGOS[0], 427, lambda px: c_logo("logo", 427, 180), h=180)
        add_png("app", HOME_LOGOS[1], 427, lambda px: c_logo("logo-white", 427, 180), h=180)

    # (c) Android
    res = "flutter/android/app/src/main/res"
    for density, factor in (("mdpi", 1), ("hdpi", 1.5), ("xhdpi", 2), ("xxhdpi", 3), ("xxxhdpi", 4)):
        add_png("android", f"{res}/mipmap-{density}/ic_launcher.png", int(48 * factor), c_android_legacy)
        add_png("android", f"{res}/mipmap-{density}/ic_launcher_round.png", int(48 * factor), c_android_round)
        add_png("android", f"{res}/mipmap-{density}/ic_launcher_foreground.png", int(108 * factor), c_android_foreground)
        add_png("android", f"{res}/mipmap-{density}/ic_stat_logo.png", int(24 * factor), c_mono_white)
    add_png("android", "fastlane/metadata/android/en-US/images/icon.png", 256, c_icon)

    # (d) macOS e iOS
    add("apple", "flutter/macos/Runner/AppIcon.icns", "ICNS ic13/png256 ic11/png32 ic04/argb ic07/png128",
        lambda: icns([("ic13", 256, c_mac), ("ic11", 32, c_mac), ("ic04", 16, c_mac), ("ic07", 128, c_mac)]))
    add_png("apple", "res/mac-icon.png", 1024, c_mac)
    add_png("apple", "res/mac-tray-dark-x2.png", 60, c_mono_black)
    add_png("apple", "res/mac-tray-light-x2.png", 48, c_mono_white)
    ios = "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset"
    for name, px in (("1024x1024@1x", 1024), ("20x20@1x", 20), ("20x20@2x", 40), ("20x20@3x", 60),
                     ("29x29@1x", 29), ("29x29@2x", 58), ("29x29@3x", 87), ("40x40@1x", 40),
                     ("40x40@2x", 80), ("40x40@3x", 120), ("60x60@2x", 120), ("60x60@3x", 180),
                     ("76x76@1x", 76), ("76x76@2x", 152), ("83.5x83.5@2x", 167)):
        add_png("apple", f"{ios}/Icon-App-{name}.png", px, c_ios, alpha=False)


def target_paths(home_logo):
    """Rutas en el árbol del cliente, en orden: 54, o 56 con el logotipo de la pantalla principal.

    No incluye los dos PNG de Sciter, que no son archivos del árbol. apply.py lleva la
    misma lista como literal (ICON_TARGETS y OPTIONAL_ICON_TARGETS).
    """
    define_targets(home_logo)
    return [path for _, path, _, _ in TARGETS if not path.startswith(SCITER_DIR)]


# ------------------------------------------------------- hoja de contacto

def upscale(data, factor):
    w, h, rgba = png_decode(data)
    rows = []
    for y in range(h):
        line = b"".join(bytes(rgba[(y * w + x) * 4:(y * w + x) * 4 + 4]) * factor for x in range(w))
        rows.extend([line] * factor)
    return png_encode(w * factor, h * factor, b"".join(rows))


def contact_sheet(path):
    backgrounds = (("#ffffff", INK), ("#dfe6ee", INK), ("#1f1f1f", "#f2f2f2"))
    sizes, zooms = (16, 32, 48, 128, 256), ((16, 8), (32, 4), (48, 3))
    rows = [
        ("Icono de la app (Windows, Linux, recursos)", c_icon, sizes, zooms),
        ("macOS (AppIcon.icns, mac-icon.png)", c_mac, sizes, zooms),
        ("iOS (cuadrado opaco; el sistema recorta)", c_ios, (20, 29, 40, 60, 180), ((20, 6), (29, 4), (40, 3))),
        ("Android: icono clásico", c_android_legacy, (48, 72, 96, 192), ((48, 3),)),
        ("Android: icono redondo", c_android_round, (48, 72, 96, 192), ((48, 3),)),
        ("Android: primer plano adaptable (108 dp)", c_android_foreground, (108, 216), ()),
        ("Monocromo negro (plantilla de macOS)", c_mono_black, (16, 18, 32, 60), ((16, 8), (18, 7), (32, 4))),
        ("Monocromo blanco (notificación de Android)", c_mono_white, (16, 24, 48, 96), ((16, 8), (24, 5), (48, 3))),
        ("app_icon.ico (48 px, variante pequeña)", lambda px: doc(master("icon-small")[2]), (16, 24, 32, 48), ((16, 8), (24, 5))),
    ]

    def image(data, x, y, size):
        return f'<image x="{x}" y="{y}" width="{size}" height="{size}" href="data:image/png;base64,{base64.b64encode(data).decode("ascii")}"/>'

    band_w, pad, label_h = 840, 20, 26
    body, y = [], pad
    for title, comp, row_sizes, row_zooms in rows:
        row_h = max(max(row_sizes), max([s * f for s, f in row_zooms] or [0])) + 2 * pad + 16
        for index, (back, ink) in enumerate(backgrounds):
            x0 = pad + index * (band_w + pad)
            body.append(f'<rect x="{x0}" y="{y + label_h}" width="{band_w}" height="{row_h}" fill="{back}"/>')
            x = x0 + pad
            for size in row_sizes:
                body.append(image(rsvg(comp(size), size, size), x, y + label_h + pad, size))
                body.append(f'<text x="{x}" y="{y + label_h + row_h - 8}" font-size="11" fill="{ink}" font-family="Helvetica, Arial, sans-serif">{size}</text>')
                x += size + pad
            x += pad
            for size, factor in row_zooms:
                body.append(image(upscale(rsvg(comp(size), size, size), factor), x, y + label_h + pad, size * factor))
                body.append(f'<text x="{x}" y="{y + label_h + row_h - 8}" font-size="11" fill="{ink}" font-family="Helvetica, Arial, sans-serif">{size} px ×{factor}</text>')
                x += size * factor + pad
        body.append(f'<text x="{pad}" y="{y + 18}" font-size="15" font-weight="bold" fill="{INK}" font-family="Helvetica, Arial, sans-serif">{title}</text>')
        y += label_h + row_h + pad
    width = pad + len(backgrounds) * (band_w + pad)
    sheet = f'<svg {SVG_NS} width="{width}" height="{y}" viewBox="0 0 {width} {y}"><rect width="100%" height="100%" fill="#9aa3ad"/>{"".join(body)}</svg>'
    result = subprocess.run(["rsvg-convert", "--unlimited", "-f", "png", "-o", str(path)], input=sheet.encode("utf-8"), stderr=subprocess.PIPE)
    if result.returncode != 0:
        sys.exit("rsvg-convert falló al componer la hoja: " + result.stderr.decode("utf-8", "replace"))
    print(f"Hoja de contacto: {path} ({width}x{y})")


# -------------------------------------------------------------------- main

def load_icons(brand_id):
    """Sección «icons» del brand.json de la marca: los cuatro colores, home_logo y la sección tal cual."""
    try:
        icons = json.loads((ROOT / BRANDS / brand_id / "brand.json").read_text(encoding="utf-8"))["icons"]
        colors = [icons[name] for name in ("ink", "tile", "paper", "accent")]
        home_logo = icons["home_logo"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"{BRANDS}/{brand_id}/brand.json: no se pudo leer la sección «icons» ({error})")
    if type(home_logo) is not bool or not all(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in colors):
        sys.exit(f"{BRANDS}/{brand_id}/brand.json: «icons» debe traer cuatro colores #rrggbb y home_logo true o false")
    return colors, home_logo, icons


def source_digest(masters, icons):
    """sha256 de los cinco maestros (con finales LF) y de la sección «icons» de brand.json.

    Es el mismo cálculo que apply.icons_source_digest; una prueba lo comprueba.
    """
    digest = hashlib.sha256()
    for name in MASTER_NAMES:
        data = (Path(masters) / f"{name}.svg").read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{name}.svg {len(data)}\n".encode("ascii") + data)
    digest.update(json.dumps(icons, sort_keys=True).encode("ascii"))
    return digest.hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main():
    global MASTERS, INK, TILE, PAPER, ACCENT
    parser = argparse.ArgumentParser(description="Genera el juego de iconos de una marca de insist/brands.")
    parser.add_argument("--brand", required=True, metavar="ID", help="carpeta de insist/brands (insist, dtc...)")
    parser.add_argument("--masters", metavar="DIR", help="maestros vectoriales (por defecto, insist/brands/ID/masters)")
    parser.add_argument("--out", metavar="DIR", help="juego de iconos (por defecto, insist/brands/ID/icons)")
    parser.add_argument("--only", help="grupos separados por comas: windows, app, android, apple")
    parser.add_argument("--check", action="store_true", help="no escribe; valida formato y dimensiones de lo que hay en el juego")
    parser.add_argument("--verify", action="store_true", help="no escribe; regenera en un directorio temporal y compara byte a byte con el juego")
    parser.add_argument("--capture", action="store_true", help="copia al juego los iconos del árbol y los dos PNG incrustados en src/ui.rs")
    parser.add_argument("--compare", metavar="REF", help="compara con los originales de una referencia de git (p. ej. 95cca3f o origin/main)")
    parser.add_argument("--sheet", metavar="PNG", help="escribe una hoja de contacto y termina")
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z][a-z0-9-]{1,15}", args.brand):
        sys.exit("--brand: identificador de marca inválido")
    if sum(map(bool, (args.check, args.verify, args.capture, args.compare, args.sheet))) > 1:
        sys.exit("--check, --verify, --capture, --compare y --sheet no se pueden combinar")
    (INK, TILE, PAPER, ACCENT), home_logo, icons_section = load_icons(args.brand)
    MASTERS = Path(args.masters) if args.masters else ROOT / BRANDS / args.brand / "masters"
    out = Path(args.out) if args.out else ROOT / BRANDS / args.brand / "icons"
    renders = not (args.check or args.capture or args.compare)
    if renders and not shutil.which("rsvg-convert"):
        sys.exit("Falta rsvg-convert (librsvg): `brew install librsvg` o `apt install librsvg2-bin`.")
    if renders and not MASTERS.is_dir():
        sys.exit(f"No existe la carpeta de maestros: {MASTERS}")
    define_targets(home_logo)
    if args.sheet:
        contact_sheet(Path(args.sheet))
        return
    groups = set(args.only.split(",")) if args.only else {group for group, *_ in TARGETS}
    unknown = groups - {group for group, *_ in TARGETS}
    if unknown:
        sys.exit(f"Grupo desconocido: {', '.join(sorted(unknown))}")
    sciter = sciter_from_tree() if args.capture and "app" in groups else {}
    scratch = Path(tempfile.mkdtemp(prefix="build_icons-")) if args.verify else None
    failures = compared = 0
    for group, path, spec, produce in TARGETS:
        if group not in groups:
            continue
        target = out / path
        if args.capture:
            if path in sciter:
                data = sciter[path]
            elif (ROOT / path).is_file():
                data = (ROOT / path).read_bytes()
            else:
                sys.exit(f"{path}: no existe en el árbol")
            found = describe(data, path)
            ok = found == spec
            failures += not ok
            write(target, data)
            print(f"{'OK ' if ok else 'MAL'} {path}: {found}" + ("" if ok else f"  (se esperaba {spec})"))
        elif args.verify:
            data = produce()
            write(scratch / path, data)
            state = "idéntico" if target.is_file() and target.read_bytes() == data else "difiere del juego" if target.is_file() else "falta en el juego"
            failures += state != "idéntico"
            compared += 1
            print(f"{'OK ' if state == 'idéntico' else 'MAL'} {path}: {state}")
        elif args.compare:
            shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{args.compare}:{path}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            old = describe(shown.stdout, path) if shown.returncode == 0 else "(no existía)"
            new = describe(target.read_bytes(), path) if target.exists() else "(falta)"
            ok = old == "(no existía)" or same_shape(old, new)
            failures += not ok
            print(f"{'OK ' if ok else 'MAL'} {path}\n      original: {old}\n      actual:   {new}")
        elif args.check:
            found = describe(target.read_bytes(), path) if target.exists() else "(falta)"
            ok = found == spec
            failures += not ok
            print(f"{'OK ' if ok else 'MAL'} {path}: {found}" + ("" if ok else f"  (se esperaba {spec})"))
        else:
            data = produce()
            found = describe(data, path)
            if found != spec:
                sys.exit(f"{path}: se generó «{found}» y se esperaba «{spec}»")
            write(target, data)
            print(f"{path}: {found}")
    if not args.only and not (args.check or args.compare or args.capture):
        # Juego completo generado con estos maestros y esta paleta: se deja (o se comprueba) su huella.
        stamp = (source_digest(MASTERS, icons_section) + "\n").encode("ascii")
        if args.verify:
            state = "idéntico" if (out / STAMP).is_file() and (out / STAMP).read_bytes() == stamp else "no corresponde a los maestros y la paleta actuales"
            failures += state != "idéntico"
            print(f"{'OK ' if state == 'idéntico' else 'MAL'} {STAMP}: {state}")
        else:
            write(out / STAMP, stamp)
            print(f"{STAMP}: huella de los maestros y la paleta")
    elif args.capture and (out / STAMP).is_file():
        # Lo capturado del árbol no acredita con qué maestros se generó.
        (out / STAMP).unlink()
        print(f"{STAMP}: eliminado; genera el juego completo para recuperarla")
    if not args.only and not (args.check or args.compare) and out.is_dir():
        # Con el juego completo a la vista: lo que hay en él y no es un destino.
        expected = {path for _, path, _, _ in TARGETS} | {STAMP}
        for item in sorted(out.rglob("*")):
            path = item.relative_to(out).as_posix()
            if not item.is_file() or item.name.startswith(".") or path in expected:
                continue
            if args.verify:
                failures += 1
                print(f"MAL {path}: sobra en el juego")
            elif path in HOME_LOGOS:    # brand.json ya no pide el logotipo de la pantalla principal
                item.unlink()
                print(f"{path}: eliminado (icons.home_logo es false)")
            else:
                print(f"AVISO {path}: no pertenece al juego")
    if args.verify:
        sciter_count = sum(1 for _, path, _, _ in TARGETS if path.startswith(SCITER_DIR) and "app" in groups)
        print(f"Comparados {compared - sciter_count} archivo(s) y {sciter_count} PNG de Sciter con {out}")
        if failures:
            sys.exit(f"{failures} recurso(s) no coinciden con el juego; lo regenerado queda en {scratch}")
        shutil.rmtree(scratch)
        print("Todos idénticos.")
    elif failures:
        sys.exit(f"{failures} recurso(s) no conservan formato o dimensiones.")


if __name__ == "__main__":
    main()
