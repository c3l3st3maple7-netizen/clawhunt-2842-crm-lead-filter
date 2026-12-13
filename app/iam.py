"""IAM seam.

S2-IAM is a separate work order. Until it lands, the caller's identity arrives in two
headers (``X-Org-Id``, ``X-User-Id``) and nothing else is trusted: the org in the header is
the only org the query may read. Replacing this module with the real IAM client is the only
change the list endpoint needs, because everything downstream receives a ``Principal``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.errors import ApiError


@dataclass(frozen=True)
class Principal:
    org_id: uuid.UUID
    user_id: uuid.UUID


def parse_principal(org_header: str | None, user_header: str | None) -> Principal:
    if not org_header or not user_header:
        raise ApiError(401, "unauthenticated", "X-Org-Id and X-User-Id are required; IAM is a stub in this build")
    try:
        org_id = uuid.UUID(org_header.strip())
        user_id = uuid.UUID(user_header.strip())
    except (ValueError, AttributeError) as exc:
        raise ApiError(422, "invalid_identity", "X-Org-Id and X-User-Id must be UUIDs") from exc
    return Principal(org_id=org_id, user_id=user_id)
