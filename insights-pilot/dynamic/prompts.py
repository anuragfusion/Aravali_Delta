"""Every prompt the dynamic reader sends lives in prompts/<name>.txt; code only fills it.

Placeholders are written {{name}} so JSON braces in a prompt stay as they are. A shared part used by several
prompts lives once in prompts/shared/ and is pulled in with {{include:shared/<name>}}. fill() refuses a missing
or an unknown placeholder, so a prompt and its caller can never drift apart silently. version() is a short hash
of the prompt with its shared parts expanded: it is stored with every reply, so a changed prompt, or a changed
shared part, is a new reader version and old replies are never mistaken for new ones."""

import hashlib
import pathlib
import re

DIR = pathlib.Path(__file__).parent / "prompts"
_SLOT = re.compile(r"\{\{([a-z_]+)\}\}")
_INC = re.compile(r"\{\{include:([a-z_/]+)\}\}")


def load(name: str, _seen: tuple = ()) -> str:
    if name in _seen:
        raise ValueError(f"prompt {name} includes itself: {' > '.join(_seen + (name,))}")
    text = (DIR / f"{name}.txt").read_text(encoding="utf-8")
    text = text[:-1] if text.endswith("\n") else text  # the file's final newline is not part of the prompt
    return _INC.sub(lambda m: load(m.group(1), _seen + (name,)), text)


def slots(name: str) -> set[str]:
    return set(_SLOT.findall(load(name)))


def fill(name: str, **values) -> str:
    text, need = load(name), slots(name)
    missing, unknown = need - values.keys(), values.keys() - need
    if missing or unknown:
        raise KeyError(f"prompt {name}: missing {sorted(missing)}, unknown {sorted(unknown)}")
    return _SLOT.sub(lambda m: str(values[m.group(1)]), text)


def version(name: str) -> str:
    return f"{name}-" + hashlib.sha256(load(name).encode("utf-8")).hexdigest()[:10]
