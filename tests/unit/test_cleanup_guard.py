"""The dev duplicate cleanup retires chunks without two crawls, so it must be impossible to run against
anything but dev: in code, not in a comment, and `--dry-run` is no substitute (owner ruling 2026-12-07)."""

import pytest

from ops.cleanup_dev_duplicates import Refused, refuse_unless_dev

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("env", "host", "db"),
    [
        (
            None,
            "localhost",
            "aravali",
        ),  # ARAVALI_ENV unset: the settings default of "dev" is not proof
        ("prod", "localhost", "aravali"),
        ("DEV", "localhost", "aravali"),  # exact, not a guess
        ("dev", "db.prod.example", "aravali"),  # a remote host is not dev
        ("dev", "localhost", "aravali_prod"),
        ("dev", "localhost", "aravali_test_x"),  # a test database is not dev either
        ("dev", "localhost", "postgres"),
    ],
)
def test_anything_but_dev_is_refused(env: str | None, host: str, db: str) -> None:
    with pytest.raises(Refused):
        refuse_unless_dev(env, host, db)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "postgres"])
@pytest.mark.parametrize("db", ["aravali", "aravali_dev"])
def test_dev_on_a_local_dev_database_is_allowed(host: str, db: str) -> None:
    refuse_unless_dev("dev", host, db)
