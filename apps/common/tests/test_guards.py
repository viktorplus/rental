"""Guards over the code of apps/: a model rule is skipped only with a written reason, updated_at is never forgotten."""

import ast
import importlib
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

type FieldConstant = str | tuple[str, ...]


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


def field_constants(tree: ast.Module) -> dict[str, FieldConstant]:
    """Return the module-level names bound to a string or to a list or tuple of strings, and UPDATED_AT.

    A name counts when the module assigns it (with an annotation or without one) or imports it from another
    module of apps/.
    """
    names: dict[str, FieldConstant] = {"UPDATED_AT": UPDATED_AT}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith("apps."):
            module = importlib.import_module(node.module)
            for alias in node.names:
                value = getattr(module, alias.name, None)
                if isinstance(value, list | tuple) and all(isinstance(item, str) for item in value):
                    value = tuple(value)
                if isinstance(value, str | tuple):
                    names[alias.asname or alias.name] = value
        elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            value = constant_value(node.value, names)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if value is not None:
                names.update({target.id: value for target in targets if isinstance(target, ast.Name)})
    return names


def constant_value(node: ast.expr, constants: dict[str, FieldConstant]) -> FieldConstant | None:
    """Return the string or the tuple of strings a value stands for, or None when the code does not tell it.

    Read: a string; a list or a tuple of known items, where *NAME of a known list adds all its fields; a known name
    (FIELDS = OTHER); a sum of two known values of one kind (A + ("x",), A + [...], "a" + "b").
    Not read, so a field list made this way is not judged: calls (list(A), tuple(...)), comprehensions, attributes
    (Model.FIELDS, self.fields), subscripts and slices, other operators, names bound inside a class or a function,
    names imported from outside apps/ or by a relative import.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.List | ast.Tuple):
        items = [item_names(item, constants) for item in node.elts]
        return None if None in items else tuple(name for names in items for name in names)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = constant_value(node.left, constants), constant_value(node.right, constants)
        if left is not None and type(left) is type(right):
            return left + right
    return None


def item_names(item: ast.expr, constants: dict[str, FieldConstant]) -> tuple[str, ...] | None:
    """Return the field names an item of a field list stands for (all of a known list for *NAME), or None."""
    value = constant_value(item.value if isinstance(item, ast.Starred) else item, constants)
    if isinstance(item, ast.Starred):
        return value if isinstance(value, tuple) else None
    return (value,) if isinstance(value, str) else None


def field_names(node: ast.expr, constants: dict[str, FieldConstant]) -> set[str] | None:
    """Return the field names of a list, a tuple or a constant of them, or None when the code does not tell them.

    A starred item of an unknown list (*data) adds names known only at run time: it is left out, the other items
    still count. A starred item of a known list (*BASE) adds its fields.
    """
    if isinstance(node, ast.List | ast.Tuple):
        items = [item_names(item, constants) for item in node.elts]
        unknown = [item for item, names in zip(node.elts, items, strict=True) if names is None]
        if not all(isinstance(item, ast.Starred) for item in unknown):
            return None
        return {name for names in items if names is not None for name in names}
    value = constant_value(node, constants)
    return set(value) if isinstance(value, tuple) else None


def is_repository_update(node: ast.AST) -> bool:
    """Tell whether the node is a call <...>.<name>.update(record, fields) of a repository.

    A repository is any attribute or variable whose name ends in "repository" (repository, listing_repository,
    self.booking_repository) or a call of a class whose name ends in "Repository" (ListingRepository().update);
    the fields are the 2nd positional argument.
    """
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "update"):
        return False
    owner, suffix = node.func.value, "repository"
    if isinstance(owner, ast.Call):
        owner, suffix = owner.func, "Repository"
    owner_name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
    return isinstance(owner_name, str) and owner_name.endswith(suffix) and len(node.args) >= 2


def saved_field_lists(tree: ast.Module) -> list[tuple[int, set[str], bool]]:
    """Return the line, the field names and "of a repository" for every list of fields to save the code names.

    Two places hold such a list: update_fields=... of a call and the second argument of update(record, fields) of a
    repository (is_repository_update). Every model of apps/ has updated_at from BaseModel, so a repository always
    saves a model with updated_at. A list whose names the code does not tell is left out.
    """
    constants = field_constants(tree)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "update_fields":
            value, of_repository = node.value, False
        elif is_repository_update(node):
            value, of_repository = node.args[1], True
        else:
            continue
        names = field_names(value, constants)
        if names is not None:
            found.append((value.lineno, names, of_repository))
    return found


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
        """Every update_fields and repository.update field list of a model with updated_at contains "updated_at"."""
        missing = [
            f"{path.relative_to(APPS_DIR)}:{number} {sorted(names)}"
            for path, text in code_files()
            for number, names, of_repository in saved_field_lists(ast.parse(text))
            if UPDATED_AT not in names and (of_repository or needs_updated_at(names))
        ]
        self.assertEqual(missing, [])
