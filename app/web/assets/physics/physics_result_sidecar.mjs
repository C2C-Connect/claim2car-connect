/**
 * physics-result-sidecar-v1
 *
 * Session-scoped store for advisory physics-indicators results.
 * Separate from the original-byte evidence queue (claim2car-evidence).
 * Stores quantized canonical JSON + SHA-256 for replay integrity.
 *
 * Advisory only. Not adjudication. Not original evidence. Not WORM.
 */
import { canonicalPayloadForHash, PHYSICS_INDICATORS_VERSION } from "./indicators.mjs";

export const PHYSICS_SIDECAR_VERSION = "physics-result-sidecar-v1";
export const PHYSICS_SIDECAR_DB = "claim2car-physics-sidecar";
export const PHYSICS_SIDECAR_DB_VERSION = 1;
export const PHYSICS_SIDECAR_STORE = "indicator_results";

function transactionDone(transaction) {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error || new Error("INDEXEDDB_TRANSACTION_ABORTED"));
    transaction.onerror = () => reject(transaction.error || new Error("INDEXEDDB_TRANSACTION_FAILED"));
  });
}

function toHex(buffer) {
  return Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, "0")).join("");
}

async function sha256Hex(text, cryptoProvider = globalThis.crypto) {
  if (!cryptoProvider?.subtle) throw new Error("WEBCRYPTO_UNAVAILABLE");
  const data = new TextEncoder().encode(text);
  return toHex(await cryptoProvider.subtle.digest("SHA-256", data));
}

export function createPhysicsResultStore(indexedDb = globalThis.indexedDB) {
  if (!indexedDb || typeof indexedDb.open !== "function") {
    throw new Error("INDEXEDDB_UNAVAILABLE");
  }
  let databasePromise;

  function database() {
    if (!databasePromise) {
      databasePromise = new Promise((resolve, reject) => {
        const request = indexedDb.open(PHYSICS_SIDECAR_DB, PHYSICS_SIDECAR_DB_VERSION);
        request.onupgradeneeded = () => {
          const db = request.result;
          let store;
          if (!db.objectStoreNames.contains(PHYSICS_SIDECAR_STORE)) {
            store = db.createObjectStore(PHYSICS_SIDECAR_STORE, { keyPath: "recordId" });
          } else {
            store = request.transaction.objectStore(PHYSICS_SIDECAR_STORE);
          }
          if (!store.indexNames.contains("by_scope")) {
            store.createIndex("by_scope", ["tenantId", "actorId", "sessionId"], { unique: false });
          }
          if (!store.indexNames.contains("by_session")) {
            store.createIndex("by_session", ["tenantId", "sessionId"], { unique: false });
          }
        };
        request.onsuccess = () => {
          const db = request.result;
          db.onversionchange = () => db.close();
          resolve(db);
        };
        request.onerror = () => reject(request.error || new Error("INDEXEDDB_OPEN_FAILED"));
        request.onblocked = () => reject(new Error("INDEXEDDB_UPGRADE_BLOCKED"));
      }).catch((error) => {
        databasePromise = null;
        throw error;
      });
    }
    return databasePromise;
  }

  return Object.freeze({
    /**
 * Persist an advisory indicators payload for a capture session.
 * @param {object} args
 * @param {string} args.tenantId
 * @param {string} args.actorId
 * @param {string} args.sessionId
 * @param {object} args.result - output of computeStructuralIndicators
 * @param {string} [args.recordId]
 */
    async attach({ tenantId, actorId, sessionId, result, recordId, cryptoProvider = globalThis.crypto }) {
      if (!tenantId || !actorId || !sessionId) throw new Error("PHYSICS_SIDECAR_SCOPE_REQUIRED");
      if (!result || typeof result !== "object") throw new Error("PHYSICS_SIDECAR_RESULT_REQUIRED");
      if (result.version && result.version !== PHYSICS_INDICATORS_VERSION) {
        // Allow only known indicators module version in v1 sidecar
        throw new Error("PHYSICS_SIDECAR_UNSUPPORTED_RESULT_VERSION");
      }
      const canonical = canonicalPayloadForHash(result);
      const sha256 = await sha256Hex(canonical, cryptoProvider);
      const id = recordId || (cryptoProvider?.randomUUID ? cryptoProvider.randomUUID() : `phys-${Date.now()}`);
      const record = {
        recordId: id,
        sidecarVersion: PHYSICS_SIDECAR_VERSION,
        indicatorsVersion: result.version || PHYSICS_INDICATORS_VERSION,
        tenantId,
        actorId,
        sessionId,
        attachedAt: new Date().toISOString(),
        sha256,
        canonicalJson: canonical,
        result,
        disclaimer:
          "Advisory structural indicators side-car only. Not original evidence bytes. Not adjudication or total-loss determination.",
      };
      const db = await database();
      return new Promise((resolve, reject) => {
        const tx = db.transaction(PHYSICS_SIDECAR_STORE, "readwrite");
        tx.objectStore(PHYSICS_SIDECAR_STORE).put(record);
        transactionDone(tx).then(() => resolve(record), reject);
      });
    },

    async listForSession(sessionId, { tenantId, actorId } = {}) {
      if (!tenantId || !actorId || !sessionId) throw new Error("PHYSICS_SIDECAR_SCOPE_REQUIRED");
      const db = await database();
      const tx = db.transaction(PHYSICS_SIDECAR_STORE, "readonly");
      const done = transactionDone(tx);
      const request = tx.objectStore(PHYSICS_SIDECAR_STORE).index("by_scope").openCursor([tenantId, actorId, sessionId]);
      const rows = [];
      request.onsuccess = () => {
        const cursor = request.result;
        if (!cursor) return;
        rows.push(cursor.value);
        cursor.continue();
      };
      await done;
      return rows.sort((a, b) => String(a.attachedAt).localeCompare(String(b.attachedAt)));
    },

    async verifyRecord(record, cryptoProvider = globalThis.crypto) {
      if (!record?.canonicalJson || !record?.sha256) return { ok: false, error: "MISSING_HASH_FIELDS" };
      const digest = await sha256Hex(record.canonicalJson, cryptoProvider);
      if (digest !== record.sha256) return { ok: false, error: "SIDECAR_HASH_MISMATCH" };
      return { ok: true, error: null };
    },
  });
}
