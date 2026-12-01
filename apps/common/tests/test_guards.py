"""Guards over the code of apps/: a model rule is skipped only with a written reason, updated_at is never forgotten."""

import ast
import re
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase

from apps.common.models.soft_delete import UPDATED_AT

APPS_DIR = Path(settings.BASE_DIR) / "apps"
SKIPPED_DIRS = {"tests", "migrations"}
# A skipped model check must carry its reason in the same line: "# guard: <reason>".
GUARD_MARK = re.compile(r"#\s*guard:\s*\S")


def code_files() -> list[tuple[Path, str]]:
    """Return the path and the text of every Python file of apps/ without tests and migrations."""
    return [
        (path, path.read_text(encoding="utf-8")) for path in sorted(APPS_DIR.rglob("*.py"))
        if not SKIPPED_DIRS & set(path.relative_to(APPS_DIR).parts)
    ]


def skipped_constraint_checks(tree: ast.AST) -> list[int]:
    """Return the line of every validate_constraints=False passed to a call (comments and strings do not count)."""
    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.keyword) and node.arg == "validate_constraints"
        and isinstance(node.value, ast.Constant) and node.value.value is False
    ]


def string_constants(tree: ast.Module) -> dict[str, str]:
    """Return the module-level names bound to a string, and UPDATED_AT, which the code imports for updated_at."""
    names = {"UPDATED_AT": UPDATED_AT}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            names.update({target.id: node.value.value for target in node.targets if isinstance(target, ast.Name)})
    return names


def literal_update_fields(tree: ast.Module) -> list[tuple[int, set[str]]]:
    """Return the line and the field names of every update_fields=[...] or (...) written as a literal.

    An item is a string or a name of a string constant; a literal with any other item (or none) is left out:
    its field names are not known from the code.
    """
    constants = string_constants(tree)
    found = []
    for node in ast.walk(tree):
        literal = isinstance(node, ast.keyword) and isinstance(node.value, ast.List | ast.Tuple)
        if not (literal and node.arg == "update_fields"):
            continue
        names = [field_name(item, constants) for item in node.value.elts]
        if names and None not in names:
            found.append((node.value.lineno, set(names)))
    return found


def field_name(item: ast.expr, constants: dict[str, str]) -> str | None:
    """Return the field name an item of update_fields stands for, or None when the code does not tell it."""
    if isinstance(item, ast.Constant) and isinstance(item.value, str):
        return item.value
    if isinstance(item, ast.Name):
        return constants.get(item.id)
    return None


def needs_updated_at(names: set[str]) -> bool:
    """Tell whether a model that has all these fields also has updated_at: then the save must write it too."""
    for model in apps.get_models():
        fields = {field.name for field in model._meta.concrete_fields}
        if names <= fields and UPDATED_AT in fields:
            return True
    return False


class GuardTests(SimpleTestCase):
    """Two rules over the code of apps/ (tests and migrations aside)."""

    def test_skipped_constraint_check_has_a_reason(self) -> None:
        """Every validate_constraints=False carries "# guard: <reason>" in the same line."""
        bare = [
            f"{path.relative_to(APPS_DIR)}:{number}"
            for path, text in code_files()
            for number in skipped_constraint_checks(ast.parse(text))
            if not GUARD_MARK.search(text.splitlines()[number - 1])
        ]
        self.assertEqual(bare, [])

    def test_update_fields_of_a_model_with_updated_at_name_it(self) -> None:
        """Every literal update_fields of a model with updated_at contains "updated_at" (auto_now needs it)."""
        missing = [
            f"{path.relative_to(APPS_DIR)}:{number} {sorted(names)}"
            for path, text in code_files()
            for number, names in literal_update_fields(ast.parse(text))
            if UPDATED_AT not in names and needs_updated_at(names)
        ]
        self.assertEqual(missing, [])
