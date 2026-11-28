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

SERVER_KEYS = {"custom-rendezvous-server", "relay-server", "api-server", "key", "rendezvous-servers"}
editions = sorted(n for n in os.listdir("insist/editions") if n.endswith(".json"))
if "quicksupport.json" not in editions:
    errors.append("FALTA  insist/editions/quicksupport.json: edición QuickSupport")
for name in editions:
    source = os.path.join("insist/editions", name)
    signed = source[:-len(".json")] + ".custom.txt"
    try:
        edition = json.loads(read(source))
        for section in ("default-settings", "override-settings"):
            for key in edition.get(section, {}):
                if key.replace("_", "-") in SERVER_KEYS:
                    errors.append(f"SOBRA  {source}: {section}.{key} (el servidor va en res/insist-client.json)")
        if not os.path.isfile(signed):
            errors.append(f"FALTA  {signed}: edición firmada")
            continue
        blob = base64.b64decode(read(signed).strip(), validate=True)
        if json.loads(blob[64:].decode("utf-8")) != edition:
            errors.append(f"FALTA  {signed}: no corresponde a {source}; vuelve a firmarla con {SIGNER}")
        elif shutil.which("node"):
            result = subprocess.run(["node", SIGNER, "verify", signed, "--json", source],
                                    capture_output=True, text=True)
            if result.returncode != 0:
                errors.append(f"FALTA  {signed}: firma inválida\n       {result.stderr.strip()}")
        else:
            print(f"AVISO: sin node no se comprueba la firma de {signed}")
    except Exception as error:
        errors.append(f"FALTA  {source}: edición ilegible ({error})")
try:
    quick = json.loads(read("insist/editions/quicksupport.json"))
    for key, value in {"app-name": "InsistQuickSupport", "conn-type": "incoming", "disable-installation": "Y"}.items():
        if quick.get(key) != value:
            errors.append(f"FALTA  insist/editions/quicksupport.json: {key} debe ser {value!r}")
except Exception:
    pass  # ya se informó arriba

CI = ".github/workflows/flutter-build.yml"
require(CI, "cp insist/editions/quicksupport.custom.txt ./rustdesk/custom.txt", "empaquetado de QuickSupport")
require(CI, "test ! -e ./rustdesk/custom.txt", "custom.txt fuera de ./rustdesk antes del MSI")
require(CI, "./SignOutput/InsistQuickSupport-*.exe", "publicación de QuickSupport")

# 7. El nombre del ejecutable no configura el cliente (Windows)
require("src/platform/windows.rs", "const INSIST_EXE_NAME_CONFIG: bool = false;", "configuración por nombre de archivo desactivada")
require("src/platform/windows.rs",
        "pub fn get_license_from_exe_name() -> ResultType<CustomServer> {\n    if !INSIST_EXE_NAME_CONFIG {\n        bail!(",
        "configuración por nombre de archivo desactivada")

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
