import pytest
from pydantic import SecretStr

from core.config.catalog import CatalogEntry, load_catalog
from core.llm.credentials import ModelCredentials, validate_credentials
from core.llm.errors import InvalidCredentialsError

pytestmark = pytest.mark.unit

CAT = load_catalog()
OPENAI = next(m for m in CAT.models if m.provider == "openai")
AZURE = next(m for m in CAT.models if m.provider == "azure")
BEDROCK = next(m for m in CAT.models if m.provider == "bedrock")
KEY = "k" * 24


def creds(**over: object) -> ModelCredentials:
    return ModelCredentials(**({"api_key": SecretStr(KEY)} | over))  # type: ignore[arg-type]


def azure(**over: object) -> ModelCredentials:
    base = {
        "api_base": "https://acme.openai.azure.com",
        "api_version": "2024-08-01-preview",
        "deployment": "my-gpt",
    }
    return creds(**(base | over))


def test_a_plain_key_is_valid_for_a_key_only_entry() -> None:
    validate_credentials(OPENAI, creds())


def test_the_key_never_appears_in_repr_or_str() -> None:
    c = creds(api_key=SecretStr("sk-very-secret-value"))
    assert "sk-very-secret-value" not in repr(c) + str(c)


@pytest.mark.parametrize(
    "key", ["", "short", "has space in it 12345", "line\nbreak123456", "x" * 5000]
)
def test_bad_keys_are_rejected_without_echoing_them(key: str) -> None:
    with pytest.raises(InvalidCredentialsError) as err:
        validate_credentials(OPENAI, creds(api_key=SecretStr(key)))
    assert key.strip() == "" or key not in str(err.value)


def test_extra_and_missing_fields_are_rejected() -> None:
    with pytest.raises(InvalidCredentialsError, match="not allowed"):
        validate_credentials(OPENAI, creds(api_base="https://x.openai.azure.com"))
    with pytest.raises(InvalidCredentialsError, match="missing"):
        validate_credentials(AZURE, creds())


def test_azure_happy_path() -> None:
    validate_credentials(AZURE, azure())


@pytest.mark.parametrize(
    "base",
    [
        "http://acme.openai.azure.com",  # not https
        "https://openai.azure.com",  # no resource name
        "https://evil.example.com",  # wrong host
        "https://acme.openai.azure.com.evil.com",  # suffix trick
        "https://acme.openai.azure.com@evil.com",  # userinfo trick
        "https://user:pw@acme.openai.azure.com",  # credentials in the URL
        "https://acme.openai.azure.com:8443",  # odd port
        "https://acme.openai.azure.com/path?x=1",  # path and query
        "https://169.254.169.254",  # metadata service
        "https://localhost",
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_azure_base_url_must_be_a_plain_azure_https_host(base: str) -> None:
    with pytest.raises(InvalidCredentialsError, match="api_base"):
        validate_credentials(AZURE, azure(api_base=base))


@pytest.mark.parametrize("name", ["", "-lead", "has space", "a/b", "x" * 65, "q;drop"])
def test_deployment_names_are_restricted(name: str) -> None:
    with pytest.raises(InvalidCredentialsError):
        validate_credentials(AZURE, azure(deployment=name))


@pytest.mark.parametrize("version", ["latest", "2024", "2024-08-01; x", "v1"])
def test_azure_api_version_shape(version: str) -> None:
    with pytest.raises(InvalidCredentialsError, match="api_version"):
        validate_credentials(AZURE, azure(api_version=version))


@pytest.mark.parametrize("region", ["us-east-1", "eu-west-2", "ap-southeast-1"])
def test_bedrock_accepts_real_region_shapes(region: str) -> None:
    validate_credentials(BEDROCK, creds(aws_region_name=region))


@pytest.mark.parametrize("region", ["US-EAST-1", "us_east_1", "everywhere", "us-east-"])
def test_bedrock_rejects_odd_regions(region: str) -> None:
    with pytest.raises(InvalidCredentialsError, match="aws_region_name"):
        validate_credentials(BEDROCK, creds(aws_region_name=region))


def test_every_catalog_entry_is_satisfiable() -> None:
    samples = {
        "api_key": SecretStr(KEY),
        "api_base": "https://acme.openai.azure.com",
        "api_version": "2024-08-01",
        "deployment": "d1",
        "aws_region_name": "us-east-1",
    }
    for e in CAT.models:
        validate_credentials(e, ModelCredentials(**{f: samples[f] for f in e.fields}))  # type: ignore[arg-type]


def test_entry_type_is_exported() -> None:
    assert isinstance(OPENAI, CatalogEntry)
