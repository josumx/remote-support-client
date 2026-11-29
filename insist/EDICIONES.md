# Ediciones y perfiles de empresa

El cliente es un solo binario. Lo que cambia entre una edición y otra, o entre una empresa y otra, es un archivo pequeño llamado `custom.txt` que acompaña al ejecutable y que **solo es válido si lo firmó el dueño del producto**.

- **Edición**: qué puede hacer el cliente (nombre, si solo recibe conexiones, si se puede instalar, qué ajustes se ocultan).
- **Empresa**: a qué servidor se conecta (servidor de identificadores, relay, API y llave pública del servidor).
- **Perfil**: una edición más una empresa. Es un archivo `.json` legible que, una vez firmado, se convierte en un `custom.txt`.

Un perfil que no nombra ninguna empresa usa el servidor de Insist, que va compilado en el binario. Así es QuickSupport.

## Garantía de seguridad

> El servidor del cliente solo puede cambiarlo un `custom.txt` firmado con la llave de ediciones.

Cómo se cumple:

1. `res/insist-client.json` va compilado dentro del binario y contiene los valores por defecto: el servidor de Insist (`soporte.insist.pro`), su llave y las directivas base.
2. Al arrancar, el cliente aplica primero esos valores y después busca `custom.txt`. Solo lo aplica si la firma Ed25519 corresponde a la llave pública de ediciones compilada en `src/common.rs` (`EDITION_KEY`). La llave de RustDesk ya no se acepta.
3. Sin `custom.txt`, o con uno mal firmado, alterado o ilegible, quedan los valores compilados.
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
- Un perfil o no toca el servidor o fija **las cuatro claves** (`custom-rendezvous-server`, `relay-server`, `api-server`, `key`). Si faltara una, el cliente la tomaría de lo compilado y mezclaría el servidor de la empresa con el de Insist.

Un perfil firmado también puede cambiar las directivas base (por ejemplo, volver a mostrar los ajustes de servidor). Es aceptable porque solo el dueño del producto firma perfiles.

### Límites que conviene conocer

- **Un perfil firmado vale en cualquier equipo.** No está atado a una instalación ni caduca. Quien pueda escribir junto al ejecutable (un administrador en una instalación; el propio usuario en la carpeta donde se extrae la versión portátil) puede sustituir un perfil firmado por otro también firmado, o borrarlo, y entonces el cliente vuelve al servidor de Insist. No puede inventar un servidor nuevo.
- **No hay revocación.** Un perfil firmado sigue siendo válido mientras existan binarios con esta llave de ediciones. Retirarlo exige cambiar la llave y recompilar (ver «Cambiar la llave de ediciones»). Conviene firmar solo perfiles de empresas de confianza.
- **Firmado no es cifrado.** Cualquiera que tenga un `custom.txt` puede leer el servidor y la llave pública que contiene. No lleva secretos.
- **Android e iOS no reciben perfiles.** La aplicación móvil no pasa ningún `custom.txt` al núcleo, así que siempre usa lo compilado.

## QuickSupport

`insist/editions/quicksupport.json` es la edición de asistencia rápida de Insist para Windows: el cliente que se le envía a una persona para atenderla una vez, sin instalar nada.

| Clave | Efecto |
|---|---|
| `app-name: InsistQuickSupport` | Nombre propio y, con él, carpeta de configuración propia, separada de la edición completa |
| `conn-type: incoming` | Solo recibe conexiones; no puede controlar otros equipos |
| `disable-installation: Y` | No se puede instalar; se ejecuta sin dejar nada instalado |
| `disable-ab: Y`, `disable-account: Y` | Sin libreta de direcciones ni inicio de sesión |
| `verification-method: use-temporary-password` | Solo contraseña temporal; no admite contraseña permanente |
| `hide-server-settings`, `hide-network-settings`, `hide-proxy-settings`, `hide-websocket-settings` | Oculta los ajustes de red y servidor |

No fija servidor: usa el de Insist.

CI lo empaqueta al compilar Windows como `InsistQuickSupport-<versión>-<arquitectura>.exe`: los mismos binarios que la edición completa más `quicksupport.custom.txt`. Es un ejecutable autoextraíble que se descomprime en `%LOCALAPPDATA%\insistquicksupport` y arranca desde ahí.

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
- `app-name` es obligatorio: letras, números, guiones y guiones bajos. Decide el nombre visible y la carpeta de configuración. Dos perfiles con el mismo nombre comparten configuración en un mismo equipo.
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

- **Ediciones de Insist** (como QuickSupport): en `insist/editions/`, el `.json` junto a su `.custom.txt`. `check_patches.py` exige que ambos existan, coincidan y tengan firma válida. Tras cambiar el `.json` hay que volver a firmarlo y confirmar los dos archivos.
- **Perfiles de empresas reales**: fuera de este repositorio (por ejemplo en `../data/perfiles/`). El fork es AGPL y su código se ofrece a quien recibe los binarios; los datos de los clientes no deben viajar con él. Si aun así se versiona alguno aquí, se le aplican las mismas comprobaciones.

## A quién se entrega cada archivo

| Archivo | Qué es | Quién lo tiene |
|---|---|---|
| `../data/secrets/edition-signing-seed.b64` | Semilla privada con la que se firman los perfiles | Solo el dueño del producto. Permisos 600, fuera de git, con copia de seguridad fuera de línea. Nunca se entrega ni se sube a CI |
| `EDITION_KEY` en `src/common.rs` | Llave pública de ediciones | Pública; va dentro de cada binario |
| `perfil.json` | Perfil sin firmar | Interno. No es secreto, pero es dato de un cliente |
| `custom.txt` de una empresa | Perfil firmado | El responsable de TI de esa empresa, o va dentro del paquete que se le prepara |
| `InsistQuickSupport-<versión>-<arq>.exe` | QuickSupport de Insist, listo para usar | Las personas a las que Insist da soporte |
| Instalador de la edición completa (`.exe`, `.msi`) | Cliente completo con el servidor de Insist | Técnicos y equipos administrados por Insist |

### Cómo llega un perfil al equipo

El cliente lee `custom.txt`:

- **Windows y Linux**: en la misma carpeta que el ejecutable.
- **macOS**: en `Contents/Resources/` dentro de la aplicación.

Hoy CI solo empaqueta el QuickSupport de Insist. Para una empresa hay dos caminos, ninguno automatizado todavía:

1. **Paquete propio** (recomendado): un autoextraíble como el de QuickSupport, con los mismos binarios y el `custom.txt` de la empresa. El paso «Build Insist QuickSupport executable» de `.github/workflows/flutter-build.yml` es el modelo. El ejecutable resultante es un archivo distinto por empresa; si se firma el código en Windows, hay que firmar cada uno.
2. **Copiar `custom.txt` junto al ejecutable** de una edición completa ya instalada (requiere permisos de administrador). En este caso el perfil debe conservar `"app-name": "InsistSoporte"`: el nombre decide la carpeta de configuración, el servicio y las claves de registro, y cambiarlo sobre una instalación existente la dejaría incoherente. Este camino se deduce del código y **no se ha probado en un equipo real**.

## Actualizaciones

La consulta de versión y la descarga de actualizaciones siguen apuntando a `https://soporte.insist.pro`, también para los clientes de otras empresas. Un perfil no puede cambiarlo. Ver «Limitación: las actualizaciones salen siempre de Insist» en `INSIST.md`.

Si una empresa no debe contactar con el servidor de Insist, su perfil puede desactivar la consulta automática poniendo en `override-settings` `"enable-check-update": "N"` y `"allow-auto-update": "N"`. En ese caso sus clientes no se actualizan solos.

## Cambiar la llave de ediciones

Solo si la semilla se pierde o se filtra. Los binarios ya distribuidos seguirán aceptando los perfiles firmados con la llave anterior y no aceptarán los nuevos.

1. Generar una semilla nueva en otro archivo: `node insist/editions/sign_edition.mjs keygen --seed-file ../data/secrets/edition-signing-seed-nueva.b64`. Imprime la llave pública.
2. Poner esa llave pública en `EDITION_KEY` (`src/common.rs`), en `PUBLIC_KEY` (`insist/editions/sign_edition.mjs`) y en `EDITION_KEY` (`insist/check_patches.py`).
3. Sustituir el archivo de la semilla, volver a firmar todos los perfiles y ejecutar `python3 insist/check_patches.py`.
4. Compilar y redistribuir los binarios junto con los `custom.txt` nuevos.
