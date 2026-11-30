# Ediciones y perfiles de empresa

Cada marca (una empresa de `hosts.yml`; ver «Marcas» en `INSIST.md`) tiene su propio binario, con su servidor compilado. Dentro de una marca, lo que cambia entre una edición y otra es un archivo pequeño llamado `custom.txt` que acompaña al ejecutable y que **solo es válido si lo firmó el dueño del producto y está hecho para esa marca**.

- **Edición**: qué puede hacer el cliente (nombre, si solo recibe conexiones, si se puede instalar, qué ajustes se ocultan).
- **Empresa**: a qué servidor se conecta (servidor de identificadores, relay, API y llave pública del servidor).
- **Perfil**: una edición más una empresa. Es un archivo `.json` legible que, una vez firmado, se convierte en un `custom.txt`.

Un perfil que no nombra ninguna empresa usa el servidor de la marca compilada, que va dentro del binario. Así es QuickSupport.

Un perfil solo se acepta cuando su `app-name` es el nombre de la edición completa o el del QuickSupport de la marca compilada (para Insist, `InsistSoporte` o `InsistQuickSupport`). Todas las marcas comparten la llave de ediciones, y esta regla es la que impide que el perfil firmado de una marca, copiado junto al ejecutable de otra, se lleve ese cliente a un servidor ajeno.

## Garantía de seguridad

> El servidor del cliente solo puede cambiarlo un `custom.txt` firmado con la llave de ediciones.

Cómo se cumple:

1. `res/insist-client.json` va compilado dentro del binario y contiene los valores por defecto: el servidor de la marca compilada, su llave y las directivas base. Lo escribe `insist/branding/apply.py` a partir de `insist/brands/<id>/brand.json`.
2. Al arrancar, el cliente aplica primero esos valores y después busca `custom.txt`. Solo lo aplica si la firma Ed25519 corresponde a la llave pública de ediciones compilada en `src/common.rs` (`EDITION_KEY`) y si su `app-name` es el de la edición completa o el del QuickSupport de la marca compilada. La llave de RustDesk ya no se acepta.
3. Sin `custom.txt`, o con uno mal firmado, alterado, ilegible o de otra marca, quedan los valores compilados.
4. Ninguna otra vía cambia el servidor:
   - **Nombre del ejecutable** (`host=...,key=...` o una licencia codificada): desactivado en Windows (`INSIST_EXE_NAME_CONFIG` en `src/platform/windows.rs`).
   - **`--config`, la interfaz, importar desde el portapapeles y la consola**: todas guardan con `Config::set_option` o `Config::set_options`, que descartan cualquier clave presente en las directivas forzadas. Lo compilado siempre fuerza las cuatro claves del servidor, y un perfil solo puede sustituir su valor, no quitarlas.

`python3 insist/check_patches.py` comprueba todo lo anterior y se ejecuta en CI antes de compilar.

### Qué gana cuando lo compilado y el perfil fijan la misma clave

| Lo compilado | El perfil | Gana |
|---|---|---|
| `override-settings` | `override-settings` | El perfil (se aplica después) |
| `default-settings` | `default-settings` | El perfil (se aplica después) |
| `default-settings` | `override-settings` | El perfil (lo forzado se consulta antes que lo predeterminado) |
| `override-settings` | `default-settings` | Lo compilado, salvo en las directivas internas (`hide-*` y similares), que comparten un solo mapa. La herramienta rechaza este caso para evitar la ambigüedad |

De aquí salen dos reglas que la herramienta de firma exige:

- El servidor va siempre en `override-settings`.
- Un perfil o no toca el servidor o fija **las cuatro claves** (`custom-rendezvous-server`, `relay-server`, `api-server`, `key`). Si faltara una, el cliente la tomaría de lo compilado y mezclaría el servidor de la empresa con el de la marca compilada.

Un perfil firmado también puede cambiar las directivas base (por ejemplo, volver a mostrar los ajustes de servidor). Es aceptable porque solo el dueño del producto firma perfiles.

### Límites que conviene conocer

- **Un perfil firmado vale en cualquier equipo.** No está atado a una instalación ni caduca. Quien pueda escribir junto al ejecutable (un administrador en una instalación; el propio usuario en la carpeta donde se extrae la versión portátil) puede sustituir un perfil firmado por otro también firmado para la misma marca, o borrarlo, y entonces el cliente vuelve al servidor de la marca compilada. No puede inventar un servidor nuevo ni usar el perfil de otra marca.
- **La atadura a la marca solo existe en los binarios compilados con marcas.** Un cliente anterior acepta cualquier perfil firmado con la llave de ediciones, sea de la marca que sea, hasta que se actualiza.
- **No hay revocación.** Un perfil firmado sigue siendo válido mientras existan binarios con esta llave de ediciones. Retirarlo exige cambiar la llave y recompilar (ver «Cambiar la llave de ediciones»). Conviene firmar solo perfiles de empresas de confianza.
- **Firmado no es cifrado.** Cualquiera que tenga un `custom.txt` puede leer el servidor y la llave pública que contiene. No lleva secretos.
- **Android e iOS no reciben perfiles.** La aplicación móvil no pasa ningún `custom.txt` al núcleo, así que siempre usa lo compilado.

## QuickSupport

QuickSupport es la edición de asistencia rápida para Windows: el cliente que se le envía a una persona para atenderla una vez, sin instalar nada. Cada marca tiene el suyo: un perfil en `insist/editions/` que su `brand.json` nombra en `quicksupport.profile`, con el `app-name` de `quicksupport.app_name`. El de Insist es `insist/editions/quicksupport.json`:

| Clave | Efecto |
|---|---|
| `app-name: InsistQuickSupport` | Nombre propio y, con él, carpeta de configuración propia, separada de la edición completa. Debe ser el nombre de QuickSupport de la marca: con otro, el binario no acepta el perfil |
| `conn-type: incoming` | Solo recibe conexiones; no puede controlar otros equipos |
| `disable-installation: Y` | No se puede instalar; se ejecuta sin dejar nada instalado |
| `disable-ab: Y`, `disable-account: Y` | Sin libreta de direcciones ni inicio de sesión |
| `verification-method: use-temporary-password` | Solo contraseña temporal; no admite contraseña permanente |
| `hide-server-settings`, `hide-network-settings`, `hide-proxy-settings`, `hide-websocket-settings` | Oculta los ajustes de red y servidor |

No fija servidor: usa el de la marca compilada. El QuickSupport de una marca o no fija servidor o fija las cuatro claves con exactamente los valores de su marca; `check_patches.py` rechaza cualquier otra combinación, además de exigir `conn-type: incoming` y `disable-installation: Y`.

CI lo empaqueta al compilar Windows como `<nombre de QuickSupport>-<versión>-<arquitectura>.exe` (para Insist, `InsistQuickSupport-…`): los mismos binarios que la edición completa de esa marca más el `.custom.txt` de su perfil. Es un ejecutable autoextraíble que se descomprime en `%LOCALAPPDATA%\<nombre en minúsculas>` (`…\insistquicksupport`) y arranca desde ahí.

## Host

La edición Host es para equipos desatendidos (servidores, terminales): pide activación a la consola y recibe de ella la clave (ver `docs/ACTIVACION-HOSTS.md` del repo `remote-support`). Es un perfil `insist/editions/<marca>-host.json` con el `app-name` de la edición completa, que CI empaqueta como `<app_name>-Host-<versión>-<arq>.msi` (paso «Insist - MSI de la edición Host»). «Edición Host» significa que el perfil firmado fuerza `host-activation: Y` en `override-settings`.

| Clave | Efecto |
|---|---|
| `host-activation: Y` | Pide activación y aplica la clave de la consola. La ventana principal solo muestra el código, o el ID y el estado una vez aprobado (`flutter/lib/desktop/pages/host_home_page.dart`) |
| `stop-service: N`, `hide-stop-service: Y` | El servicio no se puede detener desde la interfaz y un `stop-service` guardado (por ejemplo de una instalación anterior) no cuenta |
| `verification-method`, `approve-mode` | Solo clave permanente, sin aceptar desde el equipo |

En Windows, además:

- **El MSI Host siempre crea e inicia el servicio** (`preprocess.py --host`), aunque quede una configuración anterior con `stop-service = Y`, y no pone el acceso directo de la bandeja en «Inicio» de todos los usuarios.
- **El servicio no salta de sesión en sesión** en un servidor de terminales: se queda en la sesión donde arrancó mientras exista y no sigue los avisos de sesión de cada usuario (`src/platform/windows.rs`).
- **El perfil sobrevive a las actualizaciones.** El servicio guarda una copia exacta del `custom.txt` válido en `edition.txt`, junto al ejecutable. Si una actualización con el MSI o el exe normales borra `custom.txt`, el cliente lee `edition.txt` con exactamente las mismas comprobaciones (firma de la llave de ediciones y `app-name` de la marca). Solo se lee cuando falta `custom.txt`; un `custom.txt` presente, válido o no, manda. La desinstalación la borra (acción `RemoveEditionCopy` del MSI, que no se ejecuta durante una actualización, y el `rd /s` del desinstalador exe). Para que un equipo deje de ser Host hay que desinstalarlo, no basta con instalar encima la edición completa.

## Formato de un perfil

```json
{
  "app-name": "EjemploSoporte",
  "conn-type": "incoming",
  "disable-installation": "Y",
  "override-settings": {
    "custom-rendezvous-server": "soporte.example.com",
    "relay-server": "soporte.example.com",
    "api-server": "https://soporte.example.com",
    "key": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    "hide-server-settings": "Y"
  },
  "default-settings": {
    "enable-lan-discovery": "N"
  }
}
```

- Todos los valores son cadenas (`"Y"`, `"N"`, texto). El cliente ignora en silencio lo que no sea cadena, así que la herramienta lo rechaza.
- `app-name` es obligatorio: letras, números, guiones y guiones bajos. Decide el nombre visible y la carpeta de configuración. Dos perfiles con el mismo nombre comparten configuración en un mismo equipo. Para que un binario lo acepte debe ser el nombre de la edición completa o el del QuickSupport de su marca; el `EjemploSoporte` de la plantilla hay que sustituirlo por uno de los dos.
- Claves de primer nivel distintas de `app-name`, `default-settings` y `override-settings` son ajustes fijos de la edición (`conn-type`, `disable-installation`, `disable-ab`, `disable-account`…).
- `override-settings` fuerza un valor; el usuario no puede cambiarlo. `default-settings` solo da el valor inicial.
- Servidor de la empresa, siempre las cuatro claves y siempre en `override-settings`:
  - `custom-rendezvous-server` y `relay-server`: `host` u `host:puerto`, sin `https://`.
  - `api-server`: `https://host` (o `http://host:puerto`), sin barra final. Admite una sub-ruta simple (`https://host/soporte`) cuando `/api/` ya lo ocupa otra aplicación del mismo host; el proxy debe reenviar `/soporte/api/` a `/api/` de la consola.
  - `key`: la llave pública del servidor de la empresa (el contenido de su `id_ed25519.pub`, 32 bytes en base64).

`insist/editions/ejemplo-empresa.json` es un ejemplo completo con datos ficticios (`example.com`). Sirve de plantilla y **no se firma**: la herramienta se niega a firmar perfiles que apunten a dominios reservados para ejemplos, y `check_patches.py` falla si aparece un `custom.txt` suyo.

## Firmar un perfil

Hace falta Node.js y la semilla privada de ediciones. No hace falta compilar nada.

```sh
# 1. Validar el perfil (no necesita la semilla)
node insist/editions/sign_edition.mjs check ruta/acme.json

# 2. Firmarlo
node insist/editions/sign_edition.mjs sign ruta/acme.json --out ruta/acme.custom.txt

# 3. Comprobar lo firmado: dice a qué servidor apunta
node insist/editions/sign_edition.mjs verify ruta/acme.custom.txt --json ruta/acme.json
```

La semilla se busca, por orden, en la variable `INSIST_EDITION_SEED`, en `--seed-file`, en `INSIST_EDITION_SEED_FILE` y en `../data/secrets/edition-signing-seed.b64`. La herramienta nunca la imprime y se niega a firmar si no corresponde a la llave pública compilada en el cliente.

Al destinatario se le entrega el archivo con el nombre exacto `custom.txt`.

### Dónde guardar los perfiles

- **Ediciones de una marca** (como su QuickSupport): en `insist/editions/`, el `.json` junto a su `.custom.txt`. `check_patches.py` exige que ambos existan, coincidan y tengan firma válida, y falla cuando el `app-name` de un perfil que no es un ejemplo no es el de ninguna marca de `insist/brands`, porque ningún binario lo aceptaría (solo avisa con el perfil de una marca cuya carpeta todavía no está versionada, la lista `PENDING_BRAND_PROFILES`). Dos marcas no pueden compartir el perfil de QuickSupport: lleva un solo `app-name`. Tras cambiar el `.json` hay que volver a firmarlo y confirmar los dos archivos.
- **Perfiles de empresas reales**: fuera de este repositorio (por ejemplo en `../data/perfiles/`). El fork es AGPL y su código se ofrece a quien recibe los binarios; los datos de los clientes no deben viajar con él. Si aun así se versiona alguno aquí, se le aplican las mismas comprobaciones.

## A quién se entrega cada archivo

| Archivo | Qué es | Quién lo tiene |
|---|---|---|
| `../data/secrets/edition-signing-seed.b64` | Semilla privada con la que se firman los perfiles | Solo el dueño del producto. Permisos 600, fuera de git, con copia de seguridad fuera de línea. Nunca se entrega ni se sube a CI |
| `EDITION_KEY` en `src/common.rs` | Llave pública de ediciones | Pública; va dentro de cada binario |
| `perfil.json` | Perfil sin firmar | Interno. No es secreto, pero es dato de un cliente |
| `custom.txt` de una empresa | Perfil firmado | El responsable de TI de esa empresa, o va dentro del paquete que se le prepara |
| `<nombre de QuickSupport>-<versión>-<arq>.exe` | QuickSupport de una marca, listo para usar | Las personas a las que esa empresa da soporte |
| Instalador de la edición completa (`<app_name>-<versión>-<arq>.exe`, `.msi`) | Cliente completo con el servidor de la marca | Técnicos y equipos administrados por esa empresa |

### Cómo llega un perfil al equipo

El cliente lee `custom.txt`:

- **Windows y Linux**: en la misma carpeta que el ejecutable.
- **macOS**: en `Contents/Resources/` dentro de la aplicación.

Una empresa con servidor propio es una marca: tiene su binario, su instalador y su QuickSupport, y no necesita ningún perfil para llegar a su servidor (ver «Marcas» en `INSIST.md`). CI empaqueta el QuickSupport de la marca que se compila. Para cualquier otro perfil de esa marca hay dos caminos, ninguno automatizado todavía:

1. **Paquete propio** (recomendado): un autoextraíble como el de QuickSupport, con los mismos binarios y el `custom.txt` del perfil. El paso «Build QuickSupport executable» de `.github/workflows/flutter-build.yml` es el modelo. El ejecutable resultante es un archivo distinto por perfil; si se firma el código en Windows, hay que firmar cada uno.
2. **Copiar `custom.txt` junto al ejecutable** de una edición completa ya instalada (requiere permisos de administrador). En este caso el perfil debe llevar el `app-name` de la edición completa de la marca (para Insist, `"app-name": "InsistSoporte"`): el nombre decide la carpeta de configuración, el servicio y las claves de registro, y cambiarlo sobre una instalación existente la dejaría incoherente. Este camino se deduce del código y **no se ha probado en un equipo real**.

## Actualizaciones

Cada marca se actualiza desde su propio host: la consulta de versión va a la API de la marca compilada y la descarga a su host de actualizaciones, con su propio `package_id`. Todo ello va compilado y un perfil no puede cambiarlo, tampoco uno que fije otro servidor. Ver «Marcas → Actualizaciones por marca» en `INSIST.md`.

Si los clientes de un perfil no deben consultar actualizaciones, el perfil puede desactivar la consulta automática poniendo en `override-settings` `"enable-check-update": "N"` y `"allow-auto-update": "N"`. En ese caso esos clientes no se actualizan solos.

## Cambiar la llave de ediciones

Solo si la semilla se pierde o se filtra. La llave de ediciones es una sola para todas las marcas, así que el cambio obliga a volver a firmar los perfiles de todas y a recompilar todas. Los binarios ya distribuidos seguirán aceptando los perfiles firmados con la llave anterior y no aceptarán los nuevos.

1. Generar una semilla nueva en otro archivo: `node insist/editions/sign_edition.mjs keygen --seed-file ../data/secrets/edition-signing-seed-nueva.b64`. Imprime la llave pública.
2. Poner esa llave pública en `EDITION_KEY` (`src/common.rs`), en `PUBLIC_KEY` (`insist/editions/sign_edition.mjs`) y en `EDITION_KEY` (`insist/check_patches.py`).
3. Sustituir el archivo de la semilla, volver a firmar todos los perfiles y ejecutar `python3 insist/check_patches.py`.
4. Compilar y redistribuir los binarios junto con los `custom.txt` nuevos.
