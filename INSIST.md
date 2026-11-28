# Cliente «Insist Soporte» (fork de RustDesk)

Basado en rustdesk/rustdesk **1.5.3** (commit `95cca3f661f635b3cc85c04935fe8d96d8f432ef`) con `libs/hbb_common` integrado (ver `libs/hbb_common/UPSTREAM.txt`).
Licencia AGPL-3.0 (ver `LICENCE`): el código de este fork debe ofrecerse a quienes reciban los binarios.

## Qué cambia respecto a upstream

| Cambio | Archivo |
|---|---|
| Nombre de la app `InsistSoporte`, servidor y llave por defecto | `libs/hbb_common/src/config.rs` |
| Directivas y servidor fijos compilados en el binario; se ignora `custom.txt` externo | `res/insist-client.json`, `src/common.rs` |
| Consulta de versión en `https://soporte.insist.pro/api/version/latest` | `libs/hbb_common/src/lib.rs` |
| Actualizaciones solo desde `https://soporte.insist.pro/updates/releases/...` | `src/common.rs`, `src/updater/artifact.rs` |
| Llave Ed25519 propia para firmar metadatos de actualización (`2026-insist-main`) | `src/update_metadata.rs`, `res/update/generate_update_metadata.py` |
| Auto-actualización habilitada también en macOS | `src/updater.rs` |
| Nombres visibles en Windows, Android e iOS | `flutter/windows/runner/Runner.rc`, `AndroidManifest.xml`, `Info.plist` |
| CI: solo ejecución manual y por plataforma | `.github/workflows/insist-build.yml`, `flutter-build.yml` |

Los workflows automáticos de upstream están desactivados en `.github/workflows-upstream/`.

## Mantenimiento

- `python3 insist/check_patches.py` — verifica los invariantes de seguridad del fork (corre en CI antes de compilar).
- `insist/sync-upstream.sh <tag>` — trae los cambios de upstream entre la base (`insist/UPSTREAM_BASE`) y un tag nuevo.
- Los releases se publican en `https://soporte.insist.pro/updates/` con `scripts/publish-client-release.sh` del repo `remote-support`. El cliente no contacta GitHub ni rustdesk.com.

## Compilar

GitHub → Actions → «Insist - Compilar cliente» → Run workflow (`targets`: `windows`, `macos`, `android`, `linux`, `ios`).

## Pendiente

- Iconos y logotipos (siguen siendo los de RustDesk).
- Identificadores de paquete (`com.carriez.*`) en iOS y macOS (Android ya usa `pro.insist.soporte`).
- Firma de código: Windows (certificado), macOS/iOS (Apple Developer), Android (keystore propio).
- Publicar los releases firmados en `soporte.insist.pro/updates/`.
- Los tests de upstream con URLs de GitHub no se han adaptado.
