#!/usr/bin/env node
// Firma y verifica perfiles del cliente Insist (custom.txt): una edición (qué puede
// hacer el cliente) y, opcionalmente, una empresa (a qué servidor se conecta).
// Ver insist/EDICIONES.md.
//
// Formato, idéntico al que lee read_signed_custom_client en src/common.rs:
//   custom.txt = base64 estándar con relleno de ( firma Ed25519 de 64 bytes || JSON )
// es decir, un mensaje firmado «crypto_sign» de NaCl, que el cliente abre con
// decode64 + sodiumoxide sign::verify y la llave pública de ediciones.
//
// Uso:
//   node insist/editions/sign_edition.mjs keygen
//   node insist/editions/sign_edition.mjs check  perfil.json
//   node insist/editions/sign_edition.mjs sign   perfil.json [--out custom.txt]
//   node insist/editions/sign_edition.mjs verify custom.txt [--json perfil.json]
//   node insist/editions/sign_edition.mjs pubkey
//
// La semilla privada (32 bytes en base64) se toma, por orden, de la variable
// INSIST_EDITION_SEED, de --seed-file, de INSIST_EDITION_SEED_FILE o de
// ../data/secrets/edition-signing-seed.b64. Nunca se imprime.

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Debe coincidir con EDITION_KEY en src/common.rs (lo comprueba insist/check_patches.py).
const PUBLIC_KEY = '0yHSGoBvCUXqCQputqLWeKIIVwzMXVkfswJYTiO0YVQ=';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const DEFAULT_SEED_FILE = path.resolve(REPO, '..', 'data', 'secrets', 'edition-signing-seed.b64');
const PKCS8_PREFIX = Buffer.from('302e020100300506032b657004220420', 'hex');
const SPKI_PREFIX = Buffer.from('302a300506032b6570032100', 'hex');
const SIGNATURE_LENGTH = 64;
// res/insist-client.json va compilado en el cliente y es el valor por defecto. El
// cliente lo aplica primero y el custom.txt firmado después, así que un perfil
// firmado es lo único que puede cambiar el servidor. Un perfil o no toca el
// servidor (usa el de Insist) o fija las cuatro claves de su empresa: si faltara
// alguna, el cliente la tomaría de lo compilado y mezclaría dos servidores.
const BUILTIN_CONFIG_FILE = path.resolve(REPO, 'res', 'insist-client.json');
const SERVER_KEYS = ['custom-rendezvous-server', 'relay-server', 'api-server', 'key'];
// El cliente solo la consulta cuando no hay custom-rendezvous-server; aquí siempre lo hay.
const UNUSED_SERVER_KEYS = ['rendezvous-servers'];
const SETTINGS_SECTIONS = ['default-settings', 'override-settings'];
// Mismas reglas que validate_install_app_name en src/platform/mod.rs.
const APP_NAME = /^[A-Za-z0-9_][A-Za-z0-9_-]*$/;
const HOST = /^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?)(:\d{1,5})?$/;
// Dominios reservados para documentación (RFC 2606): solo sirven de ejemplo.
const EXAMPLE_DOMAIN = /(^|\.)(example\.(com|net|org)|example)$/i;

function fail(message) {
  console.error(`ERROR: ${message}`);
  process.exit(1);
}

function parseArgs(argv) {
  const positional = [];
  const options = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith('--')) {
      const value = argv[i + 1];
      if (value === undefined) fail(`falta el valor de ${argv[i]}`);
      options[argv[i].slice(2)] = value;
      i++;
    } else {
      positional.push(argv[i]);
    }
  }
  return { positional, options };
}

function decodeStrictBase64(text, what) {
  const data = Buffer.from(text, 'base64');
  if (data.toString('base64') !== text) fail(`${what} no es base64 estándar con relleno`);
  return data;
}

function seedFilePath(options) {
  return options['seed-file'] || process.env.INSIST_EDITION_SEED_FILE || DEFAULT_SEED_FILE;
}

function loadSeed(options) {
  let encoded = process.env.INSIST_EDITION_SEED;
  if (!encoded) {
    const file = seedFilePath(options);
    if (!fs.existsSync(file)) fail(`no hay semilla: define INSIST_EDITION_SEED o crea ${file} con «keygen»`);
    encoded = fs.readFileSync(file, 'utf8');
  }
  const seed = decodeStrictBase64(encoded.trim(), 'la semilla');
  if (seed.length !== 32) fail('la semilla debe tener 32 bytes');
  return seed;
}

function privateKeyFromSeed(seed) {
  return crypto.createPrivateKey({ key: Buffer.concat([PKCS8_PREFIX, seed]), format: 'der', type: 'pkcs8' });
}

function publicKeyOfSeed(seed) {
  const der = crypto.createPublicKey(privateKeyFromSeed(seed)).export({ format: 'der', type: 'spki' });
  return der.subarray(der.length - 32).toString('base64');
}

function publicKeyObject(encoded) {
  const raw = decodeStrictBase64(encoded, 'la llave pública');
  if (raw.length !== 32) fail('la llave pública debe tener 32 bytes');
  return crypto.createPublicKey({ key: Buffer.concat([SPKI_PREFIX, raw]), format: 'der', type: 'spki' });
}

function builtinOverrides() {
  const builtin = JSON.parse(fs.readFileSync(BUILTIN_CONFIG_FILE, 'utf8'));
  return Object.keys(builtin['override-settings'] || {});
}

function hostName(server) {
  return server.replace(/:\d+$/, '').replace(/^\[|\]$/g, '');
}

function validateServer(server) {
  for (const name of ['custom-rendezvous-server', 'relay-server']) {
    if (!HOST.test(server[name])) fail(`override-settings.${name} debe ser «host» u «host:puerto», sin esquema ni ruta`);
  }
  let api;
  try {
    api = new URL(server['api-server']);
  } catch {
    fail('override-settings.api-server debe ser una URL (https://host)');
  }
  if (!['https:', 'http:'].includes(api.protocol)) fail('override-settings.api-server debe empezar por https:// (o http://)');
  // El cliente arma las URLs como «<api-server>/api/...», así que admite una sub-ruta
  // (p. ej. https://host/soporte cuando /api/ ya lo usa otra aplicación del mismo host).
  const apiPath = api.pathname === '/' ? '' : api.pathname;
  if (api.username || api.password || api.search || api.hash || server['api-server'].endsWith('/')
      || !/^(\/[A-Za-z0-9_-]+)*$/.test(apiPath)
      || server['api-server'] !== `${api.protocol}//${api.host}${apiPath}`) {
    fail('override-settings.api-server debe ser esquema, host, puerto y, si acaso, una sub-ruta simple (letras, números, - y _), sin barra final, consulta ni credenciales');
  }
  const key = decodeStrictBase64(server.key, 'override-settings.key');
  if (key.length !== 32) fail('override-settings.key debe ser la llave pública del servidor (32 bytes en base64)');
}

// Mismas reglas que apply_custom_client_config: el cliente ignora en silencio
// cualquier valor que no sea cadena, así que aquí se rechaza. Devuelve el servidor
// que fija el perfil, o null si usa el compilado.
function validateEdition(edition) {
  if (edition === null || typeof edition !== 'object' || Array.isArray(edition)) {
    fail('el perfil debe ser un objeto JSON');
  }
  for (const [key, value] of Object.entries(edition)) {
    if (SETTINGS_SECTIONS.includes(key)) {
      if (value === null || typeof value !== 'object' || Array.isArray(value)) fail(`${key} debe ser un objeto`);
      for (const [name, setting] of Object.entries(value)) {
        if (typeof setting !== 'string') fail(`${key}.${name} debe ser una cadena`);
        const canonical = name.replaceAll('_', '-');
        if (UNUSED_SERVER_KEYS.includes(canonical)) fail(`${key}.${name}: el cliente no la usa; el servidor se fija con ${SERVER_KEYS.join(', ')}`);
        if (SERVER_KEYS.includes(canonical) && name !== canonical) fail(`${key}.${name}: escríbela con guiones (${canonical})`);
      }
    } else if (typeof value !== 'string') {
      fail(`${key} debe ser una cadena`);
    } else if (SERVER_KEYS.includes(key.replaceAll('_', '-')) || UNUSED_SERVER_KEYS.includes(key.replaceAll('_', '-'))) {
      fail(`${key}: el servidor va dentro de override-settings`);
    }
  }
  if (typeof edition['app-name'] !== 'string' || !APP_NAME.test(edition['app-name'])) {
    fail('app-name es obligatorio: letras, números, guiones y guiones bajos, sin empezar por guion');
  }
  // El cliente consulta primero las directivas forzadas (override-settings), así que
  // un default-settings del perfil no sustituye lo que lo compilado fuerza.
  const forced = builtinOverrides();
  for (const name of Object.keys(edition['default-settings'] || {})) {
    if (forced.includes(name.replaceAll('_', '-'))) {
      fail(`default-settings.${name}: lo compilado fija esta clave en override-settings; para cambiarla ponla ahí también`);
    }
  }
  const overrides = edition['override-settings'] || {};
  const present = SERVER_KEYS.filter((name) => name in overrides);
  if (present.length === 0) return null;
  const missing = SERVER_KEYS.filter((name) => !overrides[name]);
  if (missing.length) {
    fail(`un perfil que cambia de servidor debe fijar las cuatro claves en override-settings; falta: ${missing.join(', ')}`);
  }
  const server = Object.fromEntries(SERVER_KEYS.map((name) => [name, overrides[name]]));
  validateServer(server);
  return server;
}

function isExample(server) {
  return [hostName(server['custom-rendezvous-server']), hostName(server['relay-server']), new URL(server['api-server']).hostname]
    .some((host) => EXAMPLE_DOMAIN.test(host));
}

function describe(edition, server) {
  const target = server
    ? `servidor ${server['custom-rendezvous-server']} (relay ${server['relay-server']}, API ${server['api-server']})`
    : 'servidor por defecto de Insist (compilado)';
  return `perfil «${edition['app-name']}», ${target}`;
}

function openSigned(text, publicKey) {
  const signed = decodeStrictBase64(text.trim(), 'el custom.txt');
  if (signed.length <= SIGNATURE_LENGTH) fail('el custom.txt es demasiado corto');
  const signature = signed.subarray(0, SIGNATURE_LENGTH);
  const payload = signed.subarray(SIGNATURE_LENGTH);
  if (!crypto.verify(null, payload, publicKeyObject(publicKey), signature)) {
    fail('la firma no corresponde a la llave pública de ediciones');
  }
  let edition;
  try {
    edition = JSON.parse(payload.toString('utf8'));
  } catch (error) {
    fail(`el contenido firmado no es JSON (${error.message})`);
  }
  return { edition, server: validateEdition(edition) };
}

function keygen(options) {
  const file = seedFilePath(options);
  if (fs.existsSync(file)) {
    fs.chmodSync(file, 0o600);
    console.log(`La semilla ya existe y se reutiliza: ${file}`);
  } else {
    const jwk = crypto.generateKeyPairSync('ed25519').privateKey.export({ format: 'jwk' });
    const seed = Buffer.from(jwk.d, 'base64url');
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    fs.writeFileSync(file, seed.toString('base64') + '\n', { mode: 0o600, flag: 'wx' });
    console.log(`Semilla creada: ${file}`);
  }
  console.log(`Llave pública de ediciones: ${publicKeyOfSeed(loadSeed({ 'seed-file': file }))}`);
}

function check(positional) {
  const source = positional[0];
  if (!source) fail('uso: check <perfil.json>');
  const edition = JSON.parse(fs.readFileSync(source, 'utf8'));
  const server = validateEdition(edition);
  const note = server && isExample(server) ? ' Es un ejemplo (dominio reservado): no se puede firmar.' : '';
  console.log(`OK: ${source} es un ${describe(edition, server)}.${note}`);
}

function sign(positional, options) {
  const source = positional[0];
  if (!source) fail('uso: sign <perfil.json> [--out custom.txt]');
  const out = options.out || source.replace(/\.json$/, '') + '.custom.txt';
  const edition = JSON.parse(fs.readFileSync(source, 'utf8'));
  const server = validateEdition(edition);
  if (server && isExample(server)) {
    fail('el perfil apunta a un dominio reservado para ejemplos; pon el servidor real de la empresa antes de firmar');
  }
  const seed = loadSeed(options);
  if (publicKeyOfSeed(seed) !== PUBLIC_KEY) {
    fail('la semilla no corresponde a la llave pública de ediciones compilada en el cliente');
  }
  const payload = Buffer.from(JSON.stringify(edition), 'utf8');
  const signature = crypto.sign(null, payload, privateKeyFromSeed(seed));
  const text = Buffer.concat([signature, payload]).toString('base64');
  openSigned(text, PUBLIC_KEY);
  fs.writeFileSync(out, text + '\n');
  console.log(`Firmado: ${out} (${describe(edition, server)})`);
}

function verify(positional, options) {
  const file = positional[0];
  if (!file) fail('uso: verify <custom.txt> [--json perfil.json] [--pubkey base64]');
  const { edition, server } = openSigned(fs.readFileSync(file, 'utf8'), options.pubkey || PUBLIC_KEY);
  if (options.json) {
    const expected = JSON.parse(fs.readFileSync(options.json, 'utf8'));
    if (JSON.stringify(expected) !== JSON.stringify(edition)) {
      fail(`${file} no corresponde a ${options.json}; vuelve a firmar el perfil`);
    }
  }
  console.log(`OK: ${file} tiene firma válida: ${describe(edition, server)}.`);
}

const [command, ...rest] = process.argv.slice(2);
const { positional, options } = parseArgs(rest);
switch (command) {
  case 'keygen':
    keygen(options);
    break;
  case 'check':
    check(positional);
    break;
  case 'sign':
    sign(positional, options);
    break;
  case 'verify':
    verify(positional, options);
    break;
  case 'pubkey':
    console.log(publicKeyOfSeed(loadSeed(options)));
    break;
  default:
    fail('uso: sign_edition.mjs keygen | check <perfil.json> | sign <perfil.json> | verify <custom.txt> | pubkey');
}
