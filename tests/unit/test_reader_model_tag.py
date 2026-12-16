"""The reader version names the MODEL, not only the alias (ADR 0051 addendum, owner 2026-12-14).

`extract` is a stable alias (tenant keys and the BYO catalog hang on its name), so swapping the model
behind it used to leave reader_version unchanged and put two models' rows under one version. The tag
closes that: it is hashed into the version, the proxy config may not drift from it, and no live call
site may leave it out. Fictitious words only.
"""

import ast
from pathlib import Path

import pytest
import yaml

from core.chunking import legend_schema, sections_schema
from core.config.settings import Settings
from core.enrichment.read_document import ReadConfig, version_for
from core.enrichment.reader_version import reader_version
from core.enrichment.sections_rows import Context
from core.models.context import CallScope

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCOPE = CallScope("GLOBAL", "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
CTX = Context(carrier="carrier-A", lobs=())


def cfg(tag: str = "") -> ReadConfig:
    return ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX, model_tag=tag)


def test_the_version_changes_when_the_model_tag_changes() -> None:
    assert version_for(cfg("model-a")) != version_for(cfg("model-b"))
    assert version_for(cfg("model-a")) == version_for(cfg("model-a"))


def test_an_empty_tag_keeps_the_version_a_stored_reply_already_has() -> None:
    """Replies stored before the tag existed stay addressable by a config that names no tag."""
    system = sections_schema.PROMPTS[cfg().sections_version] + "\0" + legend_schema.SYSTEM
    assert version_for(cfg("")) == reader_version(system, "alias-1")


def _norm(text: str) -> str:
    return text.lower().replace(".", "-").replace("_", "-")


def test_the_proxy_config_serves_the_model_the_tag_names() -> None:
    """Changing the model behind `extract` without the tag (or the tag alone) fails the build."""
    tag = Settings.model_fields["reader_model_tag"].default
    assert tag, "the live reader needs a model tag"
    models = yaml.safe_load((ROOT / "ops" / "litellm" / "config.yaml").read_text())["model_list"]
    served = [m["litellm_params"]["model"] for m in models if m["model_name"] == "extract"]
    assert len(served) == 1
    assert _norm(tag) in _norm(served[0])


def _read_config_calls() -> list[tuple[str, int, bool]]:
    found = []
    for folder in ("core", "ops"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ReadConfig":
                    named = any(k.arg == "model_tag" for k in node.keywords)
                    found.append((str(path.relative_to(ROOT)), node.lineno, named))
    return found


def test_the_guard_reads_every_live_call_site() -> None:
    """A guard that finds nothing passes everything: the three known call sites must be found.
    `ops/reread_pages.py` builds its config through `core.reader_run.read_config_for` (one of them)."""
    files = {f for f, _, _ in _read_config_calls()}
    assert {"core/reader_run.py", "ops/read_document.py", "ops/read_documents_batch.py"} <= files
    reread = (ROOT / "ops" / "reread_pages.py").read_text(encoding="utf-8")
    assert "read_config_for(" in reread and "ops/reread_pages.py" not in files


def test_no_live_call_site_leaves_the_model_tag_out() -> None:
    missing = [(f, n) for f, n, named in _read_config_calls() if not named]
    assert missing == [], f"ReadConfig without model_tag: {missing}"
