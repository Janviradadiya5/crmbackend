"""
Migration chain tests — verifies every Alembic file is valid and the
revision chain has no gaps. Pure file-system tests, no DB needed.
"""
import os
import ast
import re
import pytest

MIGRATION_DIR = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions")


def _get_files():
    return sorted(f for f in os.listdir(MIGRATION_DIR) if f.endswith(".py") and not f.startswith("__"))


def _revision(src):
    m = re.search(r"^revision\s*=\s*['\"]([^'\"]+)['\"]", src, re.MULTILINE)
    return m.group(1) if m else None


def _down_revision(src):
    m = re.search(r"^down_revision\s*=\s*(?:['\"]([^'\"]*)['\"]|None)", src, re.MULTILINE)
    return m.group(1) if m else None


def test_all_migrations_valid_python():
    errors = []
    for fname in _get_files():
        src = open(os.path.join(MIGRATION_DIR, fname), encoding="utf-8").read()
        try:
            ast.parse(src)
        except SyntaxError as e:
            errors.append(f"{fname}: {e}")
    assert not errors, "\n".join(errors)


def test_all_migrations_have_upgrade_downgrade():
    missing = []
    for fname in _get_files():
        src = open(os.path.join(MIGRATION_DIR, fname), encoding="utf-8").read()
        if not re.search(r"^def upgrade\s*\(", src, re.MULTILINE):
            missing.append(f"{fname}: missing upgrade()")
        if not re.search(r"^def downgrade\s*\(", src, re.MULTILINE):
            missing.append(f"{fname}: missing downgrade()")
    assert not missing, "\n".join(missing)


def test_migration_chain_no_gaps():
    revisions = {}
    down_revisions = {}
    for fname in _get_files():
        src = open(os.path.join(MIGRATION_DIR, fname), encoding="utf-8").read()
        rev = _revision(src)
        if rev:
            revisions[rev] = fname
            down_revisions[rev] = _down_revision(src)
    gaps = [
        f"'{r}' has down_revision='{dr}' not in set"
        for r, dr in down_revisions.items()
        if dr is not None and dr not in revisions
    ]
    assert not gaps, "\n".join(gaps)


def test_exactly_one_root_migration():
    roots = []
    for fname in _get_files():
        src = open(os.path.join(MIGRATION_DIR, fname), encoding="utf-8").read()
        if "down_revision" in src and _down_revision(src) is None:
            roots.append(fname)
    assert len(roots) == 1, f"Expected 1 root, found {len(roots)}: {roots}"
