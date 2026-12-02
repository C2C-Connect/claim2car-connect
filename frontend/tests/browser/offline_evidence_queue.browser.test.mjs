// Real Chromium/IndexedDB persistence test. Uses synthetic byte fixtures only.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const browser = await chromium.launch({headless:true});
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.goto("http://127.0.0.1:4173/frontend/tests/browser/offline_evidence_queue.html");
  await page.waitForFunction(() => Boolean(window.c2cQueueHarness));
  await page.evaluate(() => window.c2cQueueHarness.reset());

  // Queue while the browser is offline: original bytes must be committed locally first.
  await context.setOffline(true);
  const queueIds = await page.evaluate(() => window.c2cQueueHarness.seed());
  assert.equal(queueIds.length, 2);
  await context.setOffline(false);

  // A page reload must recover the actual IndexedDB records and their order.
  await page.reload();
  await page.waitForFunction(() => Boolean(window.c2cQueueHarness));
  const restored = await page.evaluate(() => window.c2cQueueHarness.status());
  assert.equal(restored.total, 2);
  assert.equal(restored.pending, 2);
  assert.deepEqual(restored.records.map((record) => record.queueId), queueIds);
  assert.equal(restored.records.every(record => record.encryptionAlgorithm === "AES-GCM-HKDF-SHA256-v2"), true);
  assert.equal("bytes" in restored.records[0], false);
  const raw = await page.evaluate(() => window.c2cQueueHarness.raw());
  assert.equal(raw.every(record => record.bytes instanceof Uint8Array && record.bytes.byteLength === record.byteLength + 16), true);
  assert.notEqual(new TextDecoder().decode(raw[0].bytes), "synthetic-original-front");
  const wrongKey = await page.evaluate(() => window.c2cQueueHarness.sync(false,"wrong-browser-operator-token-material-0123456789ABCDEF"));
  assert.equal(wrongKey.result.error, "EVIDENCE_DECRYPTION_FAILED");
  assert.equal(wrongKey.attempted.length, 0);
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status())).pending, 2);
  await page.evaluate((queueId) => window.c2cQueueHarness.tamperSlot(queueId,"tampered-slot"),queueIds[0]);
  const metadataTamper=await page.evaluate(() => window.c2cQueueHarness.sync(false));
  assert.equal(metadataTamper.result.error,"EVIDENCE_DECRYPTION_FAILED");
  assert.equal(metadataTamper.attempted.length,0);
  await page.evaluate((queueId) => window.c2cQueueHarness.tamperSlot(queueId,"front"),queueIds[0]);

  // A failed first upload must halt FIFO processing without deleting either original.
  const failed = await page.evaluate(() => window.c2cQueueHarness.sync(true));
  assert.equal(failed.result.uploaded, 0);
  assert.equal(failed.result.error, "SYNTHETIC_NETWORK_INTERRUPTION");
  assert.equal(failed.attempted.length, 1);
  assert.equal(failed.attempted[0].queueId, queueIds[0]);
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status())).pending, 2);

  // Retrying uses the same idempotency identifiers and uploads in the same order.
  const retried = await page.evaluate(() => window.c2cQueueHarness.sync(false));
  assert.equal(retried.result.uploaded, 2);
  assert.deepEqual(retried.attempted.map((item) => item.queueId), queueIds);
  assert.equal(retried.attempted[0].artifactId, failed.attempted[0].artifactId);
  assert.equal(retried.attempted[0].requestId, failed.attempted[0].requestId);

  const uploaded = await page.evaluate(() => window.c2cQueueHarness.status());
  assert.equal(uploaded.uploaded, 2);
  assert.equal(uploaded.pending, 0);
  assert.equal("bytes" in uploaded.records[0], false);

  // Old plaintext IndexedDB records are encrypted in-place before the upload attempt.
  const legacy=await page.evaluate(() => window.c2cQueueHarness.seedLegacyPlaintext());
  const migrated=await page.evaluate(() => window.c2cQueueHarness.sync(false));
  assert.equal(migrated.result.uploaded,1);
  assert.equal(migrated.attempted.length,1);
  assert.equal(migrated.attempted[0].queueId,legacy.queueId);
  const migrationStatus=await page.evaluate(() => window.c2cQueueHarness.status());
  assert.equal(migrationStatus.uploaded,3);
  assert.equal(migrationStatus.records.find(record=>record.queueId===legacy.queueId).encryptionAlgorithm,"AES-GCM-HKDF-SHA256-v2");
  assert.equal("bytes" in migrationStatus.records.find(record=>record.queueId===legacy.queueId),false);

  // Queue metadata, actor isolation, and tenant/session purge cover all four local records.
  await page.evaluate(() => window.c2cQueueHarness.addOtherActor());
  const otherActor = await page.evaluate(() => window.c2cQueueHarness.status("browser-test-other-actor"));
  assert.equal(otherActor.total, 1);
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status())).total, 3);
  assert.equal(await page.evaluate(() => window.c2cQueueHarness.purge()), 4);
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status())).total, 0);
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status("browser-test-other-actor"))).total, 0);
  await page.reload();
  await page.waitForFunction(() => Boolean(window.c2cQueueHarness));
  const rootRequeue=await page.evaluate(() => window.c2cQueueHarness.requeueAfterPurge());
  assert.deepEqual(rootRequeue,{accepted:false,error:"CONSENT_WITHDRAWN_LOCAL_TOMBSTONE"});
  assert.equal((await page.evaluate(() => window.c2cQueueHarness.status())).total,0);
  // Separate prototype queue: verify compatibility but do not confuse it with the canonical root queue.
  await page.waitForFunction(() => Boolean(window.c2cIntegratedQueueHarness));
  await page.evaluate(() => window.c2cIntegratedQueueHarness.reset());
  const integratedIds=await page.evaluate(() => window.c2cIntegratedQueueHarness.seed());
  assert.equal(integratedIds.length,2);
  await page.reload();
  await page.waitForFunction(() => Boolean(window.c2cIntegratedQueueHarness));
  let integratedStatus=await page.evaluate(() => window.c2cIntegratedQueueHarness.status());
  assert.equal(integratedStatus.total,2);
  assert.equal(integratedStatus.pending,2);
  assert.deepEqual(integratedStatus.records.map(record=>record.queueId),integratedIds);
  assert.equal(integratedStatus.records.every(record=>record.encryptionAlgorithm==="AES-GCM-HKDF-SHA256-v2"),true);
  const integratedRaw=await page.evaluate(() => window.c2cIntegratedQueueHarness.raw());
  assert.equal(integratedRaw.every(record=>record.bytes instanceof Uint8Array&&record.bytes.byteLength===record.byteLength+16),true);
  await page.evaluate((queueId) => window.c2cIntegratedQueueHarness.tamperSlot(queueId,"tampered-slot"),integratedIds[0]);
  const integratedTamper=await page.evaluate(() => window.c2cIntegratedQueueHarness.sync(false));
  assert.equal(integratedTamper.result.error,"EVIDENCE_DECRYPTION_FAILED");
  assert.equal(integratedTamper.attempted.length,0);
  await page.evaluate((queueId) => window.c2cIntegratedQueueHarness.tamperSlot(queueId,"00_front_exterior"),integratedIds[0]);
  assert.equal(integratedStatus.records.every(record=>!("bytes" in record)),true);
  const integratedWrongKey=await page.evaluate(() => window.c2cIntegratedQueueHarness.sync(false,"wrong-operator-token-material-0123456789ABCDEFGHIJKLMN"));
  assert.equal(integratedWrongKey.result.uploaded,0);
  assert.equal(integratedWrongKey.result.error,"EVIDENCE_DECRYPTION_FAILED");
  assert.equal((await page.evaluate(() => window.c2cIntegratedQueueHarness.status())).pending,2);
  const integratedFailed=await page.evaluate(() => window.c2cIntegratedQueueHarness.sync(true));
  assert.equal(integratedFailed.result.uploaded,0);
  assert.equal(integratedFailed.result.error,"SYNTHETIC_NETWORK_INTERRUPTION");
  assert.equal(integratedFailed.attempted.length,1);
  assert.equal(integratedFailed.attempted[0].queueId,integratedIds[0]);
  assert.equal((await page.evaluate(() => window.c2cIntegratedQueueHarness.status())).pending,2);
  const integratedRetry=await page.evaluate(() => window.c2cIntegratedQueueHarness.sync(false));
  assert.equal(integratedRetry.result.uploaded,2);
  assert.deepEqual(integratedRetry.attempted.map(item=>item.queueId),integratedIds);
  assert.deepEqual(integratedRetry.attempted.map(item=>item.artifactId),integratedStatus.records.map(record=>record.artifactId));
  assert.deepEqual(integratedRetry.attempted.map(item=>item.requestId),integratedStatus.records.map(record=>record.requestId));
  assert.deepEqual(integratedRetry.attempted.map(item=>item.bytes),["integrated-original-front","integrated-original-corner"]);
  assert.equal(integratedRetry.attempted[0].artifactId,integratedFailed.attempted[0].artifactId);
  assert.equal(integratedRetry.attempted[0].requestId,integratedFailed.attempted[0].requestId);
  integratedStatus=await page.evaluate(() => window.c2cIntegratedQueueHarness.status());
  assert.equal(integratedStatus.pending,0);
  assert.equal(integratedStatus.uploaded,2);
  assert.equal(integratedStatus.records.every(record=>!("bytes" in record)),true);
  const legacyCiphertext=await page.evaluate(() => window.c2cIntegratedQueueHarness.seedLegacyV1Ciphertext());
  const upgradedLegacy=await page.evaluate(() => window.c2cIntegratedQueueHarness.sync(false));
  assert.equal(upgradedLegacy.result.uploaded,1);
  assert.equal(upgradedLegacy.attempted[0].queueId,legacyCiphertext.queueId);
  assert.equal(upgradedLegacy.attempted[0].bytes,"prototype-legacy-ciphertext");
  integratedStatus=await page.evaluate(() => window.c2cIntegratedQueueHarness.status());
  assert.equal(integratedStatus.records.find(record=>record.queueId===legacyCiphertext.queueId).encryptionAlgorithm,"AES-GCM-HKDF-SHA256-v2");
  assert.equal(await page.evaluate(() => window.c2cIntegratedQueueHarness.purge()),3);
  assert.equal((await page.evaluate(() => window.c2cIntegratedQueueHarness.status())).total,0);
  await page.reload();
  await page.waitForFunction(() => Boolean(window.c2cIntegratedQueueHarness));
  const integratedRequeue=await page.evaluate(() => window.c2cIntegratedQueueHarness.requeueAfterPurge());
  assert.deepEqual(integratedRequeue,{accepted:false,error:"CONSENT_WITHDRAWN_LOCAL_TOMBSTONE"});
  assert.equal((await page.evaluate(() => window.c2cIntegratedQueueHarness.status())).total,0);

  assert.deepEqual(pageErrors, []);
  await context.close();
  process.stdout.write(JSON.stringify({
    outcome:"passed",
    checks:[
      "offline IndexedDB write",
      "page-reload recovery",
      "FIFO fail-stop",
      "stable retry identifiers",
      "binary removal after acceptance",
      "tenant/actor isolation",
      "tenant/session purge",
      "withdrawal tombstone blocks stale-tab requeue across reload",
      "prototype queue metadata authentication",
      "prototype legacy ciphertext migration",
    ],
  },null,2)+"\n");
} finally {
  await browser.close();
}
