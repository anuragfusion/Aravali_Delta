"""App-side UUIDv7. Postgres 16 has no uuidv7(), so no column may default to one."""

from uuid import UUID

import uuid_utils


def uuid7() -> UUID:
    return UUID(str(uuid_utils.uuid7()))
