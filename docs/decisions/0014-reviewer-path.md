# 0014: The reviewer path

Status: accepted. Builds the human step that ADR 0012 (level-2 chunks) and invariant 8
(ontology edges) both require and that nothing could perform before.

## Decision
- **Chunks: the agency's own reviewer.** An agency user with `role = reviewer` and a `sub` in their
  token confirms or rejects that agency's quarantined level-2 chunks over
  `GET /v1/review/chunks` and `POST /v1/review/chunks/{id}/confirm|reject`. The name written to
  the audit log is the token's `sub`, never a request field. Only the chunk text of the caller's
  own tenant is ever returned.
- **Edges: FBSPL staff, by command only.** `python -m ops.review_edges list|curate|reject`, run as
  the service role. No HTTP route exists for edges and no agency token can reach them.
- **Four SECURITY DEFINER functions** (migration 0019) are the only code that sets
  `confirmed_by` or an edge's `curated`. Each returns a status text, writes an audit row, and a
  change to what is served bumps the epoch (`tenant` for chunks, `GLOBAL:*` for edges). The chunk
  functions check the caller's tenant with `app_tenant()` and fail closed with no context.
- Confirming a replacement retires its live predecessor and deletes its vectors in the same
  transaction, so the slot's unique index and the vector foreign key (0016) both hold.
- A chunk with no jurisdiction mode cannot be confirmed (`no_mode`): a live chunk needs one.
- A rejected edge or chunk is final. Re-reviewing needs a service-role reset by a human.

## Not in scope
"Propose for GLOBAL" (PLAN Phase H) and the review UI. The queue is an API, not a screen.

## Assumption to settle with the real token issuer
The claim names `sub` and `role = reviewer` are mine (the issuer is deferred). See `verify.md`.
The owner role gained row policies for the tables the functions touch: it is the migration role
and already owns them, and the application never connects as it.
