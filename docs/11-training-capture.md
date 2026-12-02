# Training capture

The purpose is a future retriever fine-tune and a distilled answer model.
Capture is cheap; collecting it wrongly is expensive and, in a multi-tenant
system, is a data incident.

## Two gates

**Gate 1 — tenant data never trains a shared model.**
The leakage is in the weights, not in a filter applied afterwards. Only
interactions where `scope = 'global_only'` — no tenant chunk retrieved, no SOP
applied — are trainable for a shared model. A per-tenant adapter trained on
one tenant's data and served only to that tenant is a separate, later
decision with its own contract.

**Gate 2 — never train on unconfirmed own output.**
An answer is trainable only when confirmed from outside the model: an explicit
thumbs-up, a submission that was actually placed with the recommended carrier,
or a human review. Training on unconfirmed output compounds our own errors.

## Three sets

| Set | Rows | Use |
|---|---|---|
| Retrieval | question, filters, chunk ids, which were cited | Retriever fine-tune, hard negatives from retrieved-but-uncited |
| Answer | question, context, answer, confirmation | Distillation |
| Resolution | conflicting chunks, verdict, reason | Evaluating the pure resolver |

Store captured rows with the trace id, the corpus epoch and the gate
decisions, so a later export can be re-filtered without re-deriving anything.

Export is explicit and audited. It is never a background job.
