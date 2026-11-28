#!/usr/bin/env python3
"""Verifica que el fork conserva sus invariantes de seguridad. Sale con 1 si falta alguno.

Se ejecuta en CI antes de compilar y después de cada sincronización con upstream.
"""
import json, os, re, sys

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

if errors:
    print("\n".join(errors))
    print(f"\n{len(errors)} invariante(s) del fork Insist no se cumplen.")
    sys.exit(1)
print("OK: el fork conserva todos los invariantes de Insist.")
