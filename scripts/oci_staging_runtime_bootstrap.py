#!/usr/bin/env python3
"""Generate one-time synthetic staging runtime credentials."""
import argparse,base64,hashlib,json,os,secrets,shlex,tempfile,textwrap,time,uuid
from pathlib import Path
def write(p,s):
 p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
 fd,t=tempfile.mkstemp(prefix="."+p.name+".",dir=p.parent)
 try:
  os.fchmod(fd,0o600)
  with os.fdopen(fd,"w",encoding="utf-8") as stream:
   stream.write(s); stream.flush(); os.fsync(stream.fileno())
  os.replace(t,p)
  dfd=os.open(p.parent,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
  try: os.fsync(dfd)
  finally: os.close(dfd)
 finally:
  if os.path.exists(t): os.unlink(t)
def lit(v): return "'"+v.replace("'","''")+"'"
def main():
 a=argparse.ArgumentParser(); a.add_argument("--dir",default="/etc/claim2car/runtime"); x=a.parse_args(); root=Path(x.dir)
 if root.is_symlink(): raise SystemExit("RUNTIME_SECRET_DIRECTORY_SYMLINK; refusing to follow")
 root.mkdir(parents=True,exist_ok=True); os.chmod(root,0o700)
 lock=root/".bootstrap.lock"
 try:
  fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 except FileExistsError:
  raise SystemExit("RUNTIME_BOOTSTRAP_LOCKED; another bootstrap or abandoned lock exists")
 try:
  with os.fdopen(fd,"w",encoding="utf-8") as stream:
   stream.write(f"pid={os.getpid()}\n"); stream.flush(); os.fsync(stream.fileno())
  if any(p!=lock for p in root.iterdir()):
   raise SystemExit("RUNTIME_SECRET_DIRECTORY_NOT_EMPTY; refusing overwrite")
  admin,mig,worker=[secrets.token_hex(32) for _ in range(3)]; tenant=str(uuid.uuid4()); service=secrets.token_urlsafe(48); pepper=secrets.token_hex(32); document_key=base64.b64encode(secrets.token_bytes(32)).decode("ascii"); document_key_id="staging-doc-"+uuid.uuid4().hex; document_keys_json=json.dumps({document_key_id:document_key},separators=(",",":")); ocr_token=secrets.token_urlsafe(48)
  actor_roles={role:"c2c_"+role for role in ("owner","operator","reviewer")}; actor_passwords={role:secrets.token_hex(32) for role in actor_roles}
  creds=[]; tokens=[]
  for role in ("owner","operator","reviewer"):
   token=secrets.token_urlsafe(32); tokens.append(f"{role}: {token}")
   creds.append({"actor_id":"staging-"+role,"tenant_id":tenant,"database_role":actor_roles[role],"token_sha256":hashlib.sha256(token.encode()).hexdigest(),"expires_at":int(time.time())+180*86400,"enabled":True,"actor_role":role})
  dsn=lambda u,p:f"postgresql://{u}:{p}@claim2car-db:5432/claim2car"
  dsn_by_role={actor_roles[role]:dsn(actor_roles[role],actor_passwords[role]) for role in actor_roles}
  cfg={"health_database_url":dsn_by_role[actor_roles["operator"]],"dsn_by_role":dsn_by_role,"credentials":creds}
  actor_role_sql="\n".join(f"CREATE ROLE {actor_roles[role]} LOGIN INHERIT PASSWORD {lit(actor_passwords[role])} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;\nGRANT faos_app TO {actor_roles[role]};" for role in actor_roles)
  actor_binding_sql="\n".join(f"INSERT INTO faos.tenant_login_bindings(role_oid,role_name,tenant_id,enabled,actor_id,actor_role) SELECT oid,rolname,{lit(tenant)}::uuid,true,{lit('staging-'+role)},{lit(role)} FROM pg_roles WHERE rolname='{actor_roles[role]}' ON CONFLICT(role_oid) DO UPDATE SET enabled=EXCLUDED.enabled,actor_id=EXCLUDED.actor_id,actor_role=EXCLUDED.actor_role WHERE faos.tenant_login_bindings.role_name=EXCLUDED.role_name AND faos.tenant_login_bindings.tenant_id=EXCLUDED.tenant_id;\nDO $seed$ BEGIN IF NOT EXISTS(SELECT 1 FROM faos.tenant_login_bindings WHERE role_name='{actor_roles[role]}' AND tenant_id={lit(tenant)}::uuid AND enabled AND actor_id={lit('staging-'+role)} AND actor_role={lit(role)}) THEN RAISE EXCEPTION 'STAGING_ROLE_BINDING_CONFLICT'; END IF; END $seed$;" for role in actor_roles)
  write(root/"capture-runtime.json",json.dumps(cfg,indent=2)+"\n")
  if os.geteuid()==0: os.chown(root/"capture-runtime.json",0,10001)
  os.chmod(root/"capture-runtime.json",0o640)
  postgres_init_sql=textwrap.dedent(f"""
 CREATE ROLE faos_migrator LOGIN PASSWORD {lit(mig)};
 CREATE ROLE faos_app NOLOGIN;
 {actor_role_sql}
 CREATE ROLE faos_fixture LOGIN PASSWORD {lit(secrets.token_hex(32))};
 CREATE ROLE faos_writer NOLOGIN;
 CREATE ROLE faos_deletion_worker NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
 CREATE ROLE c2c_deletion_worker LOGIN INHERIT PASSWORD {lit(worker)} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
 GRANT faos_deletion_worker TO c2c_deletion_worker;
 CREATE DATABASE claim2car OWNER postgres;
 GRANT CONNECT ON DATABASE claim2car TO faos_app;
 GRANT CONNECT ON DATABASE claim2car TO faos_deletion_worker;
 """).lstrip()+"\\connect claim2car\n"+textwrap.dedent(f"""
 CREATE EXTENSION IF NOT EXISTS postgis;
 GRANT USAGE, CREATE ON SCHEMA public TO faos_migrator;
 GRANT CONNECT, CREATE ON DATABASE claim2car TO faos_migrator;
 GRANT faos_writer TO faos_migrator;
 """).lstrip()
  write(root/"postgres-init.sql",postgres_init_sql)
  write(root/"seed-tenant.sql",textwrap.dedent(f"""
 INSERT INTO faos.organizations(tenant_id,name) VALUES ({lit(tenant)}::uuid,'Claim2Car synthetic staging tenant') ON CONFLICT(tenant_id) DO NOTHING;
 {actor_binding_sql}
 INSERT INTO faos.tenant_login_bindings(role_oid,role_name,tenant_id,enabled,actor_id,actor_role)
 SELECT oid,rolname,{lit(tenant)}::uuid,true,'system:consent-deletion-worker','supervisor'
 FROM pg_roles WHERE rolname='c2c_deletion_worker'
 ON CONFLICT(role_oid) DO UPDATE SET enabled=EXCLUDED.enabled,actor_id=EXCLUDED.actor_id,actor_role=EXCLUDED.actor_role
 WHERE faos.tenant_login_bindings.role_name=EXCLUDED.role_name AND faos.tenant_login_bindings.tenant_id=EXCLUDED.tenant_id;
 DO $seed$ BEGIN IF NOT EXISTS(SELECT 1 FROM faos.tenant_login_bindings WHERE role_name='c2c_deletion_worker' AND tenant_id={lit(tenant)}::uuid AND enabled AND actor_id='system:consent-deletion-worker' AND actor_role='supervisor') THEN RAISE EXCEPTION 'DELETION_WORKER_ROLE_BINDING_CONFLICT'; END IF; END $seed$;
 """).lstrip())
  env={"PG_ADMIN_PASSWORD":admin,"PG_MIGRATOR_PASSWORD":mig,"APP_DATABASE_URL":dsn_by_role[actor_roles["operator"]],"MIGRATION_DATABASE_URL":dsn("faos_migrator",mig),"C2C_INTERNAL_SERVICE_TOKEN":service,"C2C_VIN_HMAC_PEPPER":pepper,"C2C_STAGING_TENANT_ID":tenant,"C2C_INCIDENT_DOCUMENTS_ENABLED":"true","C2C_DOCUMENT_ENCRYPTION_KEY":document_key,"C2C_DOCUMENT_ENCRYPTION_KEY_ID":document_key_id,"C2C_DOCUMENT_ENCRYPTION_KEYS_JSON":document_keys_json,"C2C_OCR_SERVICE_URL":"http://claim2car-ocr:8081","C2C_OCR_SERVICE_TOKEN":ocr_token,"SQUARE_ENVIRONMENT":"","SQUARE_SANDBOX_ACCESS_TOKEN":"","SQUARE_SANDBOX_LOCATION_ID":"","SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY":"","SQUARE_SANDBOX_WEBHOOK_URL":""}
  write(root/"runtime.env","\n".join("export "+k+"="+shlex.quote(v) for k,v in env.items())+"\n")
  worker_env={"C2C_DELETION_WORKER_DATABASE_URL":dsn("c2c_deletion_worker",worker),"C2C_DELETION_WORKER_TENANT_ID":tenant,"C2C_ARTIFACT_STORAGE_ROOT":"/var/lib/claim2car/evidence","C2C_DELETION_WORKER_POLL_SECONDS":"15","C2C_DELETION_WORKER_BATCH_SIZE":"25","C2C_DELETION_WORKER_LEASE_SECONDS":"300"}
  write(root/"deletion-worker.env","\n".join("export "+k+"="+shlex.quote(v) for k,v in worker_env.items())+"\n")
  write(root/"operator-tokens.txt","SYNTHETIC STAGING ONLY. Expiry: 180 days.\n"+"\n".join(tokens)+"\n")
  print("Generated secret files (0600) under",root,"; tenant",tenant)
 finally:
  lock.unlink(missing_ok=True)
if __name__=="__main__": main()
