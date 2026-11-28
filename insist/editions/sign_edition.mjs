#!/usr/bin/env node
// Firma y verifica ediciones del cliente Insist (custom.txt).
//
// Formato, idéntico al que lee read_signed_custom_client en src/common.rs:
//   custom.txt = base64 estándar con relleno de ( firma Ed25519 de 64 bytes || JSON )
// es decir, un mensaje firmado «crypto_sign» de NaCl, que el cliente abre con
// decode64 + sodiumoxide sign::verify y la llave pública de ediciones.
//
// Uso:
//   node insist/editions/sign_edition.mjs keygen
//   node insist/editions/sign_edition.mjs sign   insist/editions/quicksupport.json
//   node insist/editions/sign_edition.mjs verify insist/editions/quicksupport.custom.txt [--json edición.json]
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
// Lo compilado en res/insist-client.json prevalece siempre; una edición que
// intente fijar el servidor solo crearía confusión, así que no se firma.
const SERVER_KEYS = ['custom-rendezvous-server', 'relay-server', 'api-server', 'key', 'rendezvous-servers'];
const SETTINGS_SECTIONS = ['default-settings', 'override-settings'];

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

// Mismas reglas que apply_custom_client_config: el cliente ignora en silencio
// cualquier valor que no sea cadena, así que aquí se rechaza.
function validateEdition(edition) {
  if (edition === null || typeof edition !== 'object' || Array.isArray(edition)) {
    fail('la edición debe ser un objeto JSON');
  }
  for (const [key, value] of Object.entries(edition)) {
    if (SETTINGS_SECTIONS.includes(key)) {
      if (value === null || typeof value !== 'object' || Array.isArray(value)) fail(`${key} debe ser un objeto`);
      for (const [name, setting] of Object.entries(value)) {
        if (typeof setting !== 'string') fail(`${key}.${name} debe ser una cadena`);
        if (SERVER_KEYS.includes(name.replaceAll('_', '-'))) {
          fail(`${key}.${name}: el servidor va compilado en res/insist-client.json, no en una edición`);
        }
      }
    } else if (typeof value !== 'string') {
      fail(`${key} debe ser una cadena`);
    }
  }
  if (!edition['app-name']) fail('falta app-name');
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
  validateEdition(edition);
  return edition;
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

function sign(positional, options) {
  const source = positional[0];
  if (!source) fail('uso: sign <edición.json> [--out custom.txt]');
  const out = options.out || source.replace(/\.json$/, '') + '.custom.txt';
  const edition = JSON.parse(fs.readFileSync(source, 'utf8'));
  validateEdition(edition);
  const seed = loadSeed(options);
  if (publicKeyOfSeed(seed) !== PUBLIC_KEY) {
    fail('la semilla no corresponde a la llave pública de ediciones compilada en el cliente');
  }
  const payload = Buffer.from(JSON.stringify(edition), 'utf8');
  const signature = crypto.sign(null, payload, privateKeyFromSeed(seed));
  const text = Buffer.concat([signature, payload]).toString('base64');
  openSigned(text, PUBLIC_KEY);
  fs.writeFileSync(out, text + '\n');
  console.log(`Edición «${edition['app-name']}» firmada: ${out}`);
}

function verify(positional, options) {
  const file = positional[0];
  if (!file) fail('uso: verify <custom.txt> [--json edición.json] [--pubkey base64]');
  const edition = openSigned(fs.readFileSync(file, 'utf8'), options.pubkey || PUBLIC_KEY);
  if (options.json) {
    const expected = JSON.parse(fs.readFileSync(options.json, 'utf8'));
    if (JSON.stringify(expected) !== JSON.stringify(edition)) {
      fail(`${file} no corresponde a ${options.json}; vuelve a firmar la edición`);
    }
  }
  console.log(`OK: ${file} es la edición «${edition['app-name']}» con firma válida.`);
}

const [command, ...rest] = process.argv.slice(2);
const { positional, options } = parseArgs(rest);
switch (command) {
  case 'keygen':
    keygen(options);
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
    fail('uso: sign_edition.mjs keygen | sign <edición.json> | verify <custom.txt> | pubkey');
}
