# ADR 0031: who issues tokens, and the four roles (owner ruling, 2026-12-07)

Status: **accepted by the owner, 2026-12-07.** Docs only; the auth rewrite is part of G2 and comes tests first.
This closes the JWT blocker of ADR 0029 item 4 and the `verify.md` row on the issuer.

1. **The issuer is FBSPL's own auth service. Aravali is not an identity provider.** It only verifies:
   signature, `iss` (must equal the configured issuer, else reject), `aud` (`"aravali"`) and `exp`.
2. **Signing is asymmetric: RS256 or ES256, keys by JWKS.** Aravali never holds a signing key. A shared
   HMAC secret would let Aravali mint tokens, and Aravali would become the one place from which any
   tenant's token could be forged. Verify with the public key; never keep the private one. (The HS256 `jwt_secret` is gone, built 2026-12-07; `ops/dev_token.py` signs with a local dev keypair.)
3. **Claims:** `iss`, `aud = "aravali"`, `sub` (user id), `role` in `agency_user | agency_reviewer |
   fbspl_reviewer | service`, `tenant_id` (see 4), `business_unit_id` (optional, for `binding_rule`),
   `exp`, `iat`.
4. **Two hard rules, each rejected by the token check itself, not by application logic:**
   - `tenant_id` is REQUIRED for `agency_user` and `agency_reviewer`;
   - `tenant_id` is FORBIDDEN for `service` and `fbspl_reviewer`.
   The second is the real control: a service token that could carry a tenant could be scoped to one by
   mistake, and an agency token that could carry `fbspl_reviewer` could promote to GLOBAL. A claim
   `tenant_id = 'GLOBAL'` is always rejected (invariant 18).
5. **Two reviewer roles, as ADR 0029 item 4:** `agency_reviewer` confirms its own tenant's level-2
   content; `fbspl_reviewer` promotes to GLOBAL, settles legend and shape issues and releases halted runs.
   ADR 0014's `role = reviewer` is renamed `agency_reviewer` when this is built.
6. **Consequences for G2.** Service-role endpoints (documents, jobs, changes, tenant offboarding, the
   GLOBAL ingest trigger) accept only `service` or `fbspl_reviewer`, never an agency token; agency
   endpoints accept only the two agency roles. No role reaches the other side's routes.
7. **Cache token secret is separate** (`cache_token_secret`): it is not a JWT key and shares no rotation.

Open for G2 (to plan, not decided here): how `iss` and the JWKS URL are configured and cached, key
rotation and `kid` handling, clock skew allowance, and how a revoked key is refused.

## Built (G2a, 2026-12-07)

`api/auth/{claims,jwks,verify}.py`, `api/deps/auth.py`. Defaults chosen for the open items: key set cached
10 min, an unknown `kid` earns one refetch and never more than once a minute, keys already held are served
at most an hour while the issuer is down (a revoked key stays accepted that long: `verify.md`), clock skew
30 s, a key missing from the set after a refetch is a revoked key. HS256 and `none` are refused; symmetric
keys in a JWKS are ignored. New dependency: `pyjwt[crypto]` (adds `cryptography`); it replaces nothing.
