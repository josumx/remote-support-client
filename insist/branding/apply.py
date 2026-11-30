#!/usr/bin/env python3
"""Aplica una marca (empresa) al árbol del cliente.

Cada marca vive en insist/brands/<id>/: su brand.json (lo escribe `scripts/hosts
export-brand` del repositorio principal a partir de hosts.yml) y su juego de iconos
en icons/ (lo genera build_icons.py). Este script valida todas las marcas y deja el
árbol listo para compilar la que se pida:

  * genera libs/hbb_common/src/brand.rs, flutter/lib/brand.dart y res/insist-client.json;
  * sustituye los textos anclados de once archivos (Runner.rc, Cargo.toml del
    empaquetador, Android, iOS, macOS y los dos iconos incrustados en src/ui.rs);
  * copia los iconos tal cual.

El árbol versionado es siempre la marca «insist»: aplicar otra marca y volver a
aplicar insist debe dejarlo idéntico.

Uso (desde la raíz del repositorio del cliente):
    python3 insist/branding/apply.py <id> [--github-env] [--no-provisional] [--root DIR]
    python3 insist/branding/apply.py <id> --check [--root DIR]
    python3 insist/branding/apply.py <id> --show [--no-provisional] [--root DIR]
    python3 insist/branding/apply.py <id> --manifest SALIDA ARCHIVO [ARCHIVO...]
    python3 insist/branding/apply.py --current
    python3 insist/branding/apply.py --list

Códigos de salida: 0 correcto; 1 --check encontró diferencias; 2 marca inválida, ancla
con un número de coincidencias distinto del esperado, icono ausente o uso incorrecto;
3 marca con valores provisionales rechazada (--no-provisional).

Solo biblioteca estándar, Python 3.8 o posterior. insist/check_patches.py importa este
módulo y usa brand_ids, load_brand, validate_all, current_brand, plan, diff,
scan_leftovers y stale_icons.
"""
import argparse, base64, hashlib, json, os, re, sys, uuid
from pathlib import Path


class BrandError(Exception):
    """Marca inválida, ancla ausente o icono ausente (código de salida 2)."""


# ------------------------------------------------------------------ archivos

BRANDS_DIR = "insist/brands"

BRAND_RS = "libs/hbb_common/src/brand.rs"
BRAND_DART = "flutter/lib/brand.dart"
CLIENT_JSON = "res/insist-client.json"
GENERATED_FILES = (BRAND_RS, BRAND_DART, CLIENT_JSON)
# Contenido de brand.rs mientras se escriben los demás archivos (ver apply_brand).
PENDING_MARKER = "// Marca a medio aplicar: ejecuta de nuevo `python3 insist/branding/apply.py <brand>`.\n"

RUNNER_RC = "flutter/windows/runner/Runner.rc"
PORTABLE_TOML = "libs/portable/Cargo.toml"
BUILD_GRADLE = "flutter/android/app/build.gradle"
ANDROID_MANIFEST = "flutter/android/app/src/main/AndroidManifest.xml"
STRINGS_XML = "flutter/android/app/src/main/res/values/strings.xml"
MAIN_SERVICE = "flutter/android/app/src/main/kotlin/com/carriez/flutter_hbb/MainService.kt"
BOOT_RECEIVER = "flutter/android/app/src/main/kotlin/com/carriez/flutter_hbb/BootReceiver.kt"
INFO_PLIST = "flutter/ios/Runner/Info.plist"
# macOS: el nombre del paquete .app debe ser APP_NAME, porque src/platform/macos.rs instala el
# servicio y se actualiza en /Applications/<APP_NAME>.app.
MAC_APPINFO = "flutter/macos/Runner/Configs/AppInfo.xcconfig"
MAC_PBXPROJ = "flutter/macos/Runner.xcodeproj/project.pbxproj"
UI_RS = "src/ui.rs"

# (regla, archivo, expresión con grupo de prefijo y grupo de sufijo, coincidencias exactas).
# Se aplican sobre el texto con finales de línea LF; se sustituye lo que queda entre
# los dos grupos.
RULES = (
    ("W1", RUNNER_RC, r'(VALUE "CompanyName", ")[^"\n]*(" "\\0")', 1),
    ("W2", RUNNER_RC, r'(VALUE "FileDescription", ")[^"\n]*(" "\\0")', 1),
    ("W3", RUNNER_RC, r'(VALUE "OriginalFilename", ")[^"\n]*(" "\\0")', 1),
    ("W4", RUNNER_RC, r'(VALUE "ProductName", ")[^"\n]*(" "\\0")', 1),
    ("W5", PORTABLE_TOML, r'(?m)^(ProductName = ")[^"\n]*(")$', 1),
    ("W6", PORTABLE_TOML, r'(?m)^(OriginalFilename = ")[^"\n]*(")$', 1),
    ("W7", PORTABLE_TOML, r'(?m)^(FileDescription = ")[^"\n]*(")$', 1),
    ("A1", BUILD_GRADLE, r'(?m)^([ \t]*applicationId ")[^"\n]*(")$', 1),
    ("A2", ANDROID_MANIFEST, r'(android:label=")[^"\n]*("\n[ \t]*android:roundIcon=)', 1),
    ("A3", ANDROID_MANIFEST,
     r'(android:label=")[^"\n]*("\n[ \t]*android:permission="android\.permission\.BIND_ACCESSIBILITY_SERVICE")', 1),
    ("A4", ANDROID_MANIFEST, r'(<data android:scheme=")[^"\n]*(" />)', 1),
    ("A5", STRINGS_XML, r'(<string name="app_name">)[^<\n]*(</string>)', 1),
    ("A6", STRINGS_XML, r'(virtual touch, when )[^<\n]*?( screen sharing is established</string>)', 1),
    ("A7", STRINGS_XML, r'(>Keeps the )[^<\n]*?( remote desktop host available)', 1),
    ("A8", MAIN_SERVICE, r'(?m)^(const val DEFAULT_NOTIFY_TITLE = ")[^"\n]*(")$', 1),
    ("A9", MAIN_SERVICE, r'(val channelName = ")[^"\n]*( Service")', 1),
    ("A10", MAIN_SERVICE, r'(description = ")[^"\n]*( Service Channel")', 1),
    ("A11", BOOT_RECEIVER, r'(Toast\.makeText\(context, ")[^"\n]*( is Open", Toast\.LENGTH_LONG\))', 1),
    ("I1", INFO_PLIST, r'(<key>CFBundleDisplayName</key>\n[ \t]*<string>)[^<\n]*(</string>)', 1),
    ("M1", MAC_APPINFO, r'(?m)^(PRODUCT_NAME = )[^\n]*()$', 1),
    ("M2", MAC_PBXPROJ, r'(\n[ \t]*PRODUCT_BUNDLE_IDENTIFIER = )[^;\n]*(;)', 3),
    ("S1", UI_RS, r'("data:image/png;base64,)[A-Za-z0-9+/=]+(")', 2),
)
PATCHED_FILES = (RUNNER_RC, PORTABLE_TOML, BUILD_GRADLE, ANDROID_MANIFEST, STRINGS_XML,
                 MAIN_SERVICE, BOOT_RECEIVER, INFO_PLIST, MAC_APPINFO, MAC_PBXPROJ, UI_RS)
TEXT_FILES = GENERATED_FILES + PATCHED_FILES

# Los dos iconos de 128 px de la interfaz Sciter, en el orden en que aparecen en src/ui.rs.
SCITER_ICONS = ("_sciter/mac-128.png", "_sciter/app-128.png")

# Iconos que se copian tal cual desde insist/brands/<id>/icons/<ruta>. Es la misma lista,
# en el mismo orden, que build_icons.target_paths(False); una prueba lo comprueba.
ICON_TARGETS = (
    "res/icon.ico",
    "res/tray-icon.ico",
    "flutter/windows/runner/resources/app_icon.ico",
    "flutter/assets/icon.svg",
    "res/logo.svg",
    "res/scalable.svg",
    "res/logo-header.svg",
    "res/rustdesk-banner.svg",
    "res/design.svg",
    "res/icon.png",
    "res/32x32.png",
    "res/64x64.png",
    "res/128x128.png",
    "res/128x128@2x.png",
    "flutter/android/app/src/main/res/mipmap-mdpi/ic_launcher.png",
    "flutter/android/app/src/main/res/mipmap-mdpi/ic_launcher_round.png",
    "flutter/android/app/src/main/res/mipmap-mdpi/ic_launcher_foreground.png",
    "flutter/android/app/src/main/res/mipmap-mdpi/ic_stat_logo.png",
    "flutter/android/app/src/main/res/mipmap-hdpi/ic_launcher.png",
    "flutter/android/app/src/main/res/mipmap-hdpi/ic_launcher_round.png",
    "flutter/android/app/src/main/res/mipmap-hdpi/ic_launcher_foreground.png",
    "flutter/android/app/src/main/res/mipmap-hdpi/ic_stat_logo.png",
    "flutter/android/app/src/main/res/mipmap-xhdpi/ic_launcher.png",
    "flutter/android/app/src/main/res/mipmap-xhdpi/ic_launcher_round.png",
    "flutter/android/app/src/main/res/mipmap-xhdpi/ic_launcher_foreground.png",
    "flutter/android/app/src/main/res/mipmap-xhdpi/ic_stat_logo.png",
    "flutter/android/app/src/main/res/mipmap-xxhdpi/ic_launcher.png",
    "flutter/android/app/src/main/res/mipmap-xxhdpi/ic_launcher_round.png",
    "flutter/android/app/src/main/res/mipmap-xxhdpi/ic_launcher_foreground.png",
    "flutter/android/app/src/main/res/mipmap-xxhdpi/ic_stat_logo.png",
    "flutter/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
    "flutter/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_round.png",
    "flutter/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_foreground.png",
    "flutter/android/app/src/main/res/mipmap-xxxhdpi/ic_stat_logo.png",
    "fastlane/metadata/android/en-US/images/icon.png",
    "flutter/macos/Runner/AppIcon.icns",
    "res/mac-icon.png",
    "res/mac-tray-dark-x2.png",
    "res/mac-tray-light-x2.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-20x20@1x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-20x20@2x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-20x20@3x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-29x29@1x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-29x29@2x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-29x29@3x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-40x40@1x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-40x40@2x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-40x40@3x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-60x60@2x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-60x60@3x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-76x76@1x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-76x76@2x.png",
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-83.5x83.5@2x.png",
)
# Lo que determina un juego de iconos: los cinco maestros y la paleta «icons» de brand.json.
# build_icons.py deja su huella en icons/_source.sha256 al generar el juego completo.
ICON_MASTERS = ("icon", "icon-small", "symbol-mono", "logo", "logo-white")
ICONS_STAMP = "_source.sha256"

# Se copian cuando el juego de la marca los trae y se borran del árbol cuando no: git los
# ignora y Flutter empaqueta todo flutter/assets/, así que un resto se colaría sin aviso.
OPTIONAL_ICON_TARGETS = (
    "flutter/assets/logo_light.png",
    "flutter/assets/logo_dark.png",
)

GITHUB_ENV_NAMES = ("BRAND_ID", "BRAND_APP_NAME", "BRAND_DISPLAY_NAME", "BRAND_COMPANY",
                    "BRAND_SERVER_HOST", "BRAND_QS_APP_NAME", "BRAND_QS_PROFILE", "BRAND_QS_SIGNED")


# ------------------------------------------------------------------- esquema

ID_RE = re.compile(r"[a-z][a-z0-9-]{1,15}")
_TEXT_CHARS = "A-Za-z0-9\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff"
TEXT_RE = re.compile("[%s][%s .,()+-]*" % (_TEXT_CHARS, _TEXT_CHARS))
HOST_RE = re.compile(r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{2,31}")
KEY_RE = re.compile(r"[A-Za-z0-9+/]{43}=")
API_RE = re.compile(r"https://([^/:]+)(?::([1-9][0-9]{0,4}))?((?:/[A-Za-z0-9_-]+)*)")
UPDATE_RE = re.compile(r"https://([^/:]+)/updates")
PACKAGE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}")
HOME_RE = re.compile(r"https://([^/:]+)((?:/[A-Za-z0-9._-]+)*)/")
ANDROID_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")
STAGING_RE = re.compile(r"[A-Za-z0-9_]{1,32}")
PROFILE_RE = re.compile(r"insist/editions/[a-z0-9][a-z0-9-]*\.json")
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")

FORBIDDEN_DOMAINS = ("github.com", "githubusercontent.com", "rustdesk.com")
RESERVED_NAMES = frozenset(["rdappnam", "con", "prn", "aux", "nul"]
                           + ["com%d" % n for n in range(1, 10)]
                           + ["lpt%d" % n for n in range(1, 10)])
PROVISIONAL_VALUES = ("server", "api", "update")

TOP_KEYS = ("schema", "id", "company", "app_name", "display_name", "description", "panel_title",
            "server", "update", "home_url", "android", "windows", "quicksupport", "icons",
            "provisional")
SECTION_KEYS = {
    "server": ("host", "relay", "key", "api"),
    "update": ("base_url", "package_id"),
    "android": ("application_id",),
    "windows": ("company_name", "staging_dir"),
    "quicksupport": ("app_name", "profile"),
    "icons": ("ink", "tile", "paper", "accent", "home_logo"),
}


def _check_keys(errors, where, value, expected):
    """Comprueba que `value` es un objeto con exactamente las claves esperadas, en orden."""
    if not isinstance(value, dict):
        errors.append("%s: debe ser un objeto" % (where or "el documento"))
        return False
    prefix = where + "." if where else ""
    unknown = [key for key in value if key not in expected]
    missing = [key for key in expected if key not in value]
    for key in unknown:
        errors.append("%s%s: clave desconocida" % (prefix, key))
    for key in missing:
        errors.append("%s%s: falta la clave" % (prefix, key))
    if not unknown and not missing and list(value) != list(expected):
        errors.append("%s: las claves deben ir en este orden: %s" % (where or "el documento", ", ".join(expected)))
    return not missing


def _check_text(errors, key, value, limit):
    if not isinstance(value, str):
        errors.append("%s: debe ser texto" % key)
    elif not TEXT_RE.fullmatch(value) or value.endswith(" ") or "  " in value:
        errors.append("%s: solo admite letras, dígitos, espacios sueltos y . , ( ) + -; "
                      "empieza por letra o dígito y no termina en espacio" % key)
    elif len(value) > limit:
        errors.append("%s: admite como máximo %d caracteres" % (key, limit))


def _host_problem(value):
    if not isinstance(value, str) or not HOST_RE.fullmatch(value):
        return "no es un nombre de host válido (minúsculas, con dominio)"
    for domain in FORBIDDEN_DOMAINS:
        if value == domain or value.endswith("." + domain):
            return "no puede ser %s ni un subdominio suyo" % domain
    return None


def _check_host(errors, key, value):
    problem = _host_problem(value)
    if problem:
        errors.append("%s: %s" % (key, problem))


def _check_name(errors, key, value):
    if not isinstance(value, str) or not NAME_RE.fullmatch(value):
        errors.append("%s: debe tener de 3 a 32 letras o dígitos ASCII y empezar por letra" % key)
    elif "rustdesk" in value.lower():
        errors.append("%s: no puede contener «rustdesk»" % key)
    elif value.lower() in RESERVED_NAMES:
        errors.append("%s: «%s» es un nombre reservado" % (key, value))


def _check_pattern(errors, key, value, pattern, what):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        errors.append("%s: %s" % (key, what))
        return False
    return True


def _check_url(errors, key, value, pattern, what):
    """Valida una URL https con su expresión y devuelve el host, o None."""
    match = pattern.fullmatch(value) if isinstance(value, str) else None
    if not match:
        errors.append("%s: %s" % (key, what))
        return None
    problem = _host_problem(match.group(1))
    if problem:
        errors.append("%s: el host %s" % (key, problem))
        return None
    return match


def _schema_errors(obj, brand_id):
    errors = []
    if not _check_keys(errors, "", obj, TOP_KEYS):
        return errors
    if type(obj["schema"]) is not int or obj["schema"] != 1:
        errors.append("schema: debe ser el entero 1")
    if not isinstance(obj["id"], str) or not ID_RE.fullmatch(obj["id"]):
        errors.append("id: debe cumplir ^[a-z][a-z0-9-]{1,15}$")
    elif obj["id"] != brand_id:
        errors.append("id: debe ser igual al nombre de la carpeta («%s»)" % brand_id)
    _check_text(errors, "company", obj["company"], 60)
    _check_name(errors, "app_name", obj["app_name"])
    _check_text(errors, "display_name", obj["display_name"], 40)
    _check_text(errors, "description", obj["description"], 60)
    _check_text(errors, "panel_title", obj["panel_title"], 60)

    server = obj["server"]
    if _check_keys(errors, "server", server, SECTION_KEYS["server"]):
        _check_host(errors, "server.host", server["host"])
        _check_host(errors, "server.relay", server["relay"])
        key_ok = isinstance(server["key"], str) and KEY_RE.fullmatch(server["key"]) is not None
        if key_ok:
            raw = base64.b64decode(server["key"], validate=True)
            key_ok = len(raw) == 32 and base64.b64encode(raw).decode("ascii") == server["key"]
        if not key_ok:
            errors.append("server.key: debe ser base64 estricto de 44 caracteres (32 bytes)")
        match = _check_url(errors, "server.api", server["api"], API_RE,
                           "debe ser https://<host>[:puerto][/ruta], sin barra final (nunca http)")
        if match and match.group(2) and int(match.group(2)) > 65535:
            errors.append("server.api: puerto fuera de rango")

    update = obj["update"]
    if _check_keys(errors, "update", update, SECTION_KEYS["update"]):
        _check_url(errors, "update.base_url", update["base_url"], UPDATE_RE,
                   "debe ser exactamente https://<host>/updates")
        _check_pattern(errors, "update.package_id", update["package_id"], PACKAGE_RE,
                       "debe cumplir ^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")

    match = _check_url(errors, "home_url", obj["home_url"], HOME_RE,
                       "debe ser https://<host>[/ruta]/ y terminar en barra")
    if match and any(set(segment) == {"."} for segment in match.group(2).split("/") if segment):
        errors.append("home_url: la ruta no admite segmentos «.» ni «..»")

    android = obj["android"]
    if _check_keys(errors, "android", android, SECTION_KEYS["android"]):
        if _check_pattern(errors, "android.application_id", android["application_id"], ANDROID_RE,
                          "debe ser un identificador de paquete en minúsculas (a.b.c)"):
            if len(android["application_id"]) > 100:
                errors.append("android.application_id: admite como máximo 100 caracteres")
            elif "rustdesk" in android["application_id"]:
                errors.append("android.application_id: no puede contener «rustdesk»")

    windows = obj["windows"]
    if _check_keys(errors, "windows", windows, SECTION_KEYS["windows"]):
        _check_text(errors, "windows.company_name", windows["company_name"], 60)
        if _check_pattern(errors, "windows.staging_dir", windows["staging_dir"], STAGING_RE,
                          "debe cumplir ^[A-Za-z0-9_]{1,32}$"):
            if windows["staging_dir"].lower() in RESERVED_NAMES:     # Windows no crea esa carpeta
                errors.append("windows.staging_dir: «%s» es un nombre reservado" % windows["staging_dir"])

    quick = obj["quicksupport"]
    if _check_keys(errors, "quicksupport", quick, SECTION_KEYS["quicksupport"]):
        _check_name(errors, "quicksupport.app_name", quick["app_name"])
        _check_pattern(errors, "quicksupport.profile", quick["profile"], PROFILE_RE,
                       "debe cumplir ^insist/editions/[a-z0-9][a-z0-9-]*\\.json$")

    icons = obj["icons"]
    if _check_keys(errors, "icons", icons, SECTION_KEYS["icons"]):
        for name in ("ink", "tile", "paper", "accent"):
            _check_pattern(errors, "icons." + name, icons[name], COLOR_RE, "debe ser un color #rrggbb")
        if type(icons["home_logo"]) is not bool:
            errors.append("icons.home_logo: debe ser true o false")

    provisional = obj["provisional"]
    if (not isinstance(provisional, list)
            or any(not isinstance(item, str) or item not in PROVISIONAL_VALUES for item in provisional)
            or provisional != [item for item in PROVISIONAL_VALUES if item in provisional]):
        errors.append("provisional: debe ser una lista sin repetidos tomada de "
                      "[server, api, update], en ese orden")
    return errors


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BrandError("clave repetida: %s" % key)
        result[key] = value
    return result


def _reject_constant(name):
    raise BrandError("valor numérico no admitido: %s" % name)


# -------------------------------------------------------------------- marcas

def _check_id(brand_id):
    if not isinstance(brand_id, str) or not ID_RE.fullmatch(brand_id):
        raise BrandError("identificador de marca inválido (%r): debe cumplir ^[a-z][a-z0-9-]{1,15}$" % (brand_id,))


def brand_ids(root="."):
    """Carpetas de insist/brands, ordenadas."""
    base = Path(root) / BRANDS_DIR
    if not base.is_dir():
        return []
    return sorted(entry.name for entry in base.iterdir() if entry.is_dir() and not entry.name.startswith("."))


def load_brand(brand_id, root="."):
    """Lee y valida insist/brands/<id>/brand.json. Añade la clave "derived"."""
    _check_id(brand_id)
    relative = "%s/%s/brand.json" % (BRANDS_DIR, brand_id)
    path = Path(root) / relative
    if not path.is_file():
        raise BrandError("%s: no existe la marca «%s»" % (relative, brand_id))
    data = path.read_bytes().replace(b"\r\n", b"\n")
    try:
        text = data.decode("utf-8")
        obj = json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, BrandError) as error:
        raise BrandError("%s: no es JSON válido en UTF-8 (%s)" % (relative, error))
    errors = _schema_errors(obj, brand_id)
    if errors:
        raise BrandError("\n".join("%s: %s" % (relative, error) for error in errors))
    if json.dumps(obj, indent=2, ensure_ascii=False) + "\n" != text:
        raise BrandError("%s: no está en forma canónica (json.dumps con indent=2 y "
                         "ensure_ascii=False, más un salto de línea final)" % relative)

    brand = dict(obj)
    update_host = UPDATE_RE.fullmatch(obj["update"]["base_url"]).group(1)
    brand["derived"] = {
        "app_lower": obj["app_name"].lower(),
        "version_check_url": obj["server"]["api"] + "/api/version/latest",
        "update_host": update_host,
        "update_origin_slash": "https://%s/" % update_host,
        "download_prefix": obj["update"]["base_url"] + "/releases/download/",
        "release_tag_prefix": obj["update"]["base_url"] + "/releases/tag/",
        "home_host": HOME_RE.fullmatch(obj["home_url"]).group(1),
        "qs_signed": obj["quicksupport"]["profile"][:-len(".json")] + ".custom.txt",
        "brand_sha256": hashlib.sha256(data).hexdigest(),
        "msi_upgrade_code": str(uuid.uuid5(uuid.NAMESPACE_OID, obj["app_name"] + ".exe")),
    }
    return brand


def validate_all(root="."):
    """Valida el esquema de todas las marcas y los valores que deben ser únicos entre ellas."""
    ids = brand_ids(root)
    if not ids:
        raise BrandError("%s: no hay ninguna marca" % BRANDS_DIR)
    errors, brands = [], []
    for brand_id in ids:
        try:
            brands.append(load_brand(brand_id, root))
        except BrandError as error:
            errors.append(str(error))
    seen = {}

    def claim(what, value, owner):
        other = seen.setdefault((what, value), owner)
        if other != owner:
            errors.append("%s repetido: «%s» (%s y %s)" % (what, value, other, owner))

    for brand in brands:
        owner = "%s/%s/brand.json" % (BRANDS_DIR, brand["id"])
        names = (brand["app_name"], brand["quicksupport"]["app_name"])
        if names[0].lower() == names[1].lower():
            errors.append("%s: app_name y quicksupport.app_name no pueden coincidir" % owner)
        for name in sorted(set(name.lower() for name in names)):
            claim("nombre de app (sin distinguir mayúsculas)", name, owner)
        claim("server.key", brand["server"]["key"], owner)
        claim("host de actualizaciones", brand["derived"]["update_host"], owner)
        claim("update.package_id", brand["update"]["package_id"], owner)
        claim("android.application_id", brand["android"]["application_id"], owner)
        claim("windows.staging_dir (sin distinguir mayúsculas)", brand["windows"]["staging_dir"].lower(), owner)
        # Un perfil lleva un solo app-name: compartido, el binario de la otra marca lo rechazaría
        # y su «QuickSupport» saldría como edición completa.
        claim("quicksupport.profile", brand["quicksupport"]["profile"], owner)
    if errors:
        raise BrandError("\n".join(errors))


def current_brand(root="."):
    """Identificador de la marca aplicada, leído de libs/hbb_common/src/brand.rs."""
    current = _read_text(Path(root) / BRAND_RS, BRAND_RS)
    if current is None:
        raise BrandError("%s: no existe; el árbol no tiene ninguna marca aplicada" % BRAND_RS)
    found = re.findall(r'(?m)^pub const BRAND_ID: &str = "([a-z][a-z0-9-]{1,15})";$', current[0])
    if len(found) != 1:
        raise BrandError("%s: no se reconoce BRAND_ID" % BRAND_RS)
    return found[0]


# ---------------------------------------------------------------- generación

def _read_text(path, relative):
    """-> (texto con finales LF, si el archivo usa CRLF), o None si no existe."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise BrandError("%s: no es UTF-8" % relative)
    return text.replace("\r\n", "\n"), b"\r\n" in data


def _write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:      # en el sitio: conserva permisos
        handle.write(data)


def _literal_body(value):
    """Valor apto para un literal de cadena de Rust o de Dart sin necesidad de escapes."""
    if not isinstance(value, str) or any(char in value for char in "\"'\\$\r\n"):
        raise BrandError("valor no apto para un literal de Rust o Dart: %r" % (value,))
    return value


def _rust(value):
    return '"%s"' % _literal_body(value)


def _dart(value):
    return "'%s'" % _literal_body(value)


def _plain(value):
    """Valor apto para insertarse en .rc, TOML, Gradle, XML, Kotlin y plist sin escapes."""
    if not isinstance(value, str) or any(char in value for char in "\"'\\$<>&\r\n"):
        raise BrandError("valor no apto para insertarse en un archivo gestionado: %r" % (value,))
    return value


def _rs_header(brand_id):
    return ("// @generated by insist/branding/apply.py from insist/brands/%s/brand.json." % brand_id,
            "// Do not edit: run `python3 insist/branding/apply.py <brand>`.")


def _dart_header(brand_id):
    return ("// GENERATED by insist/branding/apply.py from insist/brands/%s/brand.json." % brand_id,
            "// Do not edit: run `python3 insist/branding/apply.py <brand>`.")


def _brand_rs(brand):
    derived = brand["derived"]
    constants = (
        ("BRAND_ID", brand["id"]),
        ("APP_NAME", brand["app_name"]),
        ("QS_APP_NAME", brand["quicksupport"]["app_name"]),
        ("RENDEZVOUS_SERVER", brand["server"]["host"]),
        ("RS_PUB_KEY", brand["server"]["key"]),
        ("API_SERVER", brand["server"]["api"]),
        ("VERSION_CHECK_URL", derived["version_check_url"]),
        ("UPDATE_HOST", derived["update_host"]),
        ("UPDATE_ORIGIN_SLASH", derived["update_origin_slash"]),
        ("UPDATE_DOWNLOAD_PREFIX", derived["download_prefix"]),
        ("UPDATE_PACKAGE_ID", brand["update"]["package_id"]),
        ("UPDATE_FILE_PREFIX", brand["app_name"] + "-"),
        ("WIN_STAGING_DIR", brand["windows"]["staging_dir"]),
    )
    lines = list(_rs_header(brand["id"])) + [""]
    lines += ["pub const %s: &str = %s;" % (name, _rust(value)) for name, value in constants]
    return "\n".join(lines) + "\n"


def _brand_dart(brand):
    derived = brand["derived"]
    constants = (
        ("kBrandId", brand["id"]),
        ("kBrandHomeUrl", brand["home_url"]),
        ("kBrandHomeHost", derived["home_host"]),
        ("kBrandReleaseTagUrlPrefix", derived["release_tag_prefix"]),
    )
    lines = list(_dart_header(brand["id"])) + [""]
    lines += ["const String %s = %s;" % (name, _dart(value)) for name, value in constants]
    return "\n".join(lines) + "\n"


def _client_json(brand):
    # Nunca lleva "app-name": src/common.rs lo convertiría en un cambio de nombre en ejecución.
    server = brand["server"]
    document = {
        "override-settings": {
            "custom-rendezvous-server": server["host"],
            "relay-server": server["relay"],
            "api-server": server["api"],
            "key": server["key"],
            "hide-server-settings": "Y",
            "hide-powered-by-me": "Y",
        },
        "default-settings": {
            "allow-auto-update": "Y",
            "enable-check-update": "Y",
            "enable-lan-discovery": "N",
        },
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _rule_values(brand, sciter):
    """Valores de cada regla, en el orden de sus coincidencias."""
    name, display = brand["app_name"], brand["display_name"]
    return {
        "W1": [brand["windows"]["company_name"]],
        "W2": [brand["description"]],
        "W3": [name + ".exe"],
        "W4": [name],
        "W5": [name],
        "W6": [name + ".exe"],
        "W7": [brand["description"]],
        "A1": [brand["android"]["application_id"]],
        "A2": [display],
        "A3": [display + " Input"],
        "A4": [brand["derived"]["app_lower"]],
        "A5": [display],
        "A6": [display],
        "A7": [display],
        "A8": [display],
        "A9": [display],
        "A10": [display],
        "A11": [display],
        "I1": [display],
        "M1": [name],
        "M2": [brand["android"]["application_id"]] * 3,
        "S1": sciter,
    }


def plan(brand_id, root="."):
    """Contenido que debe tener cada archivo gestionado para la marca.

    Devuelve {ruta: texto con finales LF | bytes | None}; None es un archivo que no debe
    existir. Lanza BrandError si un ancla no coincide el número exacto de veces o falta
    un icono; en ese caso no se ha escrito nada.
    """
    root = Path(root)
    brand = load_brand(brand_id, root)
    icons = root / BRANDS_DIR / brand_id / "icons"
    icons_relative = "%s/%s/icons" % (BRANDS_DIR, brand_id)
    errors = []

    def icon(relative):
        source = icons / relative
        if not source.is_file():
            errors.append("%s/%s: falta el icono" % (icons_relative, relative))
            return None
        return source.read_bytes()

    sciter = []
    for relative in SCITER_ICONS:
        data = icon(relative)
        if data is not None and not data.startswith(b"\x89PNG\r\n\x1a\n"):
            errors.append("%s/%s: no es un PNG" % (icons_relative, relative))
        sciter.append(base64.b64encode(data or b"").decode("ascii"))
    values = _rule_values(brand, sciter)

    planned = {
        BRAND_RS: _brand_rs(brand),
        BRAND_DART: _brand_dart(brand),
        CLIENT_JSON: _client_json(brand),
    }
    for path in PATCHED_FILES:
        current = _read_text(root / path, path)
        if current is None:
            errors.append("%s: no existe" % path)
            continue
        text = current[0]
        for rule, rule_path, pattern, count in RULES:
            if rule_path != path:
                continue
            regex = re.compile(pattern)
            found = sum(1 for _ in regex.finditer(text))
            if found != count:
                errors.append("%s: la regla %s debía coincidir %d vez/veces y coincide %d"
                              % (path, rule, count, found))
                continue
            pending = iter([_plain(value) for value in values[rule]])
            text = regex.sub(lambda match: match.group(1) + next(pending) + match.group(2), text)
        planned[path] = text
    for relative in ICON_TARGETS:
        planned[relative] = icon(relative)
    for relative in OPTIONAL_ICON_TARGETS:
        source = icons / relative
        planned[relative] = source.read_bytes() if source.is_file() else None
    if brand["icons"]["home_logo"]:
        for relative in OPTIONAL_ICON_TARGETS:
            if planned[relative] is None:
                errors.append("%s/%s: falta el icono (icons.home_logo es true)" % (icons_relative, relative))
    if errors:
        raise BrandError("\n".join(errors))
    return planned


def _differs(path, relative, wanted):
    if wanted is None:
        return path.exists() or path.is_symlink()
    if isinstance(wanted, bytes):
        return not path.is_file() or path.read_bytes() != wanted
    current = _read_text(path, relative)
    return current is None or current[0] != wanted


def diff(brand_id, root="."):
    """Rutas gestionadas cuyo contenido no es el de la marca (sin escribir nada)."""
    root = Path(root)
    return [relative for relative, wanted in plan(brand_id, root).items()
            if _differs(root / relative, relative, wanted)]


def _write_text(path, text, crlf):
    _write_bytes(path, (text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def apply_brand(brand_id, root="."):
    """Escribe los archivos gestionados que difieren. Devuelve las rutas cambiadas."""
    root = Path(root)
    planned = plan(brand_id, root)      # valida todo antes de tocar el árbol
    changed = [relative for relative, wanted in planned.items() if _differs(root / relative, relative, wanted)]
    if not changed:
        return changed
    # brand.rs dice qué marca hay aplicada (current_brand). Mientras se escribe el resto no
    # nombra ninguna y recibe su contenido al final: si algo falla a medias, el árbol no se
    # identifica como ninguna marca (ni compila) en lugar de quedar mezclado y pasar por una.
    marker = root / BRAND_RS
    existing = _read_text(marker, BRAND_RS)
    marker_crlf = existing is not None and existing[1]
    _write_text(marker, PENDING_MARKER, marker_crlf)
    for relative in changed:
        if relative == BRAND_RS:
            continue
        path, wanted = root / relative, planned[relative]
        if wanted is None:
            path.unlink()
        elif isinstance(wanted, bytes):
            _write_bytes(path, wanted)
        else:
            current = _read_text(path, relative)
            _write_text(path, wanted, current is not None and current[1])
    _write_text(marker, planned[BRAND_RS], marker_crlf)
    return changed


# ------------------------------------------------- vigencia del juego de iconos

def icons_source_digest(brand_id, root="."):
    """sha256 de los cinco maestros (con finales LF) y de la paleta «icons» de la marca.

    Es el mismo cálculo que build_icons.source_digest; una prueba lo comprueba.
    """
    root = Path(root)
    brand = load_brand(brand_id, root)
    digest = hashlib.sha256()
    for name in ICON_MASTERS:
        relative = "%s/%s/masters/%s.svg" % (BRANDS_DIR, brand_id, name)
        path = root / relative
        if not path.is_file():
            raise BrandError("%s: falta el maestro" % relative)
        data = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(("%s.svg %d\n" % (name, len(data))).encode("ascii") + data)
    digest.update(json.dumps(brand["icons"], sort_keys=True).encode("ascii"))
    return digest.hexdigest()


def stale_icons(brand_id, root="."):
    """None si el juego de iconos se generó con los maestros y la paleta actuales; si no, el motivo."""
    stamp = Path(root) / BRANDS_DIR / brand_id / "icons" / ICONS_STAMP
    if not stamp.is_file():
        return "falta %s: el juego no se generó completo con build_icons.py" % ICONS_STAMP
    if stamp.read_bytes().decode("ascii", "replace").strip() != icons_source_digest(brand_id, root):
        return "el juego de iconos no corresponde a los maestros o a la paleta actuales"
    return None


# ---------------------------------------------------------- restos de otra marca

def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            for found in _strings(item):
                yield found
    elif isinstance(value, list):
        for item in value:
            for found in _strings(item):
                yield found


def _spans(line, needle):
    start = line.find(needle)
    while start != -1:
        yield start, start + len(needle)
        start = line.find(needle, start + 1)


def scan_leftovers(brand_id, root="."):
    """Restos de otra marca en los doce archivos de texto gestionados, tal como están.

    No cuentan los valores de la propia marca aplicada ni las dos líneas de cabecera de
    los archivos generados. Falla con el app_name, display_name, company, server.host,
    host de actualizaciones, android.application_id o quicksupport.app_name de cualquier
    otra marca y, si la marca aplicada no es insist, con «insist» en cualquier grafía.
    """
    root = Path(root)
    brand = load_brand(brand_id, root)
    own = sorted(set(value for value in _strings(brand) if value))
    needles = []
    for other_id in brand_ids(root):
        if other_id == brand_id:
            continue
        other = load_brand(other_id, root)
        for value in (other["app_name"], other["display_name"], other["company"], other["server"]["host"],
                      other["derived"]["update_host"], other["android"]["application_id"],
                      other["quicksupport"]["app_name"]):
            if (value, other_id) not in needles:
                needles.append((value, other_id))
    headers = {BRAND_RS: _rs_header(brand_id), BRAND_DART: _dart_header(brand_id)}
    insist = re.compile(r"(?i)insist") if brand_id != "insist" else None

    leftovers = []
    for relative in TEXT_FILES:
        current = _read_text(root / relative, relative)
        if current is None:
            continue
        for number, line in enumerate(current[0].split("\n"), 1):
            if line in headers.get(relative, ()):
                continue
            hits = [(span, "«%s» de la marca %s" % (value, other_id))
                    for value, other_id in needles for span in _spans(line, value)]
            if insist:
                hits += [(match.span(), "«%s»" % match.group(0)) for match in insist.finditer(line)]
            if not hits:
                continue
            covered = [span for value in own for span in _spans(line, value)]
            for (start, end), what in hits:
                if not any(low <= start and end <= high for low, high in covered):
                    leftovers.append("%s:%d: queda %s" % (relative, number, what))
    return leftovers


# -------------------------------------------------------------------- salidas

def show_table(brand):
    """Tabla Markdown con los valores resueltos de la marca."""
    derived, server = brand["derived"], brand["server"]
    rows = (
        ("Marca", brand["id"]),
        ("sha256 de brand.json", derived["brand_sha256"]),
        ("Valores provisionales", ", ".join(brand["provisional"]) or "ninguno"),
        ("Empresa", brand["company"]),
        ("Nombre de la app", brand["app_name"]),
        ("Nombre visible", brand["display_name"]),
        ("Descripción", brand["description"]),
        ("Empresa en Windows", brand["windows"]["company_name"]),
        ("Servidor", server["host"]),
        ("Relay", server["relay"]),
        ("Llave pública del servidor", server["key"]),
        ("API", server["api"]),
        ("Consulta de versión", derived["version_check_url"]),
        ("Base de actualizaciones", brand["update"]["base_url"]),
        ("Id. del paquete de actualización", brand["update"]["package_id"]),
        ("Sitio", brand["home_url"]),
        ("Id. de Android", brand["android"]["application_id"]),
        ("Directorio de staging (Windows)", brand["windows"]["staging_dir"]),
        ("UpgradeCode del MSI (informativo)", derived["msi_upgrade_code"]),
        ("Nombre de QuickSupport", brand["quicksupport"]["app_name"]),
        ("Perfil de QuickSupport", brand["quicksupport"]["profile"]),
    )
    lines = ["| Campo | Valor |", "|---|---|"]
    lines += ["| %s | `%s` |" % row for row in rows]
    return "\n".join(lines) + "\n"


def github_env(brand):
    """Líneas NOMBRE=valor para $GITHUB_ENV, en UTF-8."""
    values = (brand["id"], brand["app_name"], brand["display_name"], brand["windows"]["company_name"],
              brand["server"]["host"], brand["quicksupport"]["app_name"], brand["quicksupport"]["profile"],
              brand["derived"]["qs_signed"])
    return "".join("%s=%s\n" % (name, _plain(value)) for name, value in zip(GITHUB_ENV_NAMES, values)).encode("utf-8")


def build_manifest(brand_id, files, root="."):
    """Manifiesto de la compilación: qué marca se compiló y el sha256 de cada instalador."""
    brand = load_brand(brand_id, root)
    applied = current_brand(root)
    if applied != brand_id:
        raise BrandError("el árbol tiene aplicada la marca «%s», no «%s»" % (applied, brand_id))
    hashes = {}
    for item in files:
        path = Path(item)
        if not path.is_file():
            raise BrandError("%s: no existe el archivo" % item)
        if path.name in hashes:
            raise BrandError("%s: nombre de archivo repetido" % path.name)
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        hashes[path.name] = digest.hexdigest()
    document = {
        "brand": brand["id"],
        "brand_sha256": brand["derived"]["brand_sha256"],
        "commit": os.environ.get("GITHUB_SHA", ""),
        "files": hashes,
        "provisional": list(brand["provisional"]),
        "schema": 1,
    }
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8")


# ----------------------------------------------------------------------- main

def _parser():
    parser = argparse.ArgumentParser(
        prog="apply.py", description="Aplica una marca de insist/brands al árbol del cliente.")
    parser.add_argument("brand", nargs="?", metavar="id", help="carpeta de insist/brands (insist, dtc...)")
    parser.add_argument("--check", action="store_true",
                        help="no escribe: lista las rutas que difieren y sale con 1 si hay alguna")
    parser.add_argument("--show", action="store_true",
                        help="no escribe: imprime la tabla Markdown de valores resueltos")
    parser.add_argument("--manifest", nargs="+", metavar="RUTA",
                        help="SALIDA ARCHIVO [ARCHIVO...]: escribe el manifiesto de la compilación")
    parser.add_argument("--current", action="store_true", help="imprime la marca aplicada al árbol")
    parser.add_argument("--list", action="store_true", help="imprime los identificadores de las marcas")
    parser.add_argument("--github-env", action="store_true",
                        help="tras aplicar, añade las variables BRAND_* al archivo de $GITHUB_ENV")
    parser.add_argument("--no-provisional", action="store_true",
                        help="sale con 3 si la marca tiene valores provisionales")
    parser.add_argument("--root", metavar="DIR", help="raíz del árbol del cliente (por defecto, este repositorio)")
    return parser


def _run(args, parser):
    if args.brand is not None:
        _check_id(args.brand)           # antes de tocar el sistema de archivos
    root = Path(args.root) if args.root else Path(__file__).resolve().parent.parent.parent
    modes = [name for name in ("check", "show", "manifest", "current", "list") if getattr(args, name)]
    if len(modes) > 1:
        parser.error("--%s y --%s no se pueden combinar" % (modes[0], modes[1]))
    mode = modes[0] if modes else "apply"

    if mode in ("current", "list"):
        if args.brand is not None or args.github_env or args.no_provisional:
            parser.error("--%s no admite más argumentos que --root" % mode)
        if mode == "current":
            print(current_brand(root))
        else:
            for brand_id in brand_ids(root):
                print(brand_id)
        return 0

    if args.brand is None:
        parser.error("falta el identificador de la marca")
    if args.github_env and mode != "apply":
        parser.error("--github-env solo se usa al aplicar la marca")
    if mode == "manifest" and len(args.manifest) < 2:
        parser.error("--manifest necesita SALIDA y al menos un ARCHIVO")
    if args.github_env and not os.environ.get("GITHUB_ENV"):
        parser.error("--github-env necesita la variable de entorno GITHUB_ENV")

    validate_all(root)
    brand = load_brand(args.brand, root)
    if brand["provisional"]:
        listed = ", ".join(brand["provisional"])
        if args.no_provisional:
            print("error: la marca «%s» tiene valores provisionales (%s) y se pidió --no-provisional"
                  % (brand["id"], listed), file=sys.stderr)
            return 3
        print("aviso: la marca «%s» tiene valores provisionales (%s): sus instaladores no se pueden publicar"
              % (brand["id"], listed), file=sys.stderr)

    if mode == "show":
        sys.stdout.write(show_table(brand))
        return 0
    if mode == "check":
        differing = diff(args.brand, root)
        for relative in differing:
            print(relative)
        if differing:
            print("%d archivo(s) no corresponden a la marca «%s»" % (len(differing), brand["id"]), file=sys.stderr)
            return 1
        return 0
    if mode == "manifest":
        data = build_manifest(args.brand, args.manifest[1:], root)
        _write_bytes(Path(args.manifest[0]), data)
        print("Manifiesto de la marca «%s»: %s" % (brand["id"], args.manifest[0]))
        return 0

    changed = apply_brand(args.brand, root)
    if args.github_env:
        with open(os.environ["GITHUB_ENV"], "ab") as handle:
            handle.write(github_env(brand))
    for relative in changed:
        print("%s: %s" % ("actualizado" if (root / relative).exists() else "eliminado", relative))
    print("Marca «%s» aplicada: %d archivo(s) cambiado(s).\n" % (brand["id"], len(changed)))
    sys.stdout.write(show_table(brand))
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return _run(args, parser)
    except BrandError as error:
        print("error: %s" % error, file=sys.stderr)
        return 2
    except OSError as error:            # sin permiso de escritura, disco lleno...
        print("error: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
