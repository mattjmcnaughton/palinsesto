"""Which builds may run on a schema: the expand chain and the readiness rule."""

import pytest
from alembic.script import ScriptDirectory

from palinsesto.schema import accepts, compatible_revisions

# revision: (parent, expand)
CHAIN = {
    "0001": (None, False),
    "0002": ("0001", True),
    "0003": ("0002", True),
    "0004": ("0003", False),
    "0005": ("0004", True),
}


@pytest.fixture
def script(tmp_path):
    (tmp_path / "versions").mkdir()
    for revision, (parent, expand) in CHAIN.items():
        (tmp_path / "versions" / f"{revision}_step.py").write_text(
            f"revision = {revision!r}\ndown_revision = {parent!r}\n"
            f"branch_labels = None\ndepends_on = None\nexpand = {expand}\n"
        )
    return ScriptDirectory(str(tmp_path))


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        ("0003", ["0003", "0002", "0001"]),  # two expand steps reach back to 0001
        ("0004", ["0004"]),  # a contract step admits only its own build
        ("0005", ["0005", "0004"]),  # the walk stops at the contract step
        ("0001", ["0001"]),
    ],
)
def test_compatible_revisions_walk_back_while_expand_only(script, head, expected):
    assert compatible_revisions(script, head) == expected


@pytest.mark.parametrize(
    ("code", "database", "comment", "ready"),
    [
        ("0015", "0015", None, True),  # exact match needs no comment
        ("0015", "0016", "0016 0015 0013", True),  # ahead by expand-only
        ("0015", "0016", "0016", False),  # ahead by a contract migration
        ("0015", "0016", None, False),  # unknown revision, nothing recorded
        ("0015", "0013", "0013 0012", False),  # behind the code
        ("0015", "0017", "0016 0015", False),  # stale comment from 0016
        ("0015", None, None, False),  # never migrated
    ],
)
def test_readiness_accepts_only_its_revision_or_an_expand_ahead_database(
    code, database, comment, ready
):
    assert accepts(code, database, comment) is ready
