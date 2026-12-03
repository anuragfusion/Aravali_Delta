# 0021. The ingest job, where a run's bytes live, and the object-store adapter

## Decisions
**A run records where its document is.** `ingestion_runs.source_object_key TEXT NOT NULL` (migration
0020). The job payload stays a run id (docs/13), so the run row has to say where the input is. A fixed
key convention (`runs/{run_id}`) is enforced nowhere, and a parser bump re-ingests documents whose
bytes already sit at `documents.storage_key`; a convention would force copying each one under a new
name. A rebaseline run points `source_object_key` at that existing key. The column has no default and
no sentinel: a placeholder would sit in a constraint that says every run has bytes. The migration
deletes the existing rows explicitly (the noop probe's and the tests'; nothing references the table, so
nothing cascades and a referencing table would make it fail). Row security is FORCED on the table, so
the migration switches it off for the DELETE and on again in one transaction.

**Authority comes from the run's scope and the source's type, never from the document or a model.**
GLOBAL gives `carrier_published`; a tenant `email` source gives `carrier_to_agency` (quarantined until
a human confirms it). A tenant `upload` gets NO authority and the run is refused before a byte is read
(`error`, `unsupported_authority: upload`): it could be the agency's SOP (rank 100) or a carrier's
public PDF a producer added (rank 10), and "assign, then refuse" breaks the day the refusal changes.

**A refusal is recorded, not skipped.** Reason codes on the run: `unsupported_authority: <type>`,
`run_has_no_source`, `source_not_found`, `too_large`, `too_many_pages`, `no_chunks`. An unexpected
failure is recorded as `unexpected: <ExceptionClass>` and re-raised so the queue retries; document text
is never written to the run. A wrong queue or an unknown run raises `ScopeError` and records nothing
(the scope cannot be trusted).

**Limits:** 50 MB and 400 pages (settings). The byte limit is checked with `ObjectStore.size()` (an S3
HEAD) before the object is read. The page limit can only be checked after parsing.

**Versions:** a run is stamped with the parser version plus the chunker version
(`core/chunking/version.py`) and the normaliser version. Vision is off, because it would change what
the parser version means and re-hash the corpus; it waits for the GLOBAL review path.

**Object storage:** `core/storage/s3.py` is the one module that imports boto3, enforced by an
import-linter contract (verified to break when boto3 is imported elsewhere) and by the hygiene test.
Every key is stored under the tenant's own prefix, built in one function, and a key with `..`, an empty
segment or a leading `/`, or a tenant id that is not valid, is refused. The port gained `size()`.

## Object store by environment (decided by the owner)
**Dev: MinIO. Staging and production: the official AWS S3.** The adapter is the same code for both:
`S3_ENDPOINT_URL` set means a local S3-compatible store, unset means AWS.

- **Dev (MinIO).** MinIO's own registries are empty (`quay.io/minio/minio` has no tags, Docker Hub
  refuses the pull) and the project is archived. The only image found is Chainguard's, so compose pins it
  by DIGEST (`cgr.dev/chainguard/minio@sha256:0e37bf3b...`, MinIO `RELEASE.2026-11-23T00-10-37Z`, AGPLv3,
  dev only). It gets no upstream fixes. `make storage` starts it and creates the bucket through the
  adapter. The adapter test runs when it is up and skips when it is not, so `make test` never needs it.
  It replaces LocalStack, which I had tried first: it also ran, but its community edition was archived
  in March 2026 and it was dropped because the owner chose MinIO.
- **Staging and production (AWS S3).** Leave `S3_ENDPOINT_URL` unset: https, AWS's own addressing, and
  credentials from the task or instance role (no static keys). Outside `ENV=dev` an `http://` endpoint
  is refused at construction. The adapter NEVER creates a bucket against AWS (`ensure_bucket` raises):
  the bucket, its encryption, public-access block and policy belong to the infrastructure. S3 encrypts
  new objects at rest by default; a per-tenant KMS key is the Phase G KMS work and is not built.
- **KMS.** MinIO is not a KMS stand-in. docs/13-isolation.md still needs one; the KMS stub stays a
  Phase G item. docs/12-infrastructure.md and ADR 0009 say "MinIO and a KMS stub": this ADR keeps the
  MinIO half for dev and does not supply the stub.

A crawler must check the response's Content-Length BEFORE it downloads, which is a different check
from `size()` and is not built.

## Order inside a run
1. A short read session, under the run's own scope: run input, source, reference data, what the ledger
   already holds. 2. No session open: read the bytes, parse (in a thread), chunk, enrich (the only model
   calls). 3. One transaction: the delta engine applies the result.
