"""Which builds may run on the database's schema.

A migration sets ``expand = True`` when the build before it keeps working on
its schema: it only adds tables, nullable or defaulted columns, or wider
CHECKs. After each upgrade, downgrade or stamp, ``alembic/env.py`` writes the
compatible revisions as the comment on the ``alembic_version`` table, and
``/readyz`` is ready when its ``SCHEMA_REVISION`` is among them.
"""

from alembic.script import ScriptDirectory


def compatible_revisions(script: ScriptDirectory, head: str) -> list[str]:
    """``head``, then each parent while the migration above it is expand-only."""
    revisions = [head]
    step = script.get_revision(head)
    while (
        step is not None
        and getattr(step.module, "expand", False)
        and isinstance(step.down_revision, str)
    ):
        revisions.append(step.down_revision)
        step = script.get_revision(step.down_revision)
    return revisions


def accepts(
    code_revision: str, database_revision: str | None, comment: str | None
) -> bool:
    """True when a build at ``code_revision`` may serve this database.

    The comment counts only when it was written at the database's current
    revision, so a stale one never admits traffic.
    """
    if database_revision == code_revision:
        return True
    revisions = (comment or "").split()
    return (
        bool(revisions)
        and revisions[0] == database_revision
        and code_revision in revisions
    )
