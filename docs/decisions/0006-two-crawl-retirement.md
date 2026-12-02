# 0006 — Chunks retire after two crawls, never one

**Status:** accepted

A single bad fetch — a login wall, a CDN error page, a parser regression —
looks exactly like a carrier deleting a section. One crawl is not evidence.

A chunk retires only when absent from two consecutive successful crawls. A run
proposing to retire more than 30% of a source halts and changes nothing.

Cost: a genuinely removed section stays live for one extra crawl cycle.
Accepted — serving slightly stale appetite is recoverable; emptying a carrier
because a page 302'd to a login form is not.

The exception is an **explicit** withdrawal statement, which is an insert with
its own effective date and indexes immediately.

**Amended by 0010:** a *replacement* at a slot retires its predecessor in one crawl, but only if the replacement is live; a quarantined replacement retires nothing. Two crawls still govern *absence*. Uploaded sources are explicit revisions, not crawls.
