# Cliente «Insist Soporte» (fork de RustDesk)

Basado en rustdesk/rustdesk **1.5.5** (commit `c8fcee54fa301850cbe22190e0c2dc38ba4f67bf`) con `libs/hbb_common` integrado (ver `libs/hbb_common/UPSTREAM.txt`).
Licencia AGPL-3.0 (ver `LICENCE`): el código de este fork debe ofrecerse a quienes reciban los binarios.

## Qué cambia respecto a upstream

| Cambio | Archivo |
|---|---|
| Marca compilada: nombre de la app, servidor, llave, API y origen de las actualizaciones salen de `insist/brands/<id>/brand.json` (ver «Marcas») | `insist/branding/apply.py`, `libs/hbb_common/src/brand.rs`, `flutter/lib/brand.dart` |
| Nombre de la app, servidor y llave por defecto leídos de la marca | `libs/hbb_common/src/config.rs` |
| Directivas y servidor por defecto compilados en el binario | `res/insist-client.json`, `src/common.rs` |
| `custom.txt` solo se acepta firmado con la llave de ediciones propia (no la de RustDesk) y solo si es de la marca compilada; es lo único que puede cambiar el servidor | `src/common.rs`, `insist/editions/sign_edition.mjs` |
| El nombre del ejecutable ya no configura el cliente en Windows | `src/platform/windows.rs` |
| Edición QuickSupport de cada marca para Windows, empaquetada en CI | `insist/editions/*.json`, `.github/workflows/flutter-build.yml` |
| Consulta de versión en `<API de la marca>/api/version/latest` | `libs/hbb_common/src/lib.rs` |
| Actualizaciones solo desde `https://<host de actualizaciones de la marca>/updates/releases/...` y solo con el `package_id` de la marca | `src/common.rs`, `src/updater/artifact.rs`, `src/update_metadata.rs` |
| Llave Ed25519 propia para firmar metadatos de actualización (`2026-insist-main`) | `src/update_metadata.rs`, `res/update/generate_update_metadata.py` |
| Auto-actualización habilitada también en macOS | `src/updater.rs` |
| Nombres visibles en Windows, Android e iOS, escritos por `apply.py` | `flutter/windows/runner/Runner.rc`, `AndroidManifest.xml`, `Info.plist` |
| Enlaces de la interfaz (inicio, privacidad, sitio web, notas de versión) al sitio de la marca | `flutter/lib/desktop/pages/*.dart`, `flutter/lib/mobile/pages/*.dart` |
| Activación de hosts (`host-activation = Y`): el servicio pide activación firmada a `<API>/api/host-activation`, muestra el código y aplica la clave que entrega la consola (`docs/ACTIVACION-HOSTS.md` del repo `remote-support`); `--host-activation` imprime estado y código. Edición Host en Windows: servicio fijo en su sesión, perfil conservado en `edition.txt` entre actualizaciones, MSI que siempre crea el servicio (ver «Host» en `insist/EDICIONES.md`) | `src/host_activation.rs`, `src/rendezvous_mediator.rs`, `src/core_main.rs`, `src/common.rs`, `src/platform/windows.rs`, `libs/hbb_common/src/config.rs`, `flutter/lib/desktop/pages/host_home_page.dart`, `res/msi` |
| En Windows, con el servicio instalado y activo, la ventana no arranca un servidor propio si no encuentra al del servicio: espera y reintenta. Antes registraba otra llave para el mismo ID y el equipo rechazaba la clave | `src/server.rs` |
| El ID automático se calcula con la MAC y el nombre de la app: un RustDesk normal en el mismo equipo ya no obtiene el mismo ID. Solo afecta a equipos sin ID guardado; los instalados conservan el suyo | `libs/hbb_common/src/config.rs` |
| En Windows, al arrancar, el servicio desinstala un RustDesk normal solo si está registrado en nuestro servidor (instalación vieja de soporte que se peleaba el ID). Un RustDesk configurado con otro servidor no se toca | `src/platform/windows.rs` |
| CI: solo ejecución manual, por marca y por plataforma | `.github/workflows/insist-build.yml`, `flutter-build.yml` |

Los workflows automáticos de upstream están desactivados en `.github/workflows-upstream/`.

## Ediciones y perfiles de empresa

El binario de una marca sirve para varias ediciones. La diferencia la pone un `custom.txt` firmado por el dueño del producto:

- Sin `custom.txt`, o con uno inválido, el cliente usa lo compilado en `res/insist-client.json`: el servidor de la marca compilada.
- Un `custom.txt` con firma válida de la llave de ediciones puede fijar la edición (por ejemplo QuickSupport) y el servidor, relay, API y llave.
- Un perfil firmado solo se acepta si su `app-name` es el nombre de la edición completa o el del QuickSupport de la marca compilada. El perfil de una marca no sirve junto al ejecutable de otra, aunque todas comparten la llave de ediciones.
- Ninguna otra vía cambia el servidor: ni el nombre del ejecutable, ni `--config`, ni el portapapeles, ni la interfaz.

La semilla privada vive en `../data/secrets/edition-signing-seed.b64` y nunca se versiona. El formato de un perfil, cómo se firma, a quién se entrega cada archivo y los límites del modelo están en [`insist/EDICIONES.md`](insist/EDICIONES.md).

## Marcas

Una marca es una empresa de `hosts.yml` (repo `remote-support`) con cliente propio: su nombre, su servidor, su host de actualizaciones y sus iconos van compilados en el binario. Cada compilación es de una sola marca. El árbol versionado tiene siempre aplicada la marca `insist`.

### Cómo se define

- La fuente es `hosts.yml`. `scripts/hosts export-brand <id>` (repo `remote-support`) escribe `insist/brands/<id>/brand.json` y copia los cinco vectores maestros a `insist/brands/<id>/masters/`. `brand.json` no se edita a mano.
- `python3 insist/branding/build_icons.py --brand <id>` dibuja los iconos en `insist/brands/<id>/icons/`. Solo se ejecuta en el Mac de desarrollo; CI copia esos archivos tal cual. Junto a los iconos deja `_source.sha256`, la huella de los maestros y de los colores con que se dibujaron; `check_patches.py` la recalcula y rechaza un juego que ya no corresponda.
- `brand.json` fija: identificador, empresa, nombre de la app (`app_name`), nombre visible, descripción, servidor, relay, llave y API, base de actualizaciones y `package_id`, sitio web, identificador de Android, empresa y carpeta de preparación en Windows, nombre y perfil del QuickSupport, colores de los iconos y la lista `provisional`.
- Los nombres de app (edición completa y QuickSupport), la llave del servidor, el host de actualizaciones, el `package_id`, el identificador de Android y la carpeta de preparación son únicos entre marcas.
- Insist conserva dos valores heredados para que los clientes ya instalados sigan actualizándose: `package_id` `rustdesk` y carpeta de preparación `RustDesk`.

### Cómo se aplica

```sh
python3 insist/branding/apply.py <id>           # escribe la marca en el árbol
python3 insist/branding/apply.py <id> --check   # no escribe; lista lo que difiere
python3 insist/branding/apply.py <id> --show    # tabla con los valores resueltos y la huella
python3 insist/branding/apply.py --current      # marca aplicada ahora
python3 insist/branding/apply.py --list         # marcas disponibles
```

`apply.py` es el único que escribe estos archivos:

- Generados completos: `libs/hbb_common/src/brand.rs`, `flutter/lib/brand.dart`, `res/insist-client.json`.
- Modificados en su sitio, por anclas: `flutter/windows/runner/Runner.rc`, `libs/portable/Cargo.toml`, `flutter/android/app/build.gradle`, `flutter/android/app/src/main/AndroidManifest.xml`, `flutter/android/app/src/main/res/values/strings.xml`, `MainService.kt` y `BootReceiver.kt` (en `flutter/android/app/src/main/kotlin/com/carriez/flutter_hbb/`), `flutter/ios/Runner/Info.plist` y los dos iconos incrustados de `src/ui.rs`.
- Copiados: los 54 iconos de `insist/brands/<id>/icons/` (Windows, aplicación, Android, macOS e iOS) y, si la marca los tiene, `flutter/assets/logo_light.png` y `logo_dark.png`.

El código escrito a mano no lleva ningún nombre ni host de marca: lee `hbb_common::brand::*` en Rust y `kBrand*` en Dart. `check_patches.py` rechaza un literal de marca fuera de los archivos generados.

Antes de confirmar cambios hay que dejar el árbol en `insist`: `python3 insist/branding/apply.py insist` y `git status` sin diferencias en los archivos anteriores.

### Cómo se compila

GitHub → Actions → «Insist - Compilar cliente» → Run workflow:

| Campo | Uso |
|---|---|
| `brand` | Identificador de la marca (`insist`, `dtc`…) |
| `targets` | Plataformas separadas por coma. Las marcas distintas de `insist` solo se compilan para `windows` y `android` |
| `upload-tag` | Tag del release. Vacío usa `<marca>-dev`; si se indica debe empezar por `<marca>-` |
| `allow-provisional` | Permite compilar una marca con valores provisionales. Sus instaladores no se pueden publicar |
| `solo-pruebas` | Compila y ejecuta las pruebas de Rust, sin empaquetar ni publicar |

El trabajo de verificación comprueba el árbol versionado, aplica la marca pedida, vuelve a comprobar los invariantes con `check_patches.py --brand <marca>` y confirma que volver a `insist` deja el árbol intacto. Después, cada trabajo de compilación aplica la marca justo tras descargar el código.

La compilación de Windows produce, con el `app_name` de la marca:

- `<app_name>-<versión>-<arq>.exe` y `.msi`: edición completa.
- `<nombre QuickSupport>-<versión>-<arq>.exe`: QuickSupport de la marca.
- `<app_name>-<versión>-<arq>.brand.json`: manifiesto de la compilación (marca, huella de `brand.json`, commit y sha256 de cada instalador). El script de publicación lo exige.

Orden recomendado para estrenar un cambio: `brand=insist` con `solo-pruebas`; después `brand=insist` completo y, en un equipo real, actualizar un cliente ya instalado a esa compilación; solo entonces otra marca.

### Actualizaciones por marca

El binario de una marca solo acepta su propia URL de consulta de versión (`<API>/api/version/latest`), su host de actualizaciones, su prefijo de descarga (`<base>/releases/download/`) y su `package_id`. Unos metadatos firmados para otra marca se rechazan aunque se sirvan desde el host correcto. La llave que firma los metadatos (`2026-insist-main`) es la misma para todas las marcas.

Los releases de cada marca se publican en su propio host con `scripts/publish-client-release.sh <id> <versión>` del repo `remote-support`, que comprueba el manifiesto antes de firmar. Una marca con la base de actualizaciones marcada como provisional no se puede publicar: los instaladores compilados con ese valor lo llevan fijo y, si después cambia, no podrán actualizarse solos.

### Cambiar un valor de una marca: la huella

`insist/check_patches.py` guarda en `BRAND_PINS` el sha256 de cada `brand.json`. Cambiar el servidor, la llave, el host de actualizaciones o cualquier otro valor exige cuatro ediciones deliberadas, que van juntas en el mismo cambio (las dos primeras y la última, en el repo `remote-support`):

1. `hosts.yml` en el repo `remote-support`.
2. `scripts/hosts export-brand <id>`, que reescribe `insist/brands/<id>/brand.json`.
3. La línea de esa marca en `BRAND_PINS`. La huella nueva la imprime `python3 insist/branding/apply.py <id> --show`, y también el propio `check_patches.py` cuando no coincide.
4. El documento de referencia `scripts/tests/golden/brand-<id>.json` y su hash en `GOLDEN_SHA256` (`scripts/tests/test_hosts.py`); sin ellos fallan las pruebas de `scripts/hosts`.

Si lo que cambia son los colores de los iconos (`marca.iconos`) o los vectores maestros, hay que dibujar otra vez el juego: `python3 insist/branding/build_icons.py --brand <id>` y después `--verify`. Mientras `insist/brands/<id>/icons/_source.sha256` no corresponda a los maestros y a los colores, `check_patches.py` falla y no se compila ninguna marca.

Después: `python3 insist/branding/apply.py insist`, `python3 insist/check_patches.py` y, para otra marca, aplicarla, ejecutar `python3 insist/check_patches.py --brand <id>` y volver a `insist`.

Una marca nueva sigue los mismos pasos, más sus maestros e iconos y una línea nueva en `BRAND_PINS`. Su QuickSupport es un perfil firmado en `insist/editions/` cuyo `app-name` es el nombre de QuickSupport de la marca.

### Conflictos al sincronizar con upstream

Si `insist/sync-upstream.sh` deja un conflicto en un archivo de la lista de «Cómo se aplica», no se resuelve a mano: se toma el lado de upstream y se ejecuta `python3 insist/branding/apply.py insist`. Si `apply.py` sale con código 2 por un ancla que ya no aparece el número esperado de veces, upstream movió esa línea: se corrige la regla en `insist/branding/apply.py` (y su prueba en `test_apply.py`), nunca el archivo generado. Mientras tanto no se compila ninguna marca, que es preferible a un cliente con la marca a medias.

### Dos marcas en un mismo equipo Windows

Cada marca tiene su propia carpeta de configuración, servicio, directorio de instalación, claves de registro, regla de cortafuegos, accesos directos, producto MSI, carpeta de extracción del autoextraíble (`%LOCALAPPDATA%\<nombre en minúsculas>`) y carpeta de preparación de actualizaciones, así que pueden convivir instaladas.

Lo que comparten:

- **Modo de privacidad: no está soportado en equipos con dos marcas.** El ayudante `RuntimeBroker_rustdesk.exe` se llama igual en todas y cada servicio, al arrancar, cierra por nombre el de la otra, con lo que se pierde la pantalla de privacidad de una sesión en curso.
- Los controladores (pantalla virtual e impresora), que son uno por equipo.
- Los nombres internos de los binarios (`rustdesk.exe`, `librustdesk.dll`); CI solo renombra el ejecutable alrededor de cada empaquetado.

### Cambios para Insist al adoptar las marcas

- La edición completa se empaqueta como `InsistSoporte.exe` y se extrae en `%LOCALAPPDATA%\insistsoporte` en lugar de `…\rustdesk`. La carpeta anterior queda en cada equipo.
- Los instaladores se llaman `InsistSoporte-<versión>-<arq>.exe` y `.msi` en lugar de `rustdesk-…`. Falta comprobar en un equipo real que un cliente ya instalado se actualiza a un instalador con el nombre nuevo.
- El MSI pasa a ser el producto «InsistSoporte» de «Insist de México». No actualiza en su sitio al MSI anterior (producto «RustDesk»); la actualización automática usa el `.exe`.
- Un perfil firmado cuyo `app-name` no sea `InsistSoporte` ni `InsistQuickSupport` deja de aceptarse: el cliente que lo lleve vuelve al servidor compilado al actualizarse.
- «Declaración de privacidad», «Sitio web» y el enlace de licencia del instalador abren el sitio de la marca en lugar de rustdesk.com.
- Android: esquema de enlaces `insistsoporte` y textos de notificación con «Insist Soporte».

### Lo que la marca todavía no cambia

- **macOS**: el paquete se llama `<app_name>.app` y su identificador es el de Android de la marca (reglas M1 y M2 de `apply.py`), porque el servicio y la actualización trabajan sobre `/Applications/<app_name>.app`. El `.dmg` conserva el nombre `rustdesk-<versión>-<arq>.dmg`.
- **iOS y Linux**: conservan la identidad de upstream (identificador y esquema de URL en iOS, nombres de paquete, `.desktop`, servicio y `/usr/bin/rustdesk` en Linux). Por eso CI solo compila `windows`, `macos` y `android` para las marcas distintas de `insist`. En iOS solo cambia el nombre visible.
- **Nombres de los artefactos** de Android, macOS, Linux y Sciter: siguen siendo `rustdesk-…`.
- **Base de actualizaciones bajo una sub-ruta**: debe ser exactamente `https://<host>/updates`.
- **Ayudante del modo de privacidad, controladores y binarios internos**: mismo nombre en todas las marcas.
- **Instalador**: los enlaces de «Aplicaciones y características» del MSI apuntan a GitHub, y la imagen de arranque del autoextraíble y los mapas de bits de los diálogos del MSI son los de upstream.
- **Propiedades del ejecutable de QuickSupport**: el autoextraíble de QuickSupport se empaqueta con el mismo `libs/portable/Cargo.toml` que la edición completa, así que en sus propiedades de archivo figuran el nombre de producto y el nombre original de esta (`<app_name>` y `<app_name>.exe`), no los de QuickSupport.
- **Enlaces de upstream que quedan**: el de `flutter/lib/common.dart` (oculto por `hide-powered-by-me`), las ayudas de Linux en `desktop_home_page.dart`, los de `libs/hbb_common/src/config.rs` y el de permisos de macOS en `src/lang/en.rs`.
- **Textos traducidos**: el cliente sustituye el nombre de la app, así que dicen `InsistSoporte` o `DTCSoporte`, no el nombre visible. Tampoco cambian el emisor de TOTP ni los títulos de la pizarra.
- **Consola web** y revocación de perfiles firmados.

## Mantenimiento

- `python3 insist/check_patches.py [--brand <id>]` — verifica los invariantes de seguridad del fork para la marca aplicada (por defecto `insist`; corre en CI antes de compilar). Con Node.js instalado valida además los perfiles y sus firmas.
- `python3 insist/branding/apply.py <id>` — aplica una marca al árbol (ver «Marcas»). `python3 -B -m unittest discover -s insist/branding -p 'test_*.py'` ejecuta sus pruebas (`-B` evita dejar un `__pycache__` en el árbol).
- `node insist/editions/sign_edition.mjs` — valida, firma y verifica perfiles (`check`, `sign`, `verify`).
- `insist/sync-upstream.sh <tag>` — trae los cambios de upstream entre la base (`insist/UPSTREAM_BASE`) y un tag nuevo. Un conflicto en un archivo que gestiona `apply.py` se resuelve como indica «Marcas».
- Los releases de cada marca se publican en su host de actualizaciones (`https://<host>/updates/`) con `scripts/publish-client-release.sh <id> <versión>` del repo `remote-support`. El cliente no contacta GitHub ni rustdesk.com.

## Compilar

GitHub → Actions → «Insist - Compilar cliente» → Run workflow (`brand`: la marca; `targets`: `windows`, `macos`, `android`, `linux`, `ios`). Los campos y los archivos que produce están en «Marcas → Cómo se compila».

Para `insist`, la compilación de Windows produce `InsistSoporte-<versión>-<arq>.exe` y `.msi` (edición completa), `InsistQuickSupport-<versión>-<arq>.exe` y el manifiesto `InsistSoporte-<versión>-<arq>.brand.json`.

## Pendiente

- Identificadores de paquete (`com.carriez.*`) en iOS y macOS (Android usa el de cada marca).
- Firma de código: Windows (certificado), macOS/iOS (Apple Developer), Android (keystore propio).
- Publicar los releases firmados en el host de actualizaciones de cada marca.
- Las pruebas de Rust de las URLs de actualización están adaptadas a la marca, pero aún no se han ejecutado: la primera compilación con `solo-pruebas` lo dirá.
- Empaquetado por perfil: CI solo genera el QuickSupport de cada marca; un paquete con otro `custom.txt` no está automatizado.
- Perfiles en Android e iOS: la aplicación móvil no entrega ningún `custom.txt` al núcleo y usa siempre lo compilado.
- Lo que la marca todavía no cambia (ver «Marcas»), en especial la identidad en macOS, iOS y Linux.
- Comprobar en un equipo real que un cliente de Insist ya instalado se actualiza a la primera compilación con marcas.
- Probar en un equipo Windows real el QuickSupport y un perfil de empresa: hasta ahora solo se ha revisado el código.
