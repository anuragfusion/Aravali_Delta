# Recorded page-reader replies

`arch-wholesale-appetite-guide.json` is a REAL recorded reply, not written by hand: the saved output of
`ops.read_documents_batch` (G2a shadow read, 2026-12-12, prompt `sections-v4`, alias
`bakeoff-claude-haiku-4-5`, reader_version `r6d755f13551a`) for document `01a259d7-5d2a-76cb-a6cd-06d272da2704`,
the Arch wholesale appetite guide (`tests/fixtures/samples/arch-wholesale-appetite-guide.pdf`). Key
`pages` holds `save_pair` per page. Tests replay it through a fake gateway; nothing in it is edited.

`qbe-consumer-goods-appetite-grid.json` is a REAL recorded reply too, not written by hand: page 1's `sections`
save, copied unedited from the same G2a shadow read (2026-12-12, prompt `sections-v4`, alias
`bakeoff-claude-haiku-4-5`, reader_version `r6d755f13551a`) for document `01a259d9-6247-7581-b3c5-51d5818165e7`,
the QBE consumer-goods appetite grid (`tests/fixtures/samples/qbe-consumer-goods-appetite-grid.pdf`). Only the
document's metadata and page 1's sections reply are kept (the legend reply is not needed by its test).
