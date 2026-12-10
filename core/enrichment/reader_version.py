"""Which reader read a page: the prompt and the model alias, as one short hash (owner plan 2026-12-10).

Two readings under different prompts or models are not the same quality, so a row records the version
that made it and a change is a new version, never an overwrite of the old rows' meaning. The hash
holds nothing readable: no model name, no prompt text. There is NO fallback model under one version
(a fallback would put two qualities of row under one name, and a hash or a supersede would mean
nothing): a failed call is a failed call.
"""

from hashlib import sha256


def reader_version(prompt: str, model_alias: str) -> str:
    return "r" + sha256(f"{prompt}\0{model_alias}".encode()).hexdigest()[:12]
