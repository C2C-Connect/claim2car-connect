#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="${C2C_STAGING_ROOT:-/var/lib/claim2car}"; CONFIG="${C2C_STAGING_RUNTIME_CONFIG:-/etc/claim2car/runtime}"
IMAGE_REF="${OCI_IMAGE_REF:-}"; REGISTRY="${OCI_REGISTRY:-}"; REGISTRY_USER="${OCI_REGISTRY_USERNAME:-}"; REGISTRY_TOKEN="${OCI_REGISTRY_TOKEN:-}"
APP_PORT="${C2C_STAGING_LOOPBACK_PORT:-8000}"; DB_IMAGE="${C2C_POSTGRES_IMAGE:-}"
APP_CONTAINER=claim2car-app; DB_CONTAINER=claim2car-db; OCR_CONTAINER=claim2car-ocr; WORKER_CONTAINER=claim2car-deletion-worker; NETWORK=claim2car-staging; DATA_NETWORK=claim2car-data-private; OCR_NETWORK=claim2car-ocr-private
fail(){ echo "FAIL: $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || fail "Run as root."
[[ "$IMAGE_REF" =~ :sha-[a-f0-9]{40}@sha256:[a-f0-9]{64}$ ]] || fail "OCI_IMAGE_REF must include commit tag and pinned digest."
[[ -n "$REGISTRY" && -n "$REGISTRY_USER" && -n "$REGISTRY_TOKEN" ]] || fail "Registry credentials missing."
[[ "$IMAGE_REF" == "$REGISTRY/"* ]] || fail "OCI_IMAGE_REF must use the authenticated OCI_REGISTRY host."
[[ "$DB_IMAGE" =~ @sha256:[a-f0-9]{64}$ ]] || fail "C2C_POSTGRES_IMAGE must be pinned by sha256 digest."
[[ "$APP_PORT" =~ ^[0-9]{1,5}$ ]] && (( APP_PORT>=1024 && APP_PORT<=65535 )) || fail "Invalid loopback port."
[[ -d "$CONFIG" && ! -L "$CONFIG" ]] || fail "Runtime config directory missing or symlinked."
for p in "$ROOT/postgres" "$ROOT/evidence"; do
 [[ -d "$p" && ! -L "$p" ]] || fail "Storage path missing or symlinked: $p"
 mountpoint -q "$p" || fail "Storage path not mounted: $p"
 [[ "$(stat -c %u:%g "$p")" == 10001:10001 ]] || fail "Storage mount root must be UID/GID 10001: $p"
 mode="$(stat -c %a "$p")"
 if [[ "$p" == "$ROOT/postgres" ]]; then
  [[ "$mode" == 750 ]] || fail "PostgreSQL storage mount root must be mode 0750: $p"
 else
  [[ "$mode" == 700 ]] || fail "Evidence storage mount root must be mode 0700: $p"
 fi
done
postgres_source="$(findmnt -rn -o SOURCE --mountpoint "$ROOT/postgres")" || fail "Unable to resolve PostgreSQL mount source."
evidence_source="$(findmnt -rn -o SOURCE --mountpoint "$ROOT/evidence")" || fail "Unable to resolve evidence mount source."
[[ -n "$postgres_source" && -n "$evidence_source" && "$postgres_source" != "$evidence_source" ]] || fail "PostgreSQL and evidence storage must be distinct mounted volumes."
for f in runtime.env capture-runtime.json postgres-init.sql seed-tenant.sql; do [[ -s "$CONFIG/$f" && ! -L "$CONFIG/$f" ]] || fail "Missing or symlinked bootstrap file: $CONFIG/$f"; done
[[ "$(stat -c %u "$CONFIG/runtime.env")" == 0 && "$(stat -c %a "$CONFIG/runtime.env")" == 600 ]] || fail "runtime.env must be root-owned mode 0600."
[[ "$(stat -c %u "$CONFIG/capture-runtime.json")" == 0 && "$(stat -c %a "$CONFIG/capture-runtime.json")" == 640 ]] || fail "capture-runtime.json must be root-owned mode 0640."
source "$CONFIG/runtime.env"
[[ -f "$CONFIG/deletion-worker.env" && "$(stat -c '%a' "$CONFIG/deletion-worker.env")" == "600" && "$(stat -c '%u:%g' "$CONFIG/deletion-worker.env")" == "0:0" ]] || fail "Deletion-worker bootstrap secret file must be root-owned mode 0600."
source "$CONFIG/deletion-worker.env"
install -d -o root -g 10001 -m 0750 "$CONFIG/secrets"
printf '%s' "$C2C_DELETION_WORKER_DATABASE_URL" > "$CONFIG/secrets/deletion-worker-database-url"
chown root:10001 "$CONFIG/secrets/deletion-worker-database-url"
chmod 0440 "$CONFIG/secrets/deletion-worker-database-url"
unset C2C_DELETION_WORKER_DATABASE_URL
OCI_DOCUMENT_KEK_SECRET_OCID="${OCI_DOCUMENT_KEK_SECRET_OCID:-}"
OCI_OCR_SERVICE_TOKEN_SECRET_OCID="${OCI_OCR_SERVICE_TOKEN_SECRET_OCID:-}"
[[ "$OCI_DOCUMENT_KEK_SECRET_OCID" =~ ^ocid1\.vaultsecret\.[a-zA-Z0-9.]+$ ]] || fail "OCI_DOCUMENT_KEK_SECRET_OCID is missing or invalid in runtime.env."
[[ "$OCI_OCR_SERVICE_TOKEN_SECRET_OCID" =~ ^ocid1\.vaultsecret\.[a-zA-Z0-9.]+$ ]] || fail "OCI_OCR_SERVICE_TOKEN_SECRET_OCID is missing or invalid in runtime.env."
[[ "$IMAGE_REF" =~ :sha-([a-f0-9]{40})@sha256:[a-f0-9]{64}$ ]] || fail "Unable to bind OCR image tag to app commit."
image_commit="${BASH_REMATCH[1]}"
image_repository="${IMAGE_REF%%:sha-*}"
OCR_IMAGE_TAG="${image_repository}:ocr-sha-${image_commit}"
oci_bin="/opt/oci-cli-venv/bin/oci"
[[ -x "$oci_bin" ]] || fail "OCI CLI is unavailable for Vault secret retrieval."
secret_content() {
 "$oci_bin" secrets secret-bundle get --secret-id "$1" --auth instance_principal \
  --query 'data."secret-bundle-content".content' --raw-output
}
install -d -o root -g 10001 -m 0750 "$CONFIG/secrets"
document_secret_b64="$(secret_content "$OCI_DOCUMENT_KEK_SECRET_OCID")" || fail "Unable to read document KEK keyring from OCI Vault."
document_secret_json="$(printf '%s' "$document_secret_b64" | base64 --decode)" || fail "Document KEK Vault payload is not valid base64."
document_secret_source="$(mktemp "$CONFIG/secrets/.document-keyring.XXXXXX")" || fail "Unable to create temporary Vault secret file."
chmod 0600 "$document_secret_source"
printf '%s' "$document_secret_json" > "$document_secret_source"
python3 - "$document_secret_source" "$CONFIG/secrets/document-keyring.json" "$CONFIG/secrets/document-key-id" <<'PY'
import base64
import json
import re
import sys
from pathlib import Path
document=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if type(document) is not dict or set(document) != {"active_key_id","keyring"}:
    raise SystemExit("Invalid document KEK Vault secret schema.")
active=document["active_key_id"]
ring=document["keyring"]
if not isinstance(active,str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}",active):
    raise SystemExit("Invalid active document KEK identifier.")
if type(ring) is not dict or active not in ring or not ring:
    raise SystemExit("Document KEK keyring does not contain its active key.")
for key_id,encoded in ring.items():
    if not isinstance(key_id,str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}",key_id):
        raise SystemExit("Invalid document KEK version identifier.")
    key=base64.b64decode(encoded,validate=True)
    if len(key)!=32:
        raise SystemExit("Document KEK version must decode to 32 bytes.")
Path(sys.argv[2]).write_text(json.dumps(ring,separators=(",",":")),encoding="utf-8")
Path(sys.argv[3]).write_text(active,encoding="utf-8")
PY
rm -f "$document_secret_source"
chown root:10001 "$CONFIG/secrets/document-keyring.json" "$CONFIG/secrets/document-key-id"
chmod 0440 "$CONFIG/secrets/document-keyring.json" "$CONFIG/secrets/document-key-id"
ocr_secret_b64="$(secret_content "$OCI_OCR_SERVICE_TOKEN_SECRET_OCID")" || fail "Unable to read OCR service token from OCI Vault."
printf '%s' "$ocr_secret_b64" | base64 --decode > "$CONFIG/secrets/ocr-token" || fail "OCR service token Vault payload is not valid base64."
token_length="$(wc -c < "$CONFIG/secrets/ocr-token" | tr -d ' ')"
[[ "$token_length" =~ ^[0-9]+$ ]] && (( token_length>=43 && token_length<=128 )) || fail "OCR service token length is invalid."
grep -Eq '^[A-Za-z0-9_-]{43,128}$' "$CONFIG/secrets/ocr-token" || fail "OCR service token format is invalid."
authfile="$(mktemp /run/claim2car-ocir-auth.XXXXXX)" || fail "Unable to create ephemeral registry auth file."
cleanup_authfile() { rm -f "$authfile"; }
trap cleanup_authfile EXIT
chmod 0600 "$authfile"
printf '%s' "$REGISTRY_TOKEN" | podman login --authfile "$authfile" "$REGISTRY" --username "$REGISTRY_USER" --password-stdin
podman pull --authfile "$authfile" "$DB_IMAGE"
podman pull --authfile "$authfile" "$IMAGE_REF"
podman pull --authfile "$authfile" "$OCR_IMAGE_TAG"
cleanup_authfile
trap - EXIT
unset REGISTRY_TOKEN
install -d -o 10001 -g 10001 "$ROOT/postgres/pgdata"
db_arch="$(podman image inspect "$DB_IMAGE" --format '{{.Os}}/{{.Architecture}}')"; [[ "$db_arch" == "linux/arm64" ]] || fail "Expected ARM64 PostgreSQL image; got $db_arch."
arch="$(podman image inspect "$IMAGE_REF" --format '{{.Os}}/{{.Architecture}}')"; [[ "$arch" == "linux/arm64" ]] || fail "Expected ARM64 app image; got $arch."
ocr_arch="$(podman image inspect "$OCR_IMAGE_TAG" --format '{{.Os}}/{{.Architecture}}')"; [[ "$ocr_arch" == "linux/arm64" ]] || fail "Expected ARM64 OCR image; got $ocr_arch."
ocr_digest="$(podman image inspect "$OCR_IMAGE_TAG" --format '{{.Digest}}')"
[[ "$ocr_digest" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "OCR image did not resolve to an immutable manifest digest."
OCR_IMAGE_REF="${OCR_IMAGE_TAG}@${ocr_digest}"
podman network exists "$NETWORK" || podman network create "$NETWORK" >/dev/null
if podman network exists "$DATA_NETWORK"; then
 data_network_internal="$(podman network inspect "$DATA_NETWORK" --format '{{.Internal}}')"
 [[ "$data_network_internal" == "true" ]] || fail "Existing database network is not isolated/internal."
else
 podman network create --internal "$DATA_NETWORK" >/dev/null
fi
if podman network exists "$OCR_NETWORK"; then
 ocr_network_internal="$(podman network inspect "$OCR_NETWORK" --format '{{.Internal}}')"
 [[ "$ocr_network_internal" == "true" ]] || fail "Existing OCR network is not isolated/internal."
else
 podman network create --internal "$OCR_NETWORK" >/dev/null
fi
if ! podman container exists "$DB_CONTAINER"; then
 podman run -d --name "$DB_CONTAINER" --restart=always --network "$DATA_NETWORK" --network-alias claim2car-db -e POSTGRES_PASSWORD="$PG_ADMIN_PASSWORD" -e POSTGRES_DB=postgres -e PGDATA=/var/lib/postgresql/data/pgdata -p 127.0.0.1:5432:5432 -v "$ROOT/postgres:/var/lib/postgresql/data:Z" -v "$CONFIG/postgres-init.sql:/docker-entrypoint-initdb.d/00-bootstrap.sql:ro,Z" "$DB_IMAGE"
else
 db_mount="$(podman inspect "$DB_CONTAINER" --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Source}}{{end}}{{end}}')" || fail "Unable to inspect existing PostgreSQL container."
 [[ "$db_mount" == "$ROOT/postgres" ]] || fail "Existing PostgreSQL container is bound to unexpected storage: $db_mount"
 db_image_id="$(podman inspect "$DB_CONTAINER" --format '{{.Image}}')" || fail "Unable to inspect PostgreSQL image identity."
 expected_db_image_id="$(podman image inspect "$DB_IMAGE" --format '{{.Id}}')" || fail "Unable to inspect pinned PostgreSQL image."
 [[ "$db_image_id" == "$expected_db_image_id" ]] || fail "Existing PostgreSQL container image differs from requested digest; controlled DB image migration/recreation required."
 podman start "$DB_CONTAINER" >/dev/null || fail "Existing PostgreSQL container failed to start."
fi
db_networks="$(podman network inspect "$DATA_NETWORK" --format '{{range .Containers}}{{.Name}} {{end}}')"
if [[ " $db_networks " != *" $DB_CONTAINER "* ]]; then
 podman network connect --alias claim2car-db "$DATA_NETWORK" "$DB_CONTAINER" >/dev/null
fi
podman network disconnect "$NETWORK" "$DB_CONTAINER" >/dev/null 2>&1 || true
ready=0; for i in $(seq 1 90); do if podman exec "$DB_CONTAINER" pg_isready -U postgres -d postgres >/dev/null 2>&1; then ready=1; break; fi; sleep 2; done
[[ "$ready" == 1 ]] || fail "PostgreSQL not ready."
podman run --rm --network "$DATA_NETWORK" -e MIGRATION_DATABASE_URL="$MIGRATION_DATABASE_URL" "$IMAGE_REF" python -m database.migrate
podman exec -i "$DB_CONTAINER" psql -U postgres -d claim2car -v ON_ERROR_STOP=1 < "$CONFIG/seed-tenant.sql"
previous=""; [[ -f "$CONFIG/last-image-ref" ]] && previous="$(cat "$CONFIG/last-image-ref")"
previous_ocr=""; [[ -f "$CONFIG/last-ocr-image-ref" ]] && previous_ocr="$(cat "$CONFIG/last-ocr-image-ref")"
previous_worker=""; [[ -f "$CONFIG/last-worker-image-ref" ]] && previous_worker="$(cat "$CONFIG/last-worker-image-ref")"
run_ocr(){ local ref="$1"; podman run -d --name "$OCR_CONTAINER" --restart=always --network "$OCR_NETWORK" --network-alias claim2car-ocr --user 10001:10001 --memory=4g --cpus=2 --pids-limit=256 --read-only --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec,size=128m,uid=10001,gid=10001 -e OMP_NUM_THREADS=2 -e OPENBLAS_NUM_THREADS=2 -e MKL_NUM_THREADS=2 -e C2C_OCR_SERVICE_TOKEN_FILE=/run/secrets/ocr-token -v "$CONFIG/secrets/ocr-token:/run/secrets/ocr-token:ro,Z" "$ref"; }
wait_for_ocr(){
 for i in $(seq 1 60); do
  if podman exec "$OCR_CONTAINER" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health/live',timeout=2).read()" >/dev/null 2>&1; then return 0; fi
  sleep 2
 done
 return 1
}
run_worker(){
 local ref="$1"
 podman run -d --name "$WORKER_CONTAINER" --restart=always --network "$DATA_NETWORK" --user 10001:10001 --read-only --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m,uid=10001,gid=10001 \
  -e C2C_DELETION_WORKER_DATABASE_URL_FILE=/run/secrets/deletion-worker-database-url \
  -e C2C_DELETION_WORKER_TENANT_ID="$C2C_DELETION_WORKER_TENANT_ID" \
  -e C2C_DELETION_WORKER_POLL_SECONDS="${C2C_DELETION_WORKER_POLL_SECONDS:-15}" \
  -e C2C_DELETION_WORKER_BATCH_SIZE="${C2C_DELETION_WORKER_BATCH_SIZE:-25}" \
  -e C2C_DELETION_WORKER_LEASE_SECONDS="${C2C_DELETION_WORKER_LEASE_SECONDS:-300}" \
  -e C2C_ARTIFACT_STORAGE_ROOT=/var/lib/claim2car/evidence \
  -e C2C_REQUIRE_PERSISTENT_EVIDENCE_MOUNT=true \
  -v "$CONFIG/secrets/deletion-worker-database-url:/run/secrets/deletion-worker-database-url:ro,Z" \
  -v "$ROOT/evidence:/var/lib/claim2car/evidence:rw,Z" \
  "$ref" python -m app.consent_deletion_worker --loop
}
wait_for_worker(){
 for i in $(seq 1 30); do
  if podman exec "$WORKER_CONTAINER" python -c "import sys; p=open('/proc/1/cmdline','rb').read(); sys.exit(0 if b'app.consent_deletion_worker' in p else 1)" >/dev/null 2>&1; then return 0; fi
  sleep 2
 done
 return 1
}
podman stop "$OCR_CONTAINER" >/dev/null 2>&1 || true; podman rm "$OCR_CONTAINER" >/dev/null 2>&1 || true
if ! run_ocr "$OCR_IMAGE_REF" || ! wait_for_ocr; then
 podman logs "$OCR_CONTAINER" >&2 || true
 podman stop "$OCR_CONTAINER" >/dev/null 2>&1 || true; podman rm "$OCR_CONTAINER" >/dev/null 2>&1 || true
 if [[ -n "$previous_ocr" ]]; then run_ocr "$previous_ocr" && wait_for_ocr || fail "New OCR worker failed and previous OCR worker could not be restored."; fi
 fail "Private OCR worker failed readiness; application was not restarted."
fi
worker_was_running=false
if [[ "$(podman inspect "$WORKER_CONTAINER" --format '{{.State.Running}}' 2>/dev/null || echo false)" == "true" ]]; then worker_was_running=true; fi
podman stop "$WORKER_CONTAINER" >/dev/null 2>&1 || true
podman rm "$WORKER_CONTAINER" >/dev/null 2>&1 || true
if ! run_worker "$IMAGE_REF" || ! wait_for_worker; then
 podman logs "$WORKER_CONTAINER" >&2 || true
 podman stop "$WORKER_CONTAINER" >/dev/null 2>&1 || true
 podman rm "$WORKER_CONTAINER" >/dev/null 2>&1 || true
 if [[ "$worker_was_running" == true && -n "$previous_worker" ]]; then
  run_worker "$previous_worker" && wait_for_worker || fail "New deletion worker failed and previous worker could not be restored."
 fi
 podman stop "$OCR_CONTAINER" >/dev/null 2>&1 || true; podman rm "$OCR_CONTAINER" >/dev/null 2>&1 || true
 if [[ -n "$previous_ocr" ]]; then run_ocr "$previous_ocr" && wait_for_ocr || fail "Deletion worker failed and previous OCR worker could not be restored."; fi
 fail "Supervised deletion worker failed readiness; application was not restarted."
fi
printf '%s\\n' "$IMAGE_REF" > "$CONFIG/last-worker-image-ref"; chmod 0600 "$CONFIG/last-worker-image-ref"
podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true; podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
run_app(){ local ref="$1"; podman run -d --name "$APP_CONTAINER" --restart=always --network "$NETWORK" --user 10001:10001 --read-only --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m,uid=10001,gid=10001 -p "127.0.0.1:$APP_PORT:8000" -e C2C_RUNTIME_MODE=integrated -e APP_DATABASE_URL="$APP_DATABASE_URL" -e C2C_INTERNAL_SERVICE_TOKEN="$C2C_INTERNAL_SERVICE_TOKEN" -e C2C_VIN_HMAC_PEPPER="$C2C_VIN_HMAC_PEPPER" -e C2C_CAPTURE_CONFIG_FILE=/run/secrets/capture-runtime.json -e C2C_ARTIFACT_STORAGE_ROOT=/var/lib/claim2car/evidence -e C2C_REQUIRE_PERSISTENT_EVIDENCE_MOUNT=true -e C2C_DOCUMENT_KEK_ID="$C2C_DOCUMENT_KEK_ID" -e C2C_DOCUMENT_KEK_KEYRING_FILE=/run/secrets/document-keyring.json -e C2C_OCR_SERVICE_URL="$C2C_OCR_SERVICE_URL" -e C2C_OCR_SERVICE_TOKEN_FILE=/run/secrets/ocr-token -e SQUARE_ENVIRONMENT="${SQUARE_ENVIRONMENT:-}" -e SQUARE_SANDBOX_ACCESS_TOKEN="${SQUARE_SANDBOX_ACCESS_TOKEN:-}" -e SQUARE_SANDBOX_LOCATION_ID="${SQUARE_SANDBOX_LOCATION_ID:-}" -e SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY="${SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY:-}" -e SQUARE_SANDBOX_WEBHOOK_URL="${SQUARE_SANDBOX_WEBHOOK_URL:-}" -v "$ROOT/evidence:/var/lib/claim2car/evidence:Z" -v "$CONFIG/capture-runtime.json:/run/secrets/capture-runtime.json:ro,Z" -v "$CONFIG/secrets/document-keyring.json:/run/secrets/document-keyring.json:ro,Z" -v "$CONFIG/secrets/ocr-token:/run/secrets/ocr-token:ro,Z" "$ref" && podman network connect "$DATA_NETWORK" "$APP_CONTAINER" && podman network connect "$OCR_NETWORK" "$APP_CONTAINER"; }
image_revision() {
 local ref="$1"
 [[ "$ref" =~ :sha-([a-f0-9]{40})@sha256:[a-f0-9]{64}$ ]] || return 1
 printf '%s' "${BASH_REMATCH[1]}"
}
wait_for_app() {
 local expected_revision="$1"
 for i in $(seq 1 60); do
  if curl --fail --silent "http://127.0.0.1:$APP_PORT/health/ready" >/dev/null 2>&1 && curl --fail --silent "http://127.0.0.1:$APP_PORT/health/build" | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if data.get("revision")==sys.argv[1] else 1)' "$expected_revision"; then return 0; fi
  sleep 3
 done
 return 1
}
revision="$(image_revision "$IMAGE_REF")" || fail "Unable to extract exact revision from requested image ref."
if ! run_app "$IMAGE_REF" || ! wait_for_app "$revision"; then
 podman logs "$APP_CONTAINER" >&2 || true
 podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true
 podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
 podman stop "$OCR_CONTAINER" >/dev/null 2>&1 || true; podman rm "$OCR_CONTAINER" >/dev/null 2>&1 || true
 if [[ -n "$previous_ocr" ]]; then
  run_ocr "$previous_ocr" && wait_for_ocr || fail "New application failed and previous OCR worker could not be restored."
 fi
 if [[ -n "$previous" ]]; then
  previous_revision="$(image_revision "$previous")" || fail "New image failed and recorded rollback reference is invalid; no rollback launched."
  if run_app "$previous" && wait_for_app "$previous_revision"; then
   echo "PASS: rollback image readiness and exact revision verified: $previous_revision" >&2
  else
   podman logs "$APP_CONTAINER" >&2 || true
   podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true
   podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
   fail "New deployment failed; rollback image also failed readiness/revision verification."
  fi
 else
  fail "New deployment failed and no prior image is recorded; app remains stopped."
 fi
 fail "New deployment failed; previous image was restored and verified. Database migrations are not automatically reversed."
fi
systemctl enable --now podman-restart.service >/dev/null 2>&1 || fail "Podman restart service unavailable; reboot persistence cannot be guaranteed."
printf '%s\n' "$IMAGE_REF" > "$CONFIG/last-image-ref"; chmod 0600 "$CONFIG/last-image-ref"
printf '%s\n' "$OCR_IMAGE_REF" > "$CONFIG/last-ocr-image-ref"; chmod 0600 "$CONFIG/last-ocr-image-ref"
printf '%s\n' "$IMAGE_REF" > "$CONFIG/last-worker-image-ref"; chmod 0600 "$CONFIG/last-worker-image-ref"
unset C2C_DOCUMENT_KEK_KEYRING_FILE C2C_OCR_SERVICE_TOKEN_FILE C2C_OCR_SERVICE_URL C2C_DOCUMENT_KEK_ID
echo "PASS: API, private PaddleOCR, and tenant-bound deletion worker deployed; API revision/readiness, OCR health, and worker process verified."
 "$CONFIG/secrets/ocr-token" || fail "OCR service token format is invalid."
chown root:10001 "$CONFIG/secrets/ocr-token"
chmod 0440 "$CONFIG/secrets/ocr-token"
C2C_DOCUMENT_KEK_ID="$(cat "$CONFIG/secrets/document-key-id")"
C2C_DOCUMENT_KEK_KEYRING_FILE="$CONFIG/secrets/document-keyring.json"
C2C_OCR_SERVICE_TOKEN_FILE="$CONFIG/secrets/ocr-token"
C2C_OCR_SERVICE_URL="http://claim2car-ocr:8081"
unset document_secret_b64 document_secret_json ocr_secret_b64 token_length
authfile="$(mktemp /run/claim2car-ocir-auth.XXXXXX)" || fail "Unable to create ephemeral registry auth file."
cleanup_authfile() { rm -f "$authfile"; }
trap cleanup_authfile EXIT
chmod 0600 "$authfile"
printf '%s' "$REGISTRY_TOKEN" | podman login --authfile "$authfile" "$REGISTRY" --username "$REGISTRY_USER" --password-stdin
podman pull --authfile "$authfile" "$DB_IMAGE"
podman pull --authfile "$authfile" "$IMAGE_REF"
cleanup_authfile
trap - EXIT
unset REGISTRY_TOKEN
install -d -o 10001 -g 10001 "$ROOT/postgres/pgdata"
db_arch="$(podman image inspect "$DB_IMAGE" --format '{{.Os}}/{{.Architecture}}')"; [[ "$db_arch" == "linux/arm64" ]] || fail "Expected ARM64 PostgreSQL image; got $db_arch."
arch="$(podman image inspect "$IMAGE_REF" --format '{{.Os}}/{{.Architecture}}')"; [[ "$arch" == "linux/arm64" ]] || fail "Expected ARM64 app image; got $arch."
podman network exists "$NETWORK" || podman network create "$NETWORK"
if ! podman container exists "$DB_CONTAINER"; then
 podman run -d --name "$DB_CONTAINER" --restart=always --network "$NETWORK" --network-alias claim2car-db -e POSTGRES_PASSWORD="$PG_ADMIN_PASSWORD" -e POSTGRES_DB=postgres -e PGDATA=/var/lib/postgresql/data/pgdata -p 127.0.0.1:5432:5432 -v "$ROOT/postgres:/var/lib/postgresql/data:Z" -v "$CONFIG/postgres-init.sql:/docker-entrypoint-initdb.d/00-bootstrap.sql:ro,Z" "$DB_IMAGE"
else
 db_mount="$(podman inspect "$DB_CONTAINER" --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Source}}{{end}}{{end}}')" || fail "Unable to inspect existing PostgreSQL container."
 [[ "$db_mount" == "$ROOT/postgres" ]] || fail "Existing PostgreSQL container is bound to unexpected storage: $db_mount"
 db_image_id="$(podman inspect "$DB_CONTAINER" --format '{{.Image}}')" || fail "Unable to inspect PostgreSQL image identity."
 expected_db_image_id="$(podman image inspect "$DB_IMAGE" --format '{{.Id}}')" || fail "Unable to inspect pinned PostgreSQL image."
 [[ "$db_image_id" == "$expected_db_image_id" ]] || fail "Existing PostgreSQL container image differs from requested digest; controlled DB image migration/recreation required."
 podman start "$DB_CONTAINER" >/dev/null || fail "Existing PostgreSQL container failed to start."
fi
ready=0; for i in $(seq 1 90); do if podman exec "$DB_CONTAINER" pg_isready -U postgres -d postgres >/dev/null 2>&1; then ready=1; break; fi; sleep 2; done
[[ "$ready" == 1 ]] || fail "PostgreSQL not ready."
podman run --rm --network "$NETWORK" -e MIGRATION_DATABASE_URL="$MIGRATION_DATABASE_URL" "$IMAGE_REF" python -m database.migrate
podman exec -i "$DB_CONTAINER" psql -U postgres -d claim2car -v ON_ERROR_STOP=1 < "$CONFIG/seed-tenant.sql"
previous=""; [[ -f "$CONFIG/last-image-ref" ]] && previous="$(cat "$CONFIG/last-image-ref")"
podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true; podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
run_app(){ local ref="$1"; podman run -d --name "$APP_CONTAINER" --restart=always --network "$NETWORK" --user 10001:10001 --read-only --cap-drop=ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m,uid=10001,gid=10001 -p "127.0.0.1:$APP_PORT:8000" -e C2C_RUNTIME_MODE=integrated -e APP_DATABASE_URL="$APP_DATABASE_URL" -e C2C_INTERNAL_SERVICE_TOKEN="$C2C_INTERNAL_SERVICE_TOKEN" -e C2C_VIN_HMAC_PEPPER="$C2C_VIN_HMAC_PEPPER" -e C2C_CAPTURE_CONFIG_FILE=/run/secrets/capture-runtime.json -e C2C_ARTIFACT_STORAGE_ROOT=/var/lib/claim2car/evidence -e C2C_REQUIRE_PERSISTENT_EVIDENCE_MOUNT=true -e SQUARE_ENVIRONMENT="${SQUARE_ENVIRONMENT:-}" -e SQUARE_SANDBOX_ACCESS_TOKEN="${SQUARE_SANDBOX_ACCESS_TOKEN:-}" -e SQUARE_SANDBOX_LOCATION_ID="${SQUARE_SANDBOX_LOCATION_ID:-}" -e SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY="${SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY:-}" -e SQUARE_SANDBOX_WEBHOOK_URL="${SQUARE_SANDBOX_WEBHOOK_URL:-}" -v "$ROOT/evidence:/var/lib/claim2car/evidence:Z" -v "$CONFIG/capture-runtime.json:/run/secrets/capture-runtime.json:ro,Z" "$ref"; }
image_revision() {
 local ref="$1"
 [[ "$ref" =~ :sha-([a-f0-9]{40})@sha256:[a-f0-9]{64}$ ]] || return 1
 printf '%s' "${BASH_REMATCH[1]}"
}
wait_for_app() {
 local expected_revision="$1"
 for i in $(seq 1 60); do
  if curl --fail --silent "http://127.0.0.1:$APP_PORT/health/ready" >/dev/null 2>&1 && curl --fail --silent "http://127.0.0.1:$APP_PORT/health/build" | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if data.get("revision")==sys.argv[1] else 1)' "$expected_revision"; then return 0; fi
  sleep 3
 done
 return 1
}
revision="$(image_revision "$IMAGE_REF")" || fail "Unable to extract exact revision from requested image ref."
if ! run_app "$IMAGE_REF" || ! wait_for_app "$revision"; then
 podman logs "$APP_CONTAINER" >&2 || true
 podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true
 podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
 if [[ -n "$previous" ]]; then
  previous_revision="$(image_revision "$previous")" || fail "New image failed and recorded rollback reference is invalid; no rollback launched."
  if run_app "$previous" && wait_for_app "$previous_revision"; then
   echo "PASS: rollback image readiness and exact revision verified: $previous_revision" >&2
  else
   podman logs "$APP_CONTAINER" >&2 || true
   podman stop "$APP_CONTAINER" >/dev/null 2>&1 || true
   podman rm "$APP_CONTAINER" >/dev/null 2>&1 || true
   fail "New deployment failed; rollback image also failed readiness/revision verification."
  fi
 else
  fail "New deployment failed and no prior image is recorded; app remains stopped."
 fi
 fail "New deployment failed; previous image was restored and verified. Database migrations are not automatically reversed."
fi
systemctl enable --now podman-restart.service >/dev/null 2>&1 || fail "Podman restart service unavailable; reboot persistence cannot be guaranteed."
printf '%s\n' "$IMAGE_REF" > "$CONFIG/last-image-ref"; chmod 0600 "$CONFIG/last-image-ref"
printf '%s\n' "$OCR_IMAGE_REF" > "$CONFIG/last-ocr-image-ref"; chmod 0600 "$CONFIG/last-ocr-image-ref"
unset C2C_DOCUMENT_KEK_KEYRING_FILE C2C_OCR_SERVICE_TOKEN_FILE C2C_OCR_SERVICE_URL C2C_DOCUMENT_KEK_ID
echo "PASS: app and private OCR worker deployed; app readiness/revision and OCR health checked. OCR is isolated to the private Podman network."
