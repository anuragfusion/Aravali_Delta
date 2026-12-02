# 0005 — Resolution is code, not a prompt

**Status:** accepted

Resolution decides which of two contradictory statements wins, whether a gap
exists, and whether the agency is even appointed. An LLM doing this is
non-deterministic, unexplainable at audit time, and cannot be tested exactly.

`core/resolution/` is pure: chunks and tenant context in, verdict out. No IO,
no model call. It is the one part of the system measurable with no sampling
and no judge.

The cost is that every precedence rule must be written down. That is not a
cost; it is the requirement.
