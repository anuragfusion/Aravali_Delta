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

## The dev store: LocalStack 3.8, pinned (decided by the owner)
docs/13-isolation.md needs a stand-in for BOTH S3 and KMS; LocalStack provides both in one service, so
there is one dependency and one config path. MinIO is out: its community images were discontinued and
its repository archived (a candidate tag returned "no such manifest"). docs/12-infrastructure.md and
ADR 0009 still say MinIO; this ADR supersedes them for the object store.

Verified, not assumed: `localstack/localstack:3.8` exists, starts WITHOUT an auth token, creates the
bucket from `ops/localstack/init-s3.sh`, reports S3 and KMS available, and the adapter's real-endpoint
test passes against it. The risk is that LocalStack's community edition was itself archived in March 2026
and current images need an account token: 3.8 gets no fixes, and the day it stops running the stand-in has
to change. The adapter is endpoint-driven (`S3_ENDPOINT_URL`), so that change is configuration, not code.
The KMS stub itself (Phase G) is not built.

A crawler must check the response's Content-Length BEFORE it downloads, which is a different check
from `size()` and is not built.

## Order inside a run
1. A short read session, under the run's own scope: run input, source, reference data, what the ledger
   already holds. 2. No session open: read the bytes, parse (in a thread), chunk, enrich (the only model
   calls). 3. One transaction: the delta engine applies the result.
