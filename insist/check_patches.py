#!/usr/bin/env python3
"""Verifica que el fork conserva sus invariantes de seguridad. Sale con 1 si falta alguno.

Uso: python3 insist/check_patches.py [--brand ID]

Sin argumentos se espera la marca «insist», que es la del árbol versionado. Con --brand ID
se comprueba un árbol al que se aplicó esa marca (python3 insist/branding/apply.py ID).
Se ejecuta en CI antes de compilar y después de cada sincronización con upstream.
"""
import argparse, base64, bisect, hashlib, importlib.util, json, os, re, shutil, subprocess, sys
from urllib.parse import urlsplit

# Huella de cada insist/brands/<id>/brand.json: sha256 del archivo con saltos de línea LF.
# Es un candado independiente de hosts.yml y de apply.py: cambiar el servidor, la llave o
# el host de actualizaciones de una marca exige editar también su línea aquí.
BRAND_PINS = {
    "insist": "2ad4a94cb66019de2644d8d6c7a1874c18df2b5637db177917a0a7657a40e455",
    "dtc": "9b82e5d0a769cd6105b02391c4876c141fd2ce7652fb79b22889dc02dc87cdec",
}

parser = argparse.ArgumentParser(description="Verifica los invariantes de seguridad del fork para una marca.")
parser.add_argument("--brand", default="insist", metavar="ID",
                    help="marca que debe estar aplicada en el árbol (por defecto: insist)")
BRAND = parser.parse_args().brand
if not re.fullmatch(r"[a-z][a-z0-9-]{1,15}", BRAND):
    parser.error("identificador de marca inválido")

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode = True  # importar apply.py no debe dejar __pycache__ en el árbol
errors = []

def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()

def require(path, needle, why):
    if needle not in read(path):
        errors.append(f"FALTA  {path}: {why}\n       se esperaba: {needle}")

def forbid(path, needle, why):
    if needle in read(path):
        errors.append(f"SOBRA  {path}: {why}\n       aparece: {needle}")

# 1. Las marcas son válidas, cada una tiene su huella y el árbol tiene aplicada la esperada
APPLY = "insist/branding/apply.py"
BRANDS_DIR = "insist/brands"
BRAND_RS = "libs/hbb_common/src/brand.rs"
BRAND_DART = "flutter/lib/brand.dart"
apply = None
brands = {}
try:
    module_spec = importlib.util.spec_from_file_location("insist_branding_apply", APPLY)
    apply = importlib.util.module_from_spec(module_spec)
    sys.modules[module_spec.name] = apply
    module_spec.loader.exec_module(apply)
except (Exception, SystemExit) as error:
    apply = None
    errors.append(f"FALTA  {APPLY}: no se pudo cargar el generador de marcas ({error!r})")

def update_host(brand):
    return brand.get("derived", {}).get("update_host") or urlsplit(brand["update"]["base_url"]).hostname

if apply:
    try:
        apply.validate_all()
    except Exception as error:
        errors.append(f"FALTA  {BRANDS_DIR}: hay marcas inválidas ({error})")
    try:
        brand_ids = list(apply.brand_ids())
    except Exception as error:
        brand_ids = []
        errors.append(f"FALTA  {BRANDS_DIR}: no se pudieron listar las marcas ({error})")
    for brand_id in brand_ids:
        source = f"{BRANDS_DIR}/{brand_id}/brand.json"
        try:
            with open(source, "rb") as f:
                digest = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
            if BRAND_PINS.get(brand_id) != digest:
                errors.append(f"FALTA  {source}: su huella no es la de BRAND_PINS en insist/check_patches.py\n"
                              f"       si el cambio es deliberado, la línea debe ser: \"{brand_id}\": \"{digest}\",")
            brands[brand_id] = apply.load_brand(brand_id)
        except Exception as error:
            errors.append(f"FALTA  {source}: marca ilegible o inválida ({error})")
    # Los iconos de cada marca son los que salen de sus maestros y de su paleta actuales
    # (CI los copia tal cual: un juego de otra revisión se compilaría sin que nada lo notara).
    for brand_id in sorted(brands):
        try:
            stale = apply.stale_icons(brand_id)
        except Exception as error:
            stale = f"no se pudo comprobar la huella de sus maestros ({error})"
        if stale:
            errors.append(f"FALTA  {BRANDS_DIR}/{brand_id}/icons: {stale}\n"
                          f"       ejecuta: python3 insist/branding/build_icons.py --brand {brand_id}")
    if os.path.isdir(BRANDS_DIR):
        for name in sorted(os.listdir(BRANDS_DIR)):
            if os.path.isdir(os.path.join(BRANDS_DIR, name)) and name not in brand_ids and not name.startswith((".", "_")):
                errors.append(f"SOBRA  {BRANDS_DIR}/{name}: carpeta de marca que el generador no reconoce")
    if BRAND not in brands:
        errors.append(f"FALTA  {BRANDS_DIR}/{BRAND}/brand.json: la marca {BRAND} no existe o no es válida")
    else:
        try:
            current = apply.current_brand()
            if current != BRAND:
                errors.append(f"FALTA  {BRAND_RS}: el árbol tiene aplicada la marca {current!r} y se esperaba {BRAND!r}\n"
                              f"       ejecuta: python3 {APPLY} {BRAND}")
        except Exception as error:
            errors.append(f"FALTA  {BRAND_RS}: no se pudo leer la marca aplicada ({error})")
        try:
            for path in apply.diff(BRAND):
                errors.append(f"FALTA  {path}: no corresponde a la marca {BRAND}; ejecuta: python3 {APPLY} {BRAND}")
        except Exception as error:
            errors.append(f"FALTA  {APPLY}: no se pudo comparar el árbol con la marca {BRAND} ({error})")
        try:
            for leftover in apply.scan_leftovers(BRAND):
                errors.append(f"SOBRA  resto de otra marca en un archivo generado: {leftover}")
        except Exception as error:
            errors.append(f"FALTA  {APPLY}: no se pudieron buscar restos de otras marcas ({error})")
expected = brands.get(BRAND)

# 2. El código escrito a mano lee la marca del módulo generado, no de literales
LIB = "libs/hbb_common/src/lib.rs"
CONFIG = "libs/hbb_common/src/config.rs"
require(LIB, "pub mod brand;", "módulo de la marca")
require(LIB, "const URL: &str = crate::brand::VERSION_CHECK_URL;", "consulta de versión")
require(CONFIG, "RwLock::new(crate::brand::APP_NAME.to_owned())", "nombre de la app")
require(CONFIG, "RENDEZVOUS_SERVERS: &[&str] = &[crate::brand::RENDEZVOUS_SERVER]", "servidor por defecto")
require(CONFIG, "RS_PUB_KEY: &str = crate::brand::RS_PUB_KEY", "llave pública del servidor")
require("src/common.rs", "url.host_str() != Some(hbb_common::brand::UPDATE_HOST)", "host del release")
require("src/common.rs", "hbb_common::brand::API_SERVER.to_owned()", "API por defecto")
require("src/common.rs", '["updates", "releases", "tag", release_id]', "ruta del release")
require("src/updater/artifact.rs", "hbb_common::brand::UPDATE_DOWNLOAD_PREFIX", "prefijo de descarga")
require("src/updater/artifact.rs", "url.starts_with(hbb_common::brand::UPDATE_ORIGIN_SLASH)", "origen de descarga")
require("src/updater/artifact.rs", "parsed.host_str() != Some(hbb_common::brand::UPDATE_HOST)", "host de descarga")
require("src/update_metadata.rs", "expected_package_id: hbb_common::brand::UPDATE_PACKAGE_ID,", "paquete de actualización de la marca")
require("src/platform/windows.rs", ".join(hbb_common::brand::WIN_STAGING_DIR)", "carpeta de preparación de la marca")

# 3. Ningún literal de marca en el código escrito a mano, y nada en ejecución apunta a
#    GitHub ni a la infraestructura de RustDesk
brand_literals = {}
for brand_id in sorted(brands):
    brand = brands[brand_id]
    for label, value in (("app_name", brand["app_name"]), ("quicksupport.app_name", brand["quicksupport"]["app_name"]),
                         ("server.host", brand["server"]["host"]), ("host de actualizaciones", update_host(brand)),
                         ("display_name", brand["display_name"]), ("company", brand["company"]),
                         ("android.application_id", brand["android"]["application_id"])):
        if value:
            brand_literals.setdefault(value, f"{label} de la marca {brand_id}")
FORBIDDEN = re.compile(
    r'api\.rustdesk\.com|admin\.rustdesk\.com|rs-[a-z]+\.rustdesk\.com|rustdesk\.com/download'
    r'|github\.com/rustdesk/rustdesk/releases|"github\.com"|https://github\.com/"')

# Código solo de pruebas en Rust: el elemento que sigue a #[cfg(test)] (un módulo, una
# función, un campo, una sentencia) o un `mod tests`, y nada más. Lo que viene después de
# ese elemento es código de producción y se revisa como el resto del archivo.
RUST_TOKEN = re.compile(
    r'//[^\n]*'                               # comentario de línea
    r'|/\*'                                   # comentario de bloque (se cierra aparte: anidan)
    r'|(?<![A-Za-z0-9_])[bc]?r(#*)"'          # cadena cruda (se cierra aparte)
    r'|"[^"\\]*(?:\\.[^"\\]*)*"'              # cadena
    r"|'(?:\\.[^']*|[^\\'\n])'"               # carácter (un tiempo de vida no lleva comilla de cierre)
    r'|#\[cfg\(test\)\]'
    r'|(?m:^[ \t]*mod[ \t]+tests\b)'
    r'|[{}()\[\];,]', re.S)
RUST_BLOCK_COMMENT = re.compile(r"/\*|\*/")

def test_only_lines(text):
    """Números de línea (desde 1) del código Rust que solo se compila para las pruebas."""
    starts = [0] + [match.end() for match in re.finditer(r"\n", text)]
    lines, pos, size = set(), 0, len(text)
    first = None    # línea del marcador cuyo elemento se está saltando
    depth = 0       # paréntesis, corchetes y llaves abiertos dentro de ese elemento
    body = False    # el elemento ya abrió su cuerpo { }
    while True:
        match = RUST_TOKEN.search(text, pos)
        if not match:
            break
        token, pos = match.group(0), match.end()
        if token.startswith("//"):
            continue
        if token == "/*":
            nesting = 1
            while nesting:
                inner = RUST_BLOCK_COMMENT.search(text, pos)
                if not inner:
                    pos = size
                    break
                nesting += 1 if inner.group(0) == "/*" else -1
                pos = inner.end()
            continue
        if match.group(1) is not None:
            end = text.find('"' + match.group(1), pos)
            pos = size if end < 0 else end + 1 + len(match.group(1))
            continue
        if token[0] in "\"'":
            continue
        marker = token.startswith("#[") or token.endswith("tests")
        if first is None:
            if marker:
                first, depth, body = bisect.bisect_right(starts, match.start()), 0, False
            continue
        if marker:
            continue
        ended = False
        if token in "([{":
            body = body or (token == "{" and depth == 0)
            depth += 1
        elif token in ")]}":
            depth -= 1
            ended = depth < 0 or (depth == 0 and body)
        else:   # «;» o «,»: termina un elemento sin cuerpo (mod x;, un campo, una sentencia)
            ended = depth == 0
        if ended:
            lines.update(range(first, bisect.bisect_right(starts, match.start()) + 1))
            first = None
    if first is not None:   # sin cierre reconocible: hasta el final del archivo
        lines.update(range(first, len(starts) + 1))
    return lines

# El propio reconocedor se comprueba en cada ejecución: si dejara de ver el código de
# producción que sigue a un elemento de pruebas, el resto de este apartado no valdría.
SCANNER_SAMPLE = (
    "fn a() {}\n"                                       # 1
    "#[cfg(test)]\n"                                    # 2  función solo de pruebas...
    "pub fn only_for_tests() -> &'static str {\n"       # 3
    '    "}"\n'                                         # 4
    "}\n"                                               # 5
    'pub fn production() -> &\'static str { "x" }\n'    # 6  ...seguida de producción
    "struct S {\n"                                      # 7
    "    #[cfg(test)]\n"                                # 8  campo solo de pruebas
    "    probe: Option<u8>,\n"                          # 9
    "    real: u8,\n"                                   # 10
    "}\n"                                               # 11
    "#[cfg(test)]\n"                                    # 12 módulo con llaves dentro de
    "mod tests {\n"                                     # 13 caracteres, cadenas y comentarios
    "    const OPEN: char = '{';\n"                     # 14
    '    const RAW: &str = r#"}"#; // }\n'              # 15
    "    /* } /* } */ } */\n"                           # 16
    "}\n"                                               # 17
    "#[cfg(test)]\n"                                    # 18 módulo en otro archivo
    "mod more_tests;\n"                                 # 19
    "fn z<'a>(x: &'a str) -> &'a str { x }\n"           # 20
)
if test_only_lines(SCANNER_SAMPLE) != {2, 3, 4, 5, 8, 9, 12, 13, 14, 15, 16, 17, 18, 19}:
    errors.append("FALTA  insist/check_patches.py: el reconocedor de código de pruebas no delimita bien los "
                  "elementos #[cfg(test)]; la búsqueda de literales y de hosts externos no es fiable")

rust_brand_uses = {}
dart_brand_uses = {}
MANAGED_TEXT = set(getattr(apply, "TEXT_FILES", ())) if apply else set()
crates = sorted(name for name in os.listdir("libs") if os.path.isdir(os.path.join("libs", name, "src")))
for root in ["src"] + [f"libs/{name}/src" for name in crates] + ["flutter/lib", "flutter/android/app/src/main/kotlin"]:
    for folder, _, files in os.walk(root):
        if "/lang" in folder or "/generated" in folder:
            continue
        for name in files:
            if not name.endswith((".rs", ".dart", ".kt")):
                continue
            path = os.path.join(folder, name).replace(os.sep, "/")
            if name.endswith(".kt") and path in MANAGED_TEXT:
                continue    # los escribe apply.py; sus restos los busca scan_leftovers (apartado 1)
            text = read(path)
            # Constantes de marca que usa el código (también el de pruebas: debe compilar).
            if path not in (BRAND_RS, BRAND_DART):
                if name.endswith(".rs"):
                    for match in re.finditer(r"\b(?:hbb_common|crate)::brand::(?:\{([^}]*)\}|(\w+))", text):
                        for constant in re.findall(r"\w+", match.group(1) or match.group(2)):
                            rust_brand_uses.setdefault(constant, path)
                elif name.endswith(".dart"):
                    for constant in re.findall(r"\bkBrand\w+", text):
                        dart_brand_uses.setdefault(constant, path)
            if "test" in name:
                continue
            tests = test_only_lines(text) if name.endswith(".rs") else ()
            for number, line in enumerate(text.split("\n"), 1):
                if number in tests or line.lstrip().startswith(("//", "*", "/*")):
                    continue
                code = re.sub(r'(?<![:"\'])//.*$', "", line)
                if FORBIDDEN.search(code):
                    errors.append(f"SOBRA  {path}:{number}: host externo en ejecución\n       {code.strip()[:120]}")
                if path in (BRAND_RS, BRAND_DART):
                    continue
                for value, what in brand_literals.items():
                    if value in code:
                        errors.append(f"SOBRA  {path}:{number}: literal de marca ({what}); debe leerse del módulo de la marca\n"
                                      f"       {code.strip()[:120]}")

# Toda constante de marca que se usa existe en el archivo generado (si no, no compila).
for generated, pattern, uses in ((BRAND_RS, r"^pub const (\w+): &str = ", rust_brand_uses),
                                 (BRAND_DART, r"^const String (\w+) = ", dart_brand_uses)):
    if not os.path.isfile(generated):
        errors.append(f"FALTA  {generated}: archivo generado de la marca; ejecuta: python3 {APPLY} {BRAND}")
        continue
    defined = set(re.findall(pattern, read(generated), re.M))
    for constant, path in sorted(uses.items()):
        if constant not in defined:
            errors.append(f"FALTA  {generated}: no define {constant}, que usa {path}")

# 4. Directivas compiladas en el binario
BUILTIN = "res/insist-client.json"
BUILTIN_KEYS = {
    "override-settings": ("custom-rendezvous-server", "relay-server", "api-server", "key",
                          "hide-server-settings", "hide-powered-by-me"),
    "default-settings": ("allow-auto-update", "enable-check-update", "enable-lan-discovery"),
}
SERVER_KEYS = ("custom-rendezvous-server", "relay-server", "api-server", "key")
require("src/common.rs", 'include_str!("../res/insist-client.json")', "directivas integradas")

def brand_server(brand):
    server = brand["server"]
    return {"custom-rendezvous-server": server["host"], "relay-server": server["relay"],
            "api-server": server["api"], "key": server["key"]}

try:
    builtin_text = read(BUILTIN)
    cfg = json.loads(builtin_text)
    if not isinstance(cfg, dict) or sorted(cfg) != sorted(BUILTIN_KEYS):
        errors.append(f"FALTA  {BUILTIN}: debe tener exactamente las secciones {sorted(BUILTIN_KEYS)}")
    else:
        for section, keys in BUILTIN_KEYS.items():
            if not isinstance(cfg[section], dict) or sorted(cfg[section]) != sorted(keys):
                errors.append(f"FALTA  {BUILTIN}: {section} debe tener exactamente las claves {sorted(keys)}")
        forced = cfg["override-settings"] if isinstance(cfg["override-settings"], dict) else {}
        if forced.get("hide-server-settings") != "Y":
            errors.append(f"FALTA  {BUILTIN}: override-settings.hide-server-settings debe ser 'Y'")
        if expected:
            for key, value in brand_server(expected).items():
                if forced.get(key) != value:
                    errors.append(f"FALTA  {BUILTIN}: override-settings.{key} debe ser el de la marca {BRAND}: {value!r}")
    if '"app-name"' in builtin_text:
        errors.append(f"SOBRA  {BUILTIN}: app-name cambiaría el nombre de la app en ejecución")
except Exception as error:
    errors.append(f"FALTA  {BUILTIN}: no es JSON válido ({error})")

# 5. Actualizaciones solo con nuestra llave de firma
require("src/update_metadata.rs", 'key_id: "2026-insist-main"', "llave de firma propia")
require("src/update_metadata.rs", "236, 28, 77, 199, 178, 235, 157, 88, 236, 160, 237, 230, 99, 94, 56, 53, 188, 214, 234,", "llave de firma propia")
require("res/update/generate_update_metadata.py", 'KEY_ID = "2026-insist-main"', "id de llave del firmador")
forbid("src/update_metadata.rs", "2026-ed25519-main", "llave de firma de upstream")
if read("src/update_metadata.rs").count("TrustedUpdateKey {") != 2:  # definición del struct + una sola llave
    errors.append("SOBRA  src/update_metadata.rs: debe haber exactamente una llave de confianza")
forbid("src/common.rs", "pub fn check_software_update() {\n    if is_custom_client()", "bloqueo de actualización para cliente con marca")

# 6. CI: solo ejecución manual, y toda compilación aplica antes la marca pedida
for name in sorted(os.listdir(".github/workflows")):
    text = read(os.path.join(".github/workflows", name))
    block = re.search(r"^on:\n((?:[ \t].*\n|\n)*)", text, re.M)
    triggers = re.findall(r"^  ([a-z_]+):", block.group(1), re.M) if block else ["?"]
    extra = [t for t in triggers if t not in ("workflow_dispatch", "workflow_call")]
    if extra:
        errors.append(f"SOBRA  .github/workflows/{name}: disparadores automáticos {extra}")

CI = ".github/workflows/flutter-build.yml"
CI_ENTRY = ".github/workflows/insist-build.yml"
APPLY_STEP = (
    "      - name: Insist - aplicar marca\n"
    "        shell: bash\n"
    "        env:\n"
    "          BRAND: ${{ inputs.brand }}\n"
    '        run: python3 insist/branding/apply.py "$BRAND" --github-env\n'
)
ci_text = read(CI).replace("\r\n", "\n")
# Todo trabajo que descarga el código aplica la marca en el paso siguiente. Solo se libran
# los que no compilan nada: la validación de llaves y la firma de metadatos de upstream.
UNBRANDED_JOBS = {"validate-update-metadata-keys", "publish-signed-update-metadata"}
APPLY_BODY = APPLY_STEP[len("      - "):]
MANIFEST_CALL = 'python3 insist/branding/apply.py "$BRAND_ID" --manifest '
job_parts = re.split(r"^  ([A-Za-z0-9_-]+):[ \t]*\n", ci_text.partition("\njobs:\n")[2], flags=re.M)
checkouts = branded = 0
for job_name, job_body in zip(job_parts[1::2], job_parts[2::2]):
    if job_name in UNBRANDED_JOBS:
        continue
    steps = re.split(r"^      - ", job_body, flags=re.M)[1:]
    for index, step in enumerate(steps):
        if "uses: actions/checkout@" not in step:
            continue
        checkouts += 1
        following = steps[index + 1] if index + 1 < len(steps) else ""
        # El paso es exactamente el esperado: después solo hay líneas vacías o comentarios
        # (una clave añadida, como «if:», lo desactivaría).
        if following.startswith(APPLY_BODY) and all(not line.strip() or line.lstrip().startswith("#")
                                                    for line in following[len(APPLY_BODY):].split("\n")):
            branded += 1
        else:
            errors.append(f"FALTA  {CI}: el trabajo {job_name} descarga el código y su paso siguiente no es "
                          f"exactamente «Insist - aplicar marca»")
if checkouts < 11:
    errors.append(f"FALTA  {CI}: solo {checkouts} trabajos descargan el código y aplican la marca (se esperaban al menos 11)")
if ci_text.count(MANIFEST_CALL) != 1 or ci_text.count("insist/branding/apply.py") != branded + 1:
    errors.append(f"SOBRA  {CI}: insist/branding/apply.py solo debe aparecer en el paso «Insist - aplicar marca» de "
                  f"cada trabajo ({branded}) y en el manifiesto de la compilación (1); aparece "
                  f"{ci_text.count('insist/branding/apply.py')} veces")
require(CI, 'grep -a -F -q "\\"custom-rendezvous-server\\": \\"${BRAND_SERVER_HOST}\\"" ./rustdesk/librustdesk.dll',
        "comprobación de la marca dentro de la biblioteca compilada")
require(CI, 'grep -a -F -q "\\"custom-rendezvous-server\\": \\"${BRAND_SERVER_HOST}\\"" '
            '"./target/${{ matrix.job.target }}/release/liblibrustdesk.so"',
        "comprobación de la marca dentro de la biblioteca compilada de Android")
# Las líneas del workflow de entrada se exigen completas, con su sangría y su salto de línea:
# una coincidencia parcial la cumpliría también otra línea (las de --show, por ejemplo).
require(CI_ENTRY, '          python3 insist/branding/apply.py "$BRAND"\n'
                  '          python3 insist/check_patches.py --brand "$BRAND"\n',
        "la marca pedida se aplica y se verifican sus invariantes antes de compilar")
require(CI_ENTRY, "  build:\n    needs: [check]\n", "la compilación espera a la verificación de invariantes")
require(CI_ENTRY, '          [[ "$TARGETS" =~ ^[a-z-]+(,[a-z-]+)*$ ]] || { echo "::error::targets inválido"; exit 1; }\n',
        "la lista de plataformas es una sola línea de nombres separados por comas")
require(CI_ENTRY, "                windows|macos|android) ;;\n", "las marcas distintas de insist solo se compilan para windows, macos y android")
require(CI_ENTRY, '            python3 insist/branding/apply.py "$BRAND" --show --no-provisional > /dev/null\n',
        "una marca con valores provisionales no se compila sin pedirlo")
require(CI_ENTRY, "      brand: ${{ inputs.brand }}\n", "la marca pedida llega a la compilación")
for workflow in (CI, CI_ENTRY):
    for value, what in brand_literals.items():
        forbid(workflow, value, f"literal de marca ({what}); CI lee la marca de las variables BRAND_*")

# 7. Perfiles firmados (custom.txt): lo compilado es el valor por defecto y solo un
#    custom.txt firmado con la llave de ediciones, aplicado después, puede cambiarlo.
#    Un binario solo acepta los perfiles hechos para su marca.
EDITION_KEY = "0yHSGoBvCUXqCQputqLWeKIIVwzMXVkfswJYTiO0YVQ="
RUSTDESK_CUSTOM_KEY = "5Qbwsde3unUcJBtrx9ZkvUmwFNoExHzpryHuPUdqlWM="
SIGNER = "insist/editions/sign_edition.mjs"
common = read("src/common.rs")
require("src/common.rs", f'const EDITION_KEY: &str = "{EDITION_KEY}";', "llave pública de ediciones")
require("src/common.rs", "let Some(pk) = get_rs_pk(EDITION_KEY) else {", "custom.txt se verifica con la llave de ediciones")
forbid("src/common.rs", RUSTDESK_CUSTOM_KEY, "llave de RustDesk para custom.txt")
require(SIGNER, f"const PUBLIC_KEY = '{EDITION_KEY}';", "llave pública de ediciones del firmador")
require("src/common.rs", "    apply_builtin_client_config();\n    load_external_custom_client();\n",
        "lo compilado se aplica antes del custom.txt externo")
require("src/common.rs", "    apply_builtin_client_config();\n    read_signed_custom_client(config);\n",
        "lo compilado se aplica antes de un perfil recibido por FFI")
if common.count("apply_builtin_client_config();") != 2:
    errors.append("SOBRA  src/common.rs: lo compilado solo debe aplicarse justo antes de leer un custom.txt")
if common.count("sign::verify(&data, &pk)") != 1:
    errors.append("SOBRA  src/common.rs: debe haber una sola verificación de firma para custom.txt")
if common.count("apply_custom_client_config(") != 3:  # definición + lo compilado + lo verificado
    errors.append("SOBRA  src/common.rs: solo lo compilado y un custom.txt verificado pueden configurar el cliente")
require("src/common.rs",
        "    if profile_app_name != hbb_common::brand::APP_NAME\n"
        "        && profile_app_name != hbb_common::brand::QS_APP_NAME\n"
        "    {\n"
        '        log::error!("Custom client config is for another brand");\n'
        "        return;\n"
        "    }\n"
        "    apply_custom_client_config(data);\n"
        "}\n",
        "un perfil firmado solo vale para la marca cuyo nombre lleva")
# 7b. Edición Host: la copia que guarda el servicio (edition.txt) solo sustituye a un custom.txt
#     ausente y pasa por la misma lectura, firma y marca; la desinstalación la borra.
require("src/common.rs", '#[cfg(windows)]\npub const EDITION_COPY: &str = "edition.txt";\n',
        "nombre de la copia del perfil Host")
require("src/common.rs",
        '    let path = path.join("custom.txt");\n'
        "    // Insist: a host keeps its profile across updates that do not ship it (insist/EDICIONES.md).\n"
        "    #[cfg(windows)]\n"
        "    let path = if path.is_file() { path } else { path.with_file_name(EDITION_COPY) };\n"
        "    if path.is_file() {\n",
        "la copia del perfil Host solo se lee si falta custom.txt, con la misma verificación")
require("res/msi/Package/Components/RustDesk.wxs",
        '<Custom Action="RemoveEditionCopy" Before="RemoveFiles" Condition="REMOVE=&quot;ALL&quot; AND NOT UPGRADINGPRODUCTCODE"/>',
        "el MSI borra la copia del perfil Host al desinstalar, no al actualizar")
require(CI, 'python preprocess.py --arp --host -d ../../rustdesk', "el MSI Host siempre crea e inicia el servicio")

# Un perfil versionado es su .json más su .custom.txt firmado. Los ejemplos (dominios
# reservados) nunca se firman. El QuickSupport de cada marca usa el servidor compilado:
# no fija ninguno, o fija exactamente el de su marca.
EXAMPLE_DOMAIN = re.compile(r"(^|\.)(example\.(com|net|org)|example)$", re.I)
EDITIONS = "insist/editions"
NODE = shutil.which("node")
if not NODE:
    print("AVISO: sin node no se validan los perfiles ni sus firmas")

def host_of(value):
    value = re.sub(r"^[a-z]+://", "", value).split("/")[0]
    return re.sub(r":\d+$", "", value).strip("[]")

def profile_server(profile):
    forced = profile.get("override-settings", {})
    return {key: forced[key] for key in SERVER_KEYS if key in forced}

def is_example(server):
    return any(EXAMPLE_DOMAIN.search(host_of(value)) for key, value in server.items() if key != "key")

names = sorted(os.listdir(EDITIONS))
profiles = [n for n in names if n.endswith(".json")]
for name in names:
    if name.endswith(".custom.txt") and name[:-len(".custom.txt")] + ".json" not in profiles:
        errors.append(f"SOBRA  {EDITIONS}/{name}: custom.txt sin su perfil .json")
if "ejemplo-empresa.json" not in profiles:
    errors.append(f"FALTA  {EDITIONS}/ejemplo-empresa.json")
# Perfil cuya marca todavía no está versionada: mientras falte la carpeta de esa marca, su
# app-name sin dueño es un aviso y no un error.
PENDING_BRAND_PROFILES = {"insist/editions/dtc-quicksupport.json": "dtc"}
quicksupport_of = {}  # perfil -> marcas que lo empaquetan como su QuickSupport
accepted_names = set()  # app-name que acepta algún binario
for brand_id in sorted(brands):
    brand = brands[brand_id]
    accepted_names.update((brand["app_name"], brand["quicksupport"]["app_name"]))
    source = brand["quicksupport"]["profile"]
    quicksupport_of.setdefault(source, []).append(brand_id)
    if not os.path.isfile(source):
        errors.append(f"FALTA  {source}: perfil QuickSupport de la marca {brand_id}")
    elif not os.path.isfile(source[:-len(".json")] + ".custom.txt"):
        errors.append(f"FALTA  {source[:-len('.json')]}.custom.txt: QuickSupport de la marca {brand_id} sin firmar; "
                      f"fírmalo con {SIGNER}")
for name in profiles:
    source = f"{EDITIONS}/{name}"
    signed = source[:-len(".json")] + ".custom.txt"
    try:
        profile = json.loads(read(source))
        server = profile_server(profile)
        if server and len(server) != len(SERVER_KEYS):
            errors.append(f"FALTA  {source}: un perfil que cambia de servidor fija las cuatro claves {SERVER_KEYS}")
        if NODE:
            result = subprocess.run([NODE, SIGNER, "check", source], capture_output=True, text=True)
            if result.returncode != 0:
                errors.append(f"FALTA  {source}: perfil inválido\n       {result.stderr.strip()}")
        example = is_example(server)
        owners = quicksupport_of.get(source, [])
        # Cada marca que empaqueta este perfil lo comprueba contra sus propios valores: el
        # binario de una marca rechaza un perfil con otro app-name y quedaría sin restringir.
        for owner in owners:
            brand = brands[owner]
            if server and server != brand_server(brand):
                errors.append(f"SOBRA  {source}: el QuickSupport de la marca {owner} usa el servidor compilado: "
                              f"no fija ninguno o fija exactamente el de su marca")
            for key, value in {"app-name": brand["quicksupport"]["app_name"], "conn-type": "incoming",
                               "disable-installation": "Y"}.items():
                if profile.get(key) != value:
                    errors.append(f"FALTA  {source}: {key} debe ser {value!r} (QuickSupport de la marca {owner})")
        if not owners and brands and not example and profile.get("app-name") not in accepted_names:
            orphan = (f"{source}: su app-name no es el de ninguna marca de {BRANDS_DIR} (edición completa "
                      f"o QuickSupport); ningún binario compilado de este árbol aceptaría este perfil")
            pending = PENDING_BRAND_PROFILES.get(source)
            if pending and not os.path.isdir(f"{BRANDS_DIR}/{pending}"):
                print(f"AVISO: {orphan}")
            else:
                errors.append(f"SOBRA  {orphan}")
        if name == "ejemplo-empresa.json" and not example:
            errors.append(f"FALTA  {source}: el ejemplo debe fijar un servidor ficticio en example.com")
        if example:
            if os.path.isfile(signed):
                errors.append(f"SOBRA  {signed}: un perfil de ejemplo no se firma")
            continue
        if not os.path.isfile(signed):
            if not owners:  # el de un QuickSupport de marca ya se reportó arriba
                errors.append(f"FALTA  {signed}: perfil sin firmar; fírmalo con {SIGNER}")
            continue
        blob = base64.b64decode(read(signed).strip(), validate=True)
        if json.loads(blob[64:].decode("utf-8")) != profile:
            errors.append(f"FALTA  {signed}: no corresponde a {source}; vuelve a firmarlo con {SIGNER}")
        elif NODE:
            result = subprocess.run([NODE, SIGNER, "verify", signed, "--json", source],
                                    capture_output=True, text=True)
            if result.returncode != 0:
                errors.append(f"FALTA  {signed}: firma inválida\n       {result.stderr.strip()}")
    except Exception as error:
        errors.append(f"FALTA  {source}: perfil ilegible ({error})")

require(CI, 'cp "$BRAND_QS_SIGNED" ./rustdesk/custom.txt', "empaquetado de QuickSupport")
require(CI, "test ! -e ./rustdesk/custom.txt", "custom.txt fuera de ./rustdesk antes del MSI")
require(CI, "./SignOutput/${{ env.BRAND_QS_APP_NAME }}-*.exe", "publicación de QuickSupport")

# 8. Ninguna otra vía cambia el servidor ni la identidad
# 8a. El nombre del ejecutable no configura el cliente (Windows)
# Con el servicio instalado y activo, la ventana no arranca un servidor propio: espera al del
# servicio. Si lo arrancara, registraría otra llave para el mismo ID (docs/PARCHES.md, 2026-12-11).
require("src/server.rs", "if no_server || wait_for_service {", "la ventana espera al servidor del servicio")
require("src/server.rs",
        "let wait_for_service = crate::platform::is_installed()\n                    && crate::platform::is_self_service_running();",
        "la ventana espera al servidor del servicio")
require("libs/hbb_common/src/config.rs", "let id = branded_auto_id(&ma.bytes(), &APP_NAME.read().unwrap());",
        "el ID automático depende de la marca y no choca con un RustDesk normal")
require("src/platform/windows.rs", "std::thread::spawn(remove_legacy_rustdesk_on_our_server);",
        "el servicio quita el RustDesk normal registrado en nuestro servidor")
require("src/platform/windows.rs", "const INSIST_EXE_NAME_CONFIG: bool = false;", "configuración por nombre de archivo desactivada")
require("src/platform/windows.rs",
        "pub fn get_license_from_exe_name() -> ResultType<CustomServer> {\n    if !INSIST_EXE_NAME_CONFIG {\n        bail!(",
        "configuración por nombre de archivo desactivada")
# 8b. --config, la interfaz, el portapapeles y la consola guardan con Config::set_option(s),
#     que descarta toda clave presente en las directivas forzadas; lo compilado siempre
#     fuerza las cuatro del servidor (apartado 4) y un perfil solo puede sustituir su valor.
require(CONFIG, "    if overwrite.read().unwrap().contains_key(k)\n", "las directivas forzadas no se pueden guardar encima")
require(CONFIG, "        if !is_option_can_save(&OVERWRITE_SETTINGS, &k, &DEFAULT_SETTINGS, &v) {", "set_option respeta las directivas forzadas")
require(CONFIG, "        v.retain(|k, v| is_option_can_save(&OVERWRITE_SETTINGS, k, &DEFAULT_SETTINGS, v));", "set_options respeta las directivas forzadas")
require(CONFIG, "        get_or(\n            &OVERWRITE_SETTINGS,\n            &CONFIG2.read().unwrap().options,", "las directivas forzadas se leen antes que lo guardado")
# 8c. Solo el lector de custom.txt escribe las directivas forzadas y las integradas, nada fija
#     un servidor por fuera de ellas y el nombre de la app solo lo cambian los escritores conocidos
# Desde upstream 1.5.4 hay dos escritores más, ambos dentro de módulos #[cfg(test)]:
# src/hbbs_http/sync.rs (heartbeat_tests, pone y quita una opción) y
# src/ipc/unix_credentials.rs (tests, nombre temporal para el socket de prueba).
writers = {"OVERWRITE_SETTINGS": {"src/common.rs": 1, "src/hbbs_http/sync.rs": 2}, "EXE_RENDEZVOUS_SERVER": {"src/platform/windows.rs": 1},
           "PROD_RENDEZVOUS_SERVER": {},
           "BUILTIN_SETTINGS": {"src/common.rs": 1},
           "APP_NAME": {"src/common.rs": 1, "src/server.rs": 1, "src/trusted_devices/tests.rs": 1,
                        "src/ipc/unix_credentials.rs": 1}}
for root in ("src", "libs/base/src"):
    for folder, _, files in os.walk(root):
        for name in files:
            if not name.endswith(".rs"):
                continue
            path = os.path.join(folder, name).replace(os.sep, "/")
            text = re.sub(r"\s+", "", read(path))
            for static, allowed in writers.items():
                count = text.count(f"{static}.write()")
                if count != allowed.get(path, 0):
                    errors.append(f"SOBRA  {path}: escribe {static} {count} vez/veces; se esperaban {allowed.get(path, 0)}")

# 9. Ninguna llave privada versionada
try:
    tracked = [f for f in subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True)
               .stdout.decode().split("\0") if f]
except Exception:
    tracked = [os.path.join(folder, name)[2:] for folder, dirs, files in os.walk(".")
               for name in files if not folder.startswith(("./.git", "./target", "./build"))]
KEY_FIXTURES = {"libs/hbb_common/tests/data/websocket-key.pem"}  # llave de pruebas de upstream
KEY_NAME = re.compile(r"(seed|secret|private)[^/]*$|\.(p12|pfx|jks|keystore|p8|key)$|(^|/)id_(rsa|ecdsa|ed25519)$", re.I)
PEM_PRIVATE = "PRIVATE KEY" + "-----"
local_seeds = {}
secrets_dir = os.path.join("..", "data", "secrets")
if os.path.isdir(secrets_dir):
    for name in os.listdir(secrets_dir):
        if "seed" in name:
            value = read(os.path.join(secrets_dir, name)).strip()
            if len(value) >= 40:
                local_seeds[name] = value
for path in tracked:
    if path in KEY_FIXTURES or not os.path.isfile(path):
        continue
    if KEY_NAME.search(path):
        errors.append(f"SOBRA  {path}: parece un archivo de llave privada")
        continue
    text = read(path)
    if PEM_PRIVATE in text:
        errors.append(f"SOBRA  {path}: contiene una llave privada PEM")
    for name, value in local_seeds.items():
        if value in text:
            errors.append(f"SOBRA  {path}: contiene la semilla privada {name}")

if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} invariante(s) del fork no se cumplen (marca {BRAND}).")
    sys.exit(1)
print(f"OK: el fork conserva todos sus invariantes (marca {BRAND}).")
