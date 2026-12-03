"""CLAUDE.md §5: no provider SDK and no model string outside core/llm and the gateway config."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
APP_DIRS = ["core", "api", "worker", "seeds"]
SDK_IMPORT = re.compile(
    r"^\s*(import|from)\s+(boto3|botocore|anthropic|openai|litellm|google\.generativeai)\b", re.M
)
MODEL_STRING = re.compile(
    r"(moonshot|kimi|nemotron|bedrock|ollama|bge-m3|claude|gpt-|gemini)", re.I
)


def app_files() -> list[Path]:
    return [p for d in APP_DIRS for p in (ROOT / d).rglob("*.py")]


STORAGE_ADAPTER = ROOT / "core" / "storage" / "s3.py"  # the one file allowed boto3 and botocore
CLOUD_SDKS = {"boto3", "botocore"}


def test_no_provider_sdk_is_imported_anywhere() -> None:
    offenders = []
    for p in app_files():
        for m in SDK_IMPORT.finditer(p.read_text()):
            if not (p == STORAGE_ADAPTER and m.group(2) in CLOUD_SDKS):
                offenders.append(str(p))
    assert offenders == []


def test_no_model_or_provider_name_in_application_code() -> None:
    """Model ids live in ops/litellm/config.yaml. Settings holds aliases, which name no model."""
    offenders = []
    for path in app_files():
        for no, line in enumerate(path.read_text().splitlines(), 1):
            if MODEL_STRING.search(line) and not line.lstrip().startswith(("#", '"""')):
                offenders.append(f"{path.relative_to(ROOT)}:{no}: {line.strip()}")
    assert offenders == [], "\n".join(offenders)
