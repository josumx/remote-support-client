#!/usr/bin/env python3
"""Verifica que el fork conserva sus invariantes de seguridad. Sale con 1 si falta alguno.

Se ejecuta en CI antes de compilar y después de cada sincronización con upstream.
"""
import base64, json, os, re, shutil, subprocess, sys

HOST = "soporte.insist.pro"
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

# 1. Marca, servidor y llave del servidor
require("libs/hbb_common/src/config.rs", 'RwLock::new("InsistSoporte".to_owned())', "nombre de la app")
require("libs/hbb_common/src/config.rs", f'RENDEZVOUS_SERVERS: &[&str] = &["{HOST}"]', "servidor por defecto")
require("libs/hbb_common/src/config.rs", 'RS_PUB_KEY: &str = "37K5AQfQ1JA5f6xQ9TsCXgcVCJhskIewBtvLKoe8v5s="', "llave pública del servidor")

require("flutter/android/app/build.gradle", 'applicationId "pro.insist.soporte"', "identificador propio en Android")

# 2. Directivas compiladas en el binario
require("src/common.rs", 'include_str!("../res/insist-client.json")', "directivas integradas")
try:
    cfg = json.loads(read("res/insist-client.json"))
    forced = cfg.get("override-settings", {})
    for key, value in {"custom-rendezvous-server": HOST, "relay-server": HOST,
                       "api-server": f"https://{HOST}", "hide-server-settings": "Y"}.items():
        if forced.get(key) != value:
            errors.append(f"FALTA  res/insist-client.json: override-settings.{key} debe ser {value!r}")
    if not forced.get("key"):
        errors.append("FALTA  res/insist-client.json: override-settings.key")
except Exception as error:
    errors.append(f"FALTA  res/insist-client.json: no es JSON válido ({error})")

# 3. Actualizaciones solo desde nuestro host y con nuestra llave
require("libs/hbb_common/src/lib.rs", f'"https://{HOST}/api/version/latest"', "consulta de versión")
require("src/common.rs", f'url.host_str() != Some("{HOST}")', "host del release")
require("src/common.rs", '["updates", "releases", "tag", release_id]', "ruta del release")
require("src/common.rs", f'"https://{HOST}".to_owned()', "API por defecto")
require("src/updater/artifact.rs", f'"https://{HOST}/updates/releases/download/{{release_id}}/"', "prefijo de descarga")
require("src/updater/artifact.rs", f'url.starts_with("https://{HOST}/")', "host de descarga")
require("src/update_metadata.rs", 'key_id: "2026-insist-main"', "llave de firma propia")
require("src/update_metadata.rs", "236, 28, 77, 199, 178, 235, 157, 88, 236, 160, 237, 230, 99, 94, 56, 53, 188, 214, 234,", "llave de firma propia")
require("res/update/generate_update_metadata.py", 'KEY_ID = "2026-insist-main"', "id de llave del firmador")
forbid("src/update_metadata.rs", "2026-ed25519-main", "llave de firma de upstream")
if read("src/update_metadata.rs").count("TrustedUpdateKey {") != 2:  # definición del struct + una sola llave
    errors.append("SOBRA  src/update_metadata.rs: debe haber exactamente una llave de confianza")
forbid("src/common.rs", "pub fn check_software_update() {\n    if is_custom_client()", "bloqueo de actualización para cliente con marca")

# 4. Nada en ejecución apunta a GitHub ni a la infraestructura de RustDesk
FORBIDDEN = re.compile(
    r'api\.rustdesk\.com|admin\.rustdesk\.com|rs-[a-z]+\.rustdesk\.com|rustdesk\.com/download'
    r'|github\.com/rustdesk/rustdesk/releases|"github\.com"|https://github\.com/"')
for root in ("src", "libs/hbb_common/src", "libs/base/src", "flutter/lib"):
    for folder, _, files in os.walk(root):
        if "/lang" in folder or "/generated" in folder:
            continue
        for name in files:
            if not name.endswith((".rs", ".dart")) or "test" in name:
                continue
            path = os.path.join(folder, name)
            in_tests = False
            for number, line in enumerate(read(path).split("\n"), 1):
                if "#[cfg(test)]" in line or re.match(r"\s*mod tests\b", line):
                    in_tests = True
                if in_tests or line.lstrip().startswith(("//", "*", "/*")):
                    continue
                code = re.sub(r'(?<![:"\'])//.*$', "", line)
                if FORBIDDEN.search(code):
                    errors.append(f"SOBRA  {path}:{number}: host externo en ejecución\n       {code.strip()[:120]}")

# 5. CI: solo ejecución manual
for name in sorted(os.listdir(".github/workflows")):
    text = read(os.path.join(".github/workflows", name))
    block = re.search(r"^on:\n((?:[ \t].*\n|\n)*)", text, re.M)
    triggers = re.findall(r"^  ([a-z_]+):", block.group(1), re.M) if block else ["?"]
    extra = [t for t in triggers if t not in ("workflow_dispatch", "workflow_call")]
    if extra:
        errors.append(f"SOBRA  .github/workflows/{name}: disparadores automáticos {extra}")

# 6. Perfiles firmados (custom.txt): lo compilado es el valor por defecto y solo un
#    custom.txt firmado con la llave de ediciones, aplicado después, puede cambiarlo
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

# Un perfil versionado es su .json más su .custom.txt firmado. Los ejemplos (dominios
# reservados) nunca se firman; QuickSupport es de Insist y usa el servidor compilado.
SERVER_KEYS = ("custom-rendezvous-server", "relay-server", "api-server", "key")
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
for name in ("quicksupport.json", "ejemplo-empresa.json"):
    if name not in profiles:
        errors.append(f"FALTA  {EDITIONS}/{name}")
for name in profiles:
    source = os.path.join(EDITIONS, name)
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
        if name == "quicksupport.json":
            if server:
                errors.append(f"SOBRA  {source}: QuickSupport de Insist usa el servidor compilado, no fija otro")
            for key, value in {"app-name": "InsistQuickSupport", "conn-type": "incoming",
                               "disable-installation": "Y"}.items():
                if profile.get(key) != value:
                    errors.append(f"FALTA  {source}: {key} debe ser {value!r}")
        if name == "ejemplo-empresa.json" and not example:
            errors.append(f"FALTA  {source}: el ejemplo debe fijar un servidor ficticio en example.com")
        if example:
            if os.path.isfile(signed):
                errors.append(f"SOBRA  {signed}: un perfil de ejemplo no se firma")
            continue
        if not os.path.isfile(signed):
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

CI = ".github/workflows/flutter-build.yml"
require(CI, "cp insist/editions/quicksupport.custom.txt ./rustdesk/custom.txt", "empaquetado de QuickSupport")
require(CI, "test ! -e ./rustdesk/custom.txt", "custom.txt fuera de ./rustdesk antes del MSI")
require(CI, "./SignOutput/InsistQuickSupport-*.exe", "publicación de QuickSupport")

# 7. Ninguna otra vía cambia el servidor
# 7a. El nombre del ejecutable no configura el cliente (Windows)
require("src/platform/windows.rs", "const INSIST_EXE_NAME_CONFIG: bool = false;", "configuración por nombre de archivo desactivada")
require("src/platform/windows.rs",
        "pub fn get_license_from_exe_name() -> ResultType<CustomServer> {\n    if !INSIST_EXE_NAME_CONFIG {\n        bail!(",
        "configuración por nombre de archivo desactivada")
# 7b. --config, la interfaz, el portapapeles y la consola guardan con Config::set_option(s),
#     que descarta toda clave presente en las directivas forzadas; lo compilado siempre
#     fuerza las cuatro del servidor (apartado 2) y un perfil solo puede sustituir su valor.
CONFIG = "libs/hbb_common/src/config.rs"
require(CONFIG, "    if overwrite.read().unwrap().contains_key(k)\n", "las directivas forzadas no se pueden guardar encima")
require(CONFIG, "        if !is_option_can_save(&OVERWRITE_SETTINGS, &k, &DEFAULT_SETTINGS, &v) {", "set_option respeta las directivas forzadas")
require(CONFIG, "        v.retain(|k, v| is_option_can_save(&OVERWRITE_SETTINGS, k, &DEFAULT_SETTINGS, v));", "set_options respeta las directivas forzadas")
require(CONFIG, "        get_or(\n            &OVERWRITE_SETTINGS,\n            &CONFIG2.read().unwrap().options,", "las directivas forzadas se leen antes que lo guardado")
# 7c. Solo el lector de custom.txt escribe las directivas forzadas, y nada fija un servidor por fuera de ellas
writers = {"OVERWRITE_SETTINGS": {"src/common.rs": 1}, "EXE_RENDEZVOUS_SERVER": {"src/platform/windows.rs": 1},
           "PROD_RENDEZVOUS_SERVER": {}}
for root in ("src", "libs/base/src"):
    for folder, _, files in os.walk(root):
        for name in files:
            if not name.endswith(".rs"):
                continue
            path = os.path.join(folder, name)
            text = re.sub(r"\s+", "", read(path))
            for static, allowed in writers.items():
                count = text.count(f"{static}.write()")
                if count != allowed.get(path, 0):
                    errors.append(f"SOBRA  {path}: escribe {static} {count} vez/veces; se esperaban {allowed.get(path, 0)}")

# 8. Ninguna llave privada versionada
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
    print(f"\n{len(errors)} invariante(s) del fork Insist no se cumplen.")
    sys.exit(1)
print("OK: el fork conserva todos los invariantes de Insist.")
