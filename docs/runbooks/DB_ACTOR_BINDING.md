# Database actor-login binding

Authority migration `0043_owner_destination_selection.sql` adds `actor_id` and `actor_role` to the private `faos.tenant_login_bindings` registry. Owner and reviewer destination routines use `session_user` plus the live role OID/name and tenant binding; they do not trust an actor name or role supplied as a function argument. A login without the new binding fails closed with `DATABASE_ACTOR_BINDING_REQUIRED`.

Before enabling destination-selection routes after applying migration 0043, a PostgreSQL administrator must bind each application login to the exact `ActorBinding` used by the API credential resolver. The `role_name` must match `database_role`; `tenant_id`, `actor_id`, and `actor_role` must match the trusted API-side record. Each database login must belong to only one actor binding. Do not grant app roles UPDATE or INSERT on `faos.tenant_login_bindings`.

Example, executed by a database administrator for an already-provisioned login (replace all values from the controlled credential inventory; do not place bearer tokens in SQL):

```sql
BEGIN;
UPDATE faos.tenant_login_bindings
SET actor_id = 'owner-actor-identifier',
    actor_role = 'owner'
WHERE role_name = 'tenant_owner_login'
  AND tenant_id = '00000000-0000-0000-0000-000000000000'::uuid
  AND enabled = true;
-- Require exactly one row to be updated; otherwise ROLLBACK and investigate.
COMMIT;
```

Use only the allowed roles `owner`, `operator`, `reviewer`, or `supervisor`. The API configuration must use a distinct `database_role` for each actor binding; token rotations may reuse the same complete binding. Do not infer actor IDs from role names or backfill them automatically. Validate that `faos.actor_id()` and `faos.actor_role()` return the intended binding under the actor login and the tenant transaction context before enabling the route. Until a provisioned database and credentials are available, this is a deployment prerequisite, not a completed deployment action.
