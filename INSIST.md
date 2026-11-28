# Cliente «Insist Soporte» (fork de RustDesk)

Basado en rustdesk/rustdesk **1.5.3** (commit `95cca3f661f635b3cc85c04935fe8d96d8f432ef`) con `libs/hbb_common` integrado (ver `libs/hbb_common/UPSTREAM.txt`).
Licencia AGPL-3.0 (ver `LICENCE`): el código de este fork debe ofrecerse a quienes reciban los binarios.

## Qué cambia respecto a upstream

| Cambio | Archivo |
|---|---|
| Nombre de la app `InsistSoporte`, servidor y llave por defecto | `libs/hbb_common/src/config.rs` |
| Directivas y servidor por defecto compilados en el binario | `res/insist-client.json`, `src/common.rs` |
| `custom.txt` solo se acepta firmado con la llave de ediciones propia (no la de RustDesk); es lo único que puede cambiar el servidor | `src/common.rs`, `insist/editions/sign_edition.mjs` |
| El nombre del ejecutable ya no configura el cliente en Windows | `src/platform/windows.rs` |
| Edición QuickSupport para Windows, empaquetada en CI | `insist/editions/quicksupport.json`, `.github/workflows/flutter-build.yml` |
| Consulta de versión en `https://soporte.insist.pro/api/version/latest` | `libs/hbb_common/src/lib.rs` |
| Actualizaciones solo desde `https://soporte.insist.pro/updates/releases/...` | `src/common.rs`, `src/updater/artifact.rs` |
| Llave Ed25519 propia para firmar metadatos de actualización (`2026-insist-main`) | `src/update_metadata.rs`, `res/update/generate_update_metadata.py` |
| Auto-actualización habilitada también en macOS | `src/updater.rs` |
| Nombres visibles en Windows, Android e iOS | `flutter/windows/runner/Runner.rc`, `AndroidManifest.xml`, `Info.plist` |
| CI: solo ejecución manual y por plataforma | `.github/workflows/insist-build.yml`, `flutter-build.yml` |

Los workflows automáticos de upstream están desactivados en `.github/workflows-upstream/`.

## Ediciones y perfiles de empresa

El mismo binario sirve para varias ediciones y para varias empresas, cada una con su servidor. La diferencia la pone un `custom.txt` firmado por el dueño del producto:

- Sin `custom.txt`, o con uno inválido, el cliente usa lo compilado en `res/insist-client.json`: el servidor de Insist.
- Un `custom.txt` con firma válida de la llave de ediciones puede fijar la edición (por ejemplo QuickSupport) y el servidor, relay, API y llave de otra empresa.
- Ninguna otra vía cambia el servidor: ni el nombre del ejecutable, ni `--config`, ni el portapapeles, ni la interfaz.

La semilla privada vive en `../data/secrets/edition-signing-seed.b64` y nunca se versiona. El formato de un perfil, cómo se firma, a quién se entrega cada archivo y los límites del modelo están en [`insist/EDICIONES.md`](insist/EDICIONES.md).

## Limitación: las actualizaciones salen siempre de Insist

La consulta de versión y la descarga de actualizaciones apuntan a `https://soporte.insist.pro` y van compiladas. Un perfil de empresa cambia el servidor de conexión, pero **no** de dónde se actualiza el cliente: los clientes de todas las empresas preguntan a Insist y descargan de Insist. Mientras tanto, un perfil puede desactivar la consulta automática (`enable-check-update` y `allow-auto-update` en `N`), y entonces esos clientes no se actualizan solos.

Para que cada empresa se actualice desde su propio servidor habría que:

1. Añadir al perfil una clave nueva con el origen de las actualizaciones (por ejemplo `update-server`), con `https://soporte.insist.pro` como valor por defecto en `res/insist-client.json`. Al venir solo de lo compilado o de un `custom.txt` firmado, conserva la misma garantía que el servidor.
2. Sustituir por esa clave los cuatro puntos donde hoy está el host fijo, manteniendo las mismas validaciones (solo `https`, sin puerto, credenciales ni parámetros):
   - `libs/hbb_common/src/lib.rs`, `version_check_request`: la URL `/api/version/latest`.
   - `src/common.rs`, `release_id_from_update_url`: el host admitido en `/updates/releases/tag/<id>`.
   - `src/updater/artifact.rs`, `verified_update_artifact_from_release_page_url` y `get_update_download_file_from_url`: el prefijo y el host de descarga.
   - `flutter/lib/desktop/pages/desktop_home_page.dart` y `flutter/lib/mobile/pages/connection_page.dart`: los enlaces que se muestran al usuario.
3. Decidir quién firma las actualizaciones. Lo prudente es conservar una sola llave de confianza (`2026-insist-main` en `src/update_metadata.rs`): la empresa aloja una copia de los archivos y el cliente sigue aceptando solo lo que firmó Insist. Como los metadatos firmados (`rustdesk-update.json`) incluyen la URL completa de cada instalador y el cliente exige el prefijo exacto, Insist tendría que generar y firmar unos metadatos por cada host con `res/update/generate_update_metadata.py`, o bien cambiar esa comprobación para admitir nombres relativos.
4. Hacer que el servidor de la empresa responda `/api/version/latest` y publique `/updates/releases/...` igual que `soporte.insist.pro`.
5. Adaptar el apartado 3 de `insist/check_patches.py`, que hoy exige el host fijo.
6. Probar que una actualización conserva el `custom.txt` de la empresa. El código heredado de upstream lo copia a un directorio temporal antes de actualizar en Windows, pero no se ha probado con perfiles de este fork.

## Mantenimiento

- `python3 insist/check_patches.py` — verifica los invariantes de seguridad del fork (corre en CI antes de compilar). Con Node.js instalado valida además los perfiles y sus firmas.
- `node insist/editions/sign_edition.mjs` — valida, firma y verifica perfiles (`check`, `sign`, `verify`).
- `insist/sync-upstream.sh <tag>` — trae los cambios de upstream entre la base (`insist/UPSTREAM_BASE`) y un tag nuevo.
- Los releases se publican en `https://soporte.insist.pro/updates/` con `scripts/publish-client-release.sh` del repo `remote-support`. El cliente no contacta GitHub ni rustdesk.com.

## Compilar

GitHub → Actions → «Insist - Compilar cliente» → Run workflow (`targets`: `windows`, `macos`, `android`, `linux`, `ios`).

La compilación de Windows produce el instalador de la edición completa (`rustdesk-<versión>-<arq>.exe` y `.msi`) y `InsistQuickSupport-<versión>-<arq>.exe`.

## Pendiente

- Iconos y logotipos (siguen siendo los de RustDesk).
- Identificadores de paquete (`com.carriez.*`) en iOS y macOS (Android ya usa `pro.insist.soporte`).
- Firma de código: Windows (certificado), macOS/iOS (Apple Developer), Android (keystore propio).
- Publicar los releases firmados en `soporte.insist.pro/updates/`.
- Los tests de upstream con URLs de GitHub no se han adaptado.
- Empaquetado por empresa: CI solo genera el QuickSupport de Insist; el paquete de cada empresa con su `custom.txt` no está automatizado.
- Perfiles en Android e iOS: la aplicación móvil no entrega ningún `custom.txt` al núcleo y usa siempre lo compilado.
- Actualizaciones por empresa (ver la limitación de arriba).
- Probar en un equipo Windows real el QuickSupport y un perfil de empresa: hasta ahora solo se ha revisado el código.
