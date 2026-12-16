"""Access requests: emails left on the signed-out page by people not yet let in.

Not a User and outside every Workspace: a request admits no one. Admission is
still the sign-in allowlist and an operator-provisioned identity.
"""

from sqlalchemy import Column, String

from palinsesto.models.accounts import created_at, table

access_requests = table(
    "access_request",
    # Lowercased by the API; one row per address.
    Column("email", String(320), nullable=False, unique=True),
    created_at(),
)
