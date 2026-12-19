/**
 * Exam Room offline cache storage.
 *
 * Without a passcode, cached reports are plaintext JSON in localStorage (the
 * original behaviour). When the optional passcode lock is enabled, every
 * cached report is encrypted with WebCrypto AES-GCM using a key derived from
 * the passcode with PBKDF2-HMAC-SHA256 (random salt, random 12-byte IV). Only
 * ciphertext, salt and a small key-check block are stored; the passcode is
 * never stored. The derived key lives in memory for this page session only,
 * so a full reload locks the cache and the Exam Room prompts to unlock it.
 *
 * A passcode protects the cached health notes at rest from casual access on
 * the device; an attacker who can run scripts in this origin can also guess
 * offline against the key-check block, so use a non-trivial passcode.
 */
import type { ReportContent } from "@/lib/types";

export interface CachedReport {
  path: string;
  content: ReportContent;
  cachedAt: string; // ISO timestamp of the successful load
  generated: string | null; // report's own generated timestamp, if in meta
  provider: string | null;
  title: string | null;
}

interface CacheLockConfig {
  v: 1;
  alg: "AES-GCM";
  kdf: "PBKDF2-SHA256";
  iterations: number;
  salt: string;
  check: { iv: string; data: string };
}

interface CipherEnvelope {
  v: 1;
  enc: "AES-GCM";
  iv: string;
  data: string;
}

const CACHE_PREFIX = "healthvault-exam-report:";
const LAST_CACHE_KEY = `${CACHE_PREFIX}last`;
const CONFIG_KEY = "healthvault-exam-cache-lock";
const CHECK_PLAINTEXT = "healthvault-exam-cache-check-v1";
const PBKDF2_ITERATIONS = 210_000;
export const MIN_CACHE_PASSCODE_CHARS = 4;

let activeKey: CryptoKey | null = null;

function storageAvailable(): boolean {
  return typeof window !== "undefined" && typeof window.localStorage !== "undefined";
}

function storageKeys(): string[] {
  if (!storageAvailable()) return [];
  try {
    const keys: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i);
      if (key) keys.push(key);
    }
    return keys;
  } catch {
    return [];
  }
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return window.btoa(binary);
}

function base64ToBytes(value: string) {
  const binary = window.atob(value);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export function webCryptoAvailable(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.crypto !== "undefined" &&
    typeof window.crypto.subtle !== "undefined"
  );
}

async function deriveKey(
  passcode: string,
  salt: BufferSource,
  iterations: number,
): Promise<CryptoKey> {
  const subtle = window.crypto.subtle;
  const material = await subtle.importKey(
    "raw",
    new TextEncoder().encode(passcode),
    "PBKDF2",
    false,
    ["deriveKey"],
  );
  return subtle.deriveKey(
    { name: "PBKDF2", salt, iterations, hash: "SHA-256" },
    material,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

async function encryptString(
  key: CryptoKey,
  plaintext: string,
): Promise<{ iv: string; data: string }> {
  const iv = new Uint8Array(12);
  window.crypto.getRandomValues(iv);
  const ciphertext = await window.crypto.subtle.encrypt(
    { name: "AES-GCM", iv },
    key,
    new TextEncoder().encode(plaintext),
  );
  return { iv: bytesToBase64(iv), data: bytesToBase64(new Uint8Array(ciphertext)) };
}

async function decryptString(
  key: CryptoKey,
  ivBase64: string,
  dataBase64: string,
): Promise<string> {
  const iv = base64ToBytes(ivBase64);
  const data = base64ToBytes(dataBase64);
  const plaintext = await window.crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, data);
  return new TextDecoder().decode(plaintext);
}

function metaString(meta: Record<string, unknown>, key: string): string | null {
  const value = meta?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

export function buildCachedEntry(path: string, content: ReportContent): CachedReport {
  return {
    path,
    content,
    cachedAt: new Date().toISOString(),
    generated: metaString(content.meta, "generated"),
    provider: metaString(content.meta, "provider"),
    title: metaString(content.meta, "title"),
  };
}

function parsePlainEntry(raw: string): CachedReport | null {
  try {
    const parsed = JSON.parse(raw) as CachedReport;
    if (
      !parsed ||
      typeof parsed.cachedAt !== "string" ||
      !parsed.content ||
      typeof parsed.content.markdown !== "string"
    ) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function readCacheLockConfig(): CacheLockConfig | null {
  if (!storageAvailable()) return null;
  try {
    const raw = window.localStorage.getItem(CONFIG_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<CacheLockConfig> | null;
    if (
      !parsed ||
      parsed.v !== 1 ||
      typeof parsed.salt !== "string" ||
      !parsed.check ||
      typeof parsed.check.iv !== "string" ||
      typeof parsed.check.data !== "string"
    ) {
      return null;
    }
    const iterations =
      typeof parsed.iterations === "number" && parsed.iterations > 0
        ? Math.floor(parsed.iterations)
        : PBKDF2_ITERATIONS;
    return {
      v: 1,
      alg: "AES-GCM",
      kdf: "PBKDF2-SHA256",
      iterations,
      salt: parsed.salt,
      check: parsed.check,
    };
  } catch {
    return null;
  }
}

export function isCacheLockEnabled(): boolean {
  return readCacheLockConfig() !== null;
}

export function hasUnlockedCacheKey(): boolean {
  return activeKey !== null;
}

export function lockCacheNow(): void {
  activeKey = null;
}

async function encryptEntry(cryptoKey: CryptoKey, entry: CachedReport): Promise<string> {
  const { iv, data } = await encryptString(cryptoKey, JSON.stringify(entry));
  const envelope: CipherEnvelope = { v: 1, enc: "AES-GCM", iv, data };
  return JSON.stringify(envelope);
}

async function decryptEntry(
  cryptoKey: CryptoKey,
  raw: string,
): Promise<CachedReport | null> {
  try {
    const envelope = JSON.parse(raw) as Partial<CipherEnvelope> | null;
    if (
      !envelope ||
      envelope.v !== 1 ||
      envelope.enc !== "AES-GCM" ||
      typeof envelope.iv !== "string" ||
      typeof envelope.data !== "string"
    ) {
      return null;
    }
    const plaintext = await decryptString(cryptoKey, envelope.iv, envelope.data);
    return parsePlainEntry(plaintext);
  } catch {
    return null;
  }
}

/**
 * Enable the optional passcode lock: derive a key, encrypt any existing
 * plaintext cached reports (including the "last report" pointer), store the
 * salt + check block, and keep the key in memory for this session.
 */
export async function setCachePasscode(passcode: string): Promise<void> {
  if (!webCryptoAvailable()) {
    throw new Error("Encrypted cache needs WebCrypto — open the UI over HTTPS or localhost.");
  }
  if (passcode.length < MIN_CACHE_PASSCODE_CHARS) {
    throw new Error(`Use a passcode of at least ${MIN_CACHE_PASSCODE_CHARS} characters.`);
  }
  if (readCacheLockConfig()) {
    throw new Error("A cache passcode is already set.");
  }
  const salt = new Uint8Array(16);
  window.crypto.getRandomValues(salt);
  const iterations = PBKDF2_ITERATIONS;
  const key = await deriveKey(passcode, salt, iterations);
  const check = await encryptString(key, CHECK_PLAINTEXT);

  const pending: { key: string; value: string }[] = [];
  try {
    for (const storageKey of storageKeys()) {
      if (!storageKey.startsWith(CACHE_PREFIX)) continue;
      const raw = window.localStorage.getItem(storageKey);
      if (!raw) continue;
      const parsed = parsePlainEntry(raw);
      if (!parsed) continue;
      pending.push({ key: storageKey, value: await encryptEntry(key, parsed) });
    }
  } catch {
    throw new Error("Could not read the existing cache in this browser.");
  }

  const config: CacheLockConfig = {
    v: 1,
    alg: "AES-GCM",
    kdf: "PBKDF2-SHA256",
    iterations,
    salt: bytesToBase64(salt),
    check,
  };
  try {
    window.localStorage.setItem(CONFIG_KEY, JSON.stringify(config));
    for (const item of pending) {
      window.localStorage.setItem(item.key, item.value);
    }
  } catch {
    throw new Error("Could not store the encrypted cache (browser storage may be full).");
  }
  activeKey = key;
}

/** Validate the passcode and keep the derived key in memory for this session. */
export async function unlockCache(passcode: string): Promise<void> {
  if (!webCryptoAvailable()) {
    throw new Error("Encrypted cache needs WebCrypto — open the UI over HTTPS or localhost.");
  }
  const config = readCacheLockConfig();
  if (!config) throw new Error("No cache passcode is set.");
  if (!passcode) throw new Error("Enter your cache passcode.");
  const key = await deriveKey(passcode, base64ToBytes(config.salt), config.iterations);
  let ok = false;
  try {
    ok = (await decryptString(key, config.check.iv, config.check.data)) === CHECK_PLAINTEXT;
  } catch {
    ok = false;
  }
  if (!ok) throw new Error("Wrong passcode.");
  activeKey = key;
}

/** Disable the lock: decrypt cached reports back to plaintext and drop the config. */
export async function removeCachePasscode(): Promise<number> {
  const config = readCacheLockConfig();
  if (!config) return 0;
  const key = activeKey;
  if (!key) throw new Error("Unlock the cache first to remove the passcode.");
  if (!webCryptoAvailable()) {
    throw new Error("WebCrypto is unavailable in this browser context.");
  }
  const plain: { key: string; value: string }[] = [];
  let reportCount = 0;
  try {
    for (const storageKey of storageKeys()) {
      if (!storageKey.startsWith(CACHE_PREFIX)) continue;
      const raw = window.localStorage.getItem(storageKey);
      if (!raw) continue;
      const entry = await decryptEntry(key, raw);
      if (!entry) continue;
      plain.push({ key: storageKey, value: JSON.stringify(entry) });
      if (storageKey !== LAST_CACHE_KEY) reportCount += 1;
    }
  } catch {
    throw new Error("Could not read the encrypted cache.");
  }
  try {
    for (const item of plain) {
      window.localStorage.setItem(item.key, item.value);
    }
    window.localStorage.removeItem(CONFIG_KEY);
  } catch {
    throw new Error("Could not store the unencrypted cache (browser storage may be full).");
  }
  activeKey = null;
  return reportCount;
}

/**
 * Read the cached report for ``path`` (falling back to the last cached one).
 * ``locked: true`` means the cache is passcode-locked and no key is available
 * in this session — the caller should use the Hub and prompt to unlock.
 */
export async function readCachedReport(
  path: string,
): Promise<{ entry: CachedReport | null; locked: boolean }> {
  if (!storageAvailable()) return { entry: null, locked: false };
  const config = readCacheLockConfig();
  let raw: string | null = null;
  try {
    raw =
      (path ? window.localStorage.getItem(CACHE_PREFIX + path) : null) ??
      window.localStorage.getItem(LAST_CACHE_KEY);
  } catch {
    return { entry: null, locked: false };
  }
  if (config) {
    if (!activeKey) return { entry: null, locked: true };
    if (!raw) return { entry: null, locked: false };
    const entry = await decryptEntry(activeKey, raw);
    return { entry, locked: false };
  }
  return { entry: raw ? parsePlainEntry(raw) : null, locked: false };
}

/**
 * Store a cached report. Plaintext when no passcode lock is enabled; encrypted
 * when enabled and unlocked. When locked, nothing is written (never plaintext).
 */
export async function storeCachedReport(entry: CachedReport): Promise<boolean> {
  if (!storageAvailable()) return false;
  const config = readCacheLockConfig();
  let value: string;
  if (config) {
    if (!activeKey) return false;
    value = await encryptEntry(activeKey, entry);
  } else {
    value = JSON.stringify(entry);
  }
  try {
    window.localStorage.setItem(CACHE_PREFIX + entry.path, value);
    window.localStorage.setItem(LAST_CACHE_KEY, value);
    return true;
  } catch {
    return false;
  }
}

export function countCachedReports(): number {
  return storageKeys().filter(
    (key) => key.startsWith(CACHE_PREFIX) && key !== LAST_CACHE_KEY,
  ).length;
}

/** Remove every cached report and the last-report pointer. Returns report count. */
export function clearCachedReports(): number {
  if (!storageAvailable()) return 0;
  const keys = storageKeys().filter((key) => key.startsWith(CACHE_PREFIX));
  const reports = keys.filter((key) => key !== LAST_CACHE_KEY).length;
  try {
    for (const key of keys) window.localStorage.removeItem(key);
  } catch {
    return 0;
  }
  return reports;
}
