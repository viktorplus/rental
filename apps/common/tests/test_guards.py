"""Guards over the code of apps/: every rule a test can check, so that a mistake fails here and not on review."""

import ast
import importlib
import inspect
import io
import re
import socket
import sys
import textwrap
import tokenize
import uuid
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from babel.messages.catalog import Catalog
from babel.messages.extract import extract_from_dir
from babel.messages.mofile import read_mo
from babel.messages.pofile import read_po
from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.test import RequestFactory, SimpleTestCase
from django.urls import get_resolver, resolve
from drf_spectacular.generators import SchemaGenerator
from rest_framework.permissions import AllowAny
from rest_framework.settings import api_settings
from rest_framework.throttling import ScopedRateThrottle

from apps.common.models.soft_delete import UPDATED_AT
from apps.users.constants import LANDLORD_PERMISSION, TENANT_PERMISSION

APPS_DIR = Path(settings.BASE_DIR) / "apps"
SKIPPED_DIRS = {"tests", "migrations"}
# A deliberate exception to a rule carries its reason in the same line: "# guard: <reason>".
GUARD_MARK = re.compile(r"#\s*guard:\s*\S")
SETTINGS_FILE = Path(settings.BASE_DIR) / "config" / "settings.py"
# The unit a rule number counts, by a word of its constant's name: REVIEW_WINDOW_DAYS counts days.
UNITS = {
    "DAYS": "days?", "NIGHTS": "nights?", "MONTHS": "months?", "PHOTOS": "photos?", "MB": "MB",
    "LENGTH": "characters?|letters?|digits?", "GUESTS": "guests?", "ROOMS": "rooms?",
    "BOOKINGS": "bookings?|requests?", "ATTEMPTS": "attempts?", "MS": "ms|milliseconds?",
    "HOURS": "hours?|h", "MINUTES": "minutes?|min",
}
# A throttle rate of the settings ("10/min") counts the attempts from one address.
RATE_UNIT = "attempts?|requests?"
# An address of TEST-NET-1 (RFC 5737): no host answers there, so even without the block nothing is reached.
NETWORK_PROBE = ("192.0.2.1", 80)
NETWORK_PROBE_TIMEOUT = 0.5
# A name resolved on this computer without a DNS query: the probe itself sends nothing out.
DNS_PROBE = "localhost"
# The only address whose answer is about the database being down (503): the health check.
HEALTH_PATH = "/api/v1/health/"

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
    self.booking_repository) or a call of a class or a function whose name ends in "Repository" or "repository"
    (ListingRepository().update, get_repository().update); the fields are the 2nd positional argument.
    """
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "update"):
        return False
    owner = node.func.value
    if isinstance(owner, ast.Call):
        owner = owner.func
    owner_name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
    return isinstance(owner_name, str) and owner_name.lower().endswith("repository") and len(node.args) >= 2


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


def rule_numbers() -> list[tuple[str, int, str]]:
    """Return the name, the value and the unit of every rule number: an int of 2 or more in apps/<app>/constants.

    The unit comes from a word of the name (REVIEW_WINDOW_DAYS counts days, MAX_PHOTOS photos); a constant without
    such a word is not judged. The throttle rates of the settings ("10/min") count attempts.
    """
    numbers = []
    for package in sorted(APPS_DIR.glob("*/constants/__init__.py")):
        module = importlib.import_module(f"apps.{package.parent.parent.name}.constants")
        for name, value in vars(module).items():
            unit = next((UNITS[word] for word in name.split("_") if word in UNITS), None)
            if name.isupper() and type(value) is int and value >= 2 and unit:
                numbers.append((name, value, unit))
    rates = getattr(settings, "REST_FRAMEWORK", {}).get("DEFAULT_THROTTLE_RATES", {})
    numbers += [(f'DEFAULT_THROTTLE_RATES["{scope}"]', int(rate.split("/")[0]), RATE_UNIT)
                for scope, rate in rates.items()]
    return numbers


def number_pattern(value: int, unit: str) -> re.Pattern[str]:
    """Match the value N before its unit, up to two words apart ("N days", "N-day", "N login attempts").

    The ordinal of N + 1 with the unit matches too ("the (N + 1)th attempt"): the first one over the limit.
    """
    gap = r"(?:-|\s+)(?:\w+\s+){0,2}"
    return re.compile(rf"(?<![\w.]){value}{gap}(?:{unit})\b|(?<![\w.]){value + 1}(?:st|nd|rd|th){gap}(?:{unit})\b",
                      re.IGNORECASE)


def written_texts(text: str, every_string: bool) -> list[tuple[int, str]]:
    """Return the line and the text of every comment and docstring; with every_string, of every string literal."""
    texts = [(token.start[0], token.string) for token in tokenize.generate_tokens(io.StringIO(text).readline)
             if token.type == tokenize.COMMENT]
    tree = ast.parse(text)
    docstrings = {
        id(node.body[0].value) for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    texts += [(node.lineno, node.value) for node in ast.walk(tree)
              if isinstance(node, ast.Constant) and isinstance(node.value, str)
              and (every_string or id(node) in docstrings)]
    return texts


def literal_serializer_lengths(tree: ast.AST) -> list[int]:
    """Return the line of every max_length=<number> in a serializer: the limit belongs to the model field."""
    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.keyword) and node.arg == "max_length" and isinstance(node.value, ast.Constant)
    ]


def status_sets(tree: ast.AST) -> list[int]:
    """Return the line of every list, tuple or set literal of two or more BookingStatus members."""
    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.List | ast.Tuple | ast.Set)
        and sum(isinstance(item, ast.Attribute) and getattr(item.value, "id", None) == "BookingStatus"
                for item in node.elts) >= 2
    ]


def owner_comparisons(tree: ast.AST) -> list[int]:
    """Return the line of every comparison with an owner (owner, owner_id) outside Listing.is_owned_by()."""
    inside = {id(node) for function in ast.walk(tree)
              if isinstance(function, ast.FunctionDef) and function.name == "is_owned_by"
              for node in ast.walk(function)}

    def is_owner(node: ast.expr) -> bool:
        """An owner attribute, or a tuple, list or set with one."""
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            return any(is_owner(item) for item in node.elts)
        return isinstance(node, ast.Attribute) and node.attr in ("owner", "owner_id")

    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Compare) and id(node) not in inside
        and any(is_owner(operand) for operand in (node.left, *node.comparators))
    ]


def deletion_services() -> dict[tuple[str, str], str]:
    """Return the service method that deletes each model: (app label, model name) -> "Service.delete_<model name>".

    A service is a class of the package apps.<app>.services; its method delete_<model name> holds the rules of the
    deletion (ListingService.delete_listing deletes a Listing).
    """
    services = {}
    for config in apps.get_app_configs():
        if not config.name.startswith("apps."):
            continue
        try:
            package = importlib.import_module(f"{config.name}.services")
        except ModuleNotFoundError:
            continue
        for service in vars(package).values():
            if inspect.isclass(service) and service.__module__.startswith(config.name):
                services.update({(config.label, name.removeprefix("delete_")): f"{service.__name__}.{name}"
                                 for name in vars(service) if name.startswith("delete_")})
    return services


def deletes_through(method: Callable, service_method: str) -> bool:
    """Tell whether an admin delete method calls the service method (or delete_model) and never .delete() itself."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(method)))
    called = {node.func.attr for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    return "delete" not in called and bool(called & {service_method, "delete_model"})


def admin_header(model_admin: admin.ModelAdmin) -> tuple[str, int, str]:
    """Return the file, the line and the text of the class line of the admin: there a "# guard:" mark stands."""
    lines, start = inspect.getsourcelines(type(model_admin))
    offset = next(index for index, line in enumerate(lines) if line.lstrip().startswith("class "))
    path = Path(inspect.getsourcefile(type(model_admin))).relative_to(APPS_DIR)
    return str(path), start + offset, lines[offset]


# The methods that change data: an open address with one of them needs a throttle.
WRITE_METHODS = {"post", "put", "patch", "delete"}


def api_views() -> list[tuple[str, type, dict[str, str]]]:
    """Return the route, the DRF view class and its method -> action map (empty for an APIView) of every API route."""
    found = []

    def walk(patterns: list, prefix: str) -> None:
        """Go through the patterns and the included lists, keeping the route written so far."""
        for pattern in patterns:
            route = prefix + str(pattern.pattern)
            if hasattr(pattern, "url_patterns"):
                walk(pattern.url_patterns, route)
            elif hasattr(pattern.callback, "cls"):
                found.append((route, pattern.callback.cls, getattr(pattern.callback, "actions", None) or {}))

    walk(get_resolver().url_patterns, "")
    return found


def open_writes(view_class: type, actions: dict[str, str]) -> list[str]:
    """Return the write methods of the view that let anyone in: AllowAny or no permission class at all."""
    methods = actions or {method: None for method in WRITE_METHODS if hasattr(view_class, method)}
    found = []
    for method, action in methods.items():
        if method not in WRITE_METHODS:
            continue
        view = view_class()
        view.action = action
        permissions = view.get_permissions()
        if not permissions or any(isinstance(permission, AllowAny) for permission in permissions):
            found.append(method.upper())
    return found


# The values a text gets in: %(name)s and {name}. A translation must name the same ones.
PLACEHOLDER = re.compile(r"%\(\w+\)s|\{\w*\}")


def marked_texts() -> set[str]:
    """Return every text of apps/ marked for translation with _(), as the pybabel extract command finds them."""
    return {
        message for _file, _line, message, _comments, _context in extract_from_dir(
            APPS_DIR, directory_filter=lambda path: Path(path).name not in SKIPPED_DIRS)
    }


def read_catalogs(language: str) -> tuple[Catalog, Catalog]:
    """Return the catalog people edit (django.po) and the compiled one Django reads (django.mo)."""
    folder = Path(settings.BASE_DIR) / "locale" / language / "LC_MESSAGES"
    with (folder / "django.po").open("rb") as source, (folder / "django.mo").open("rb") as compiled:
        return read_po(source), read_mo(compiled)


def texts_formatted_at_import(tree: ast.AST) -> list[int]:
    """Return the line of every _("...") % ... outside a function: it runs on import, before any request."""
    inside = {id(node) for function in ast.walk(tree) if isinstance(function, ast.FunctionDef)
              for statement in function.body for node in ast.walk(statement)}
    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.left, ast.Call)
        and getattr(node.left.func, "id", None) == "_" and id(node) not in inside
    ]


def schema_operations() -> list[tuple[str, str, set[int], type]]:
    """Return (METHOD, path, answer codes, view class) of every operation of the OpenAPI schema."""
    schema = SchemaGenerator().get_schema(request=None, public=True)
    found = []
    for path, methods in schema["paths"].items():
        view_class = resolve(re.sub(r"\{\w+\}", str(uuid.UUID(int=1)), path)).func.cls
        found += [(method.upper(), path, {int(code) for code in operation["responses"]}, view_class)
                  for method, operation in methods.items()]
    return found


def view_location(view_class: type) -> str:
    """Return "file:line" of the class or function the view is written as (@api_view names its class after it)."""
    path = Path(sys.modules[view_class.__module__].__file__)
    lines = path.read_text(encoding="utf-8").splitlines()
    number = next(index for index, line in enumerate(lines, 1)
                  if re.match(rf"\s*(class|def) {view_class.__name__}\b", line))
    return f"{path.relative_to(APPS_DIR)}:{number}"


def needs_updated_at(names: set[str]) -> bool:
    """Tell whether a model that has all these fields also has updated_at: then the save must write it too."""
    for model in apps.get_models():
        fields = {field.name for field in model._meta.concrete_fields}
        if names <= fields and UPDATED_AT in fields:
            return True
    return False


class GuardTests(SimpleTestCase):
    """Rules over the code of apps/ (tests and migrations aside, unless a rule says otherwise)."""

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

    def test_rule_number_is_written_only_in_its_constant(self) -> None:
        """No rule number stands next to its unit in a comment, a docstring or a message: the text names the constant.

        Judged: comments and every string of the code of apps/, comments and docstrings of its tests, comments of
        config/settings.py for the throttle rates; a line with "# guard: <reason>" is skipped.
        """
        numbers = rule_numbers()
        rates = [number for number in numbers if number[2] == RATE_UNIT]
        files = [(path, path.read_text(encoding="utf-8"), numbers) for path in sorted(APPS_DIR.rglob("*.py"))
                 if "migrations" not in path.relative_to(APPS_DIR).parts]
        files.append((SETTINGS_FILE, SETTINGS_FILE.read_text(encoding="utf-8"), rates))
        written = []
        for path, text, judged in files:
            lines = text.splitlines()
            in_tests = "tests" in path.parts
            for number, piece in written_texts(text, every_string=not in_tests and path != SETTINGS_FILE):
                if GUARD_MARK.search(lines[number - 1]):
                    continue
                written += [f"{path.relative_to(APPS_DIR.parent)}:{number} {name}={value}: {match.group(0)!r}"
                            for name, value, unit in judged
                            if (match := number_pattern(value, unit).search(piece))]
        self.assertEqual(written, [])

    def test_status_set_is_defined_only_in_choices_or_constants(self) -> None:
        """A set of two or more booking statuses is written only in choices/ or constants/: the code uses its name."""
        written = [
            f"{path.relative_to(APPS_DIR)}:{number}"
            for path, text in code_files() if not {"choices", "constants"} & set(path.relative_to(APPS_DIR).parts)
            for number in status_sets(ast.parse(text))
            if not GUARD_MARK.search(text.splitlines()[number - 1])
        ]
        self.assertEqual(written, [])

    def test_role_permission_is_written_only_in_its_constant(self) -> None:
        """A role permission ("listings.add_listing") is a string only in users/constants: the code uses its name."""
        roles = {LANDLORD_PERMISSION, TENANT_PERMISSION}
        written = [
            f"{path.relative_to(APPS_DIR)}:{node.lineno}"
            for path, text in code_files() if path.relative_to(APPS_DIR).parts[:2] != ("users", "constants")
            for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Constant) and node.value in roles
        ]
        self.assertEqual(written, [])

    def test_owner_is_compared_only_by_is_owned_by(self) -> None:
        """A person is compared with the owner of a listing only by Listing.is_owned_by(): one definition."""
        written = [
            f"{path.relative_to(APPS_DIR)}:{number}"
            for path, text in code_files()
            for number in owner_comparisons(ast.parse(text))
            if not GUARD_MARK.search(text.splitlines()[number - 1])
        ]
        self.assertEqual(written, [])

    def test_admin_keeps_the_rules_of_the_service(self) -> None:
        """The admin of a model shows its GUARDED_FIELDS read-only and deletes it through its service or not at all.

        A saved record is changed in the admin; a model with a service method delete_<model> is deleted by the admin
        only through overridden delete_model() and delete_queryset() that call that method (or delete_model()) and never
        .delete() themselves, or the class line carries "# guard: <reason>".
        """
        request = RequestFactory().get("/")
        request.user = SimpleNamespace(is_active=True, is_staff=True, is_superuser=True, has_perm=lambda *args: True)
        services = deletion_services()
        broken = []
        for model, model_admin in admin.site._registry.items():
            if not model._meta.app_config.name.startswith("apps."):
                continue
            path, number, header = admin_header(model_admin)
            where = f"{path}:{number} {type(model_admin).__name__}"
            record = model()
            if model_admin.has_change_permission(request, record):
                shown = set(model_admin.get_readonly_fields(request, record))
                broken += [f"{where}: {field} is not read-only" for field in getattr(model, "GUARDED_FIELDS", ())
                           if field not in shown]
            service = services.get((model._meta.app_label, model._meta.model_name))
            if service and model_admin.has_delete_permission(request) and not GUARD_MARK.search(header):
                broken += [f"{where}: {name} deletes past {service}" for name in ("delete_model", "delete_queryset")
                           if getattr(type(model_admin), name) is getattr(admin.ModelAdmin, name)
                           or not deletes_through(getattr(type(model_admin), name), service.rpartition(".")[2])]
        self.assertEqual(broken, [])

    def test_open_address_that_writes_has_a_throttle(self) -> None:
        """An address that anyone may call with POST, PUT, PATCH or DELETE has a throttle class of its own.

        The general limit of every address (DEFAULT_THROTTLE_CLASSES) is too wide for guessing a password.
        "Anyone" is AllowAny or no permission class at all; the class line may carry "# guard: <reason>" instead.
        A ScopedRateThrottle needs a throttle_scope with a rate in DEFAULT_THROTTLE_RATES: without a scope DRF lets
        every request through.
        """
        bare = []
        for route, view_class, actions in api_views():
            methods = open_writes(view_class, actions)
            throttles = [throttle for throttle in view_class().get_throttles()
                         if type(throttle) not in api_settings.DEFAULT_THROTTLE_CLASSES]
            scope = getattr(view_class, "throttle_scope", None)
            scoped = any(isinstance(throttle, ScopedRateThrottle) for throttle in throttles)
            if not methods or (throttles and (not scoped or scope in api_settings.DEFAULT_THROTTLE_RATES)):
                continue
            lines, start = inspect.getsourcelines(view_class)
            header = next(line for line in lines if line.lstrip().startswith(("class ", "def ")))
            if not GUARD_MARK.search(header):
                path = Path(inspect.getsourcefile(view_class)).relative_to(APPS_DIR)
                problem = f" throttle_scope {scope!r} has no rate in DEFAULT_THROTTLE_RATES" if throttles else ""
                bare.append(f"{path}:{start + lines.index(header)} {route} {'/'.join(sorted(methods))}{problem}")
        self.assertEqual(bare, [])

    def test_every_operation_describes_its_errors(self) -> None:
        """Each operation of the schema describes a 4xx answer; one that reads a Bearer token describes 401.

        DRF checks the Authorization header of a view with an authentication class before its permissions: a broken
        token is 401 on an open GET too. 503 (the database is down) is described only by health/.
        """
        self.maxDiff = None
        broken = []
        for method, path, codes, view_class in schema_operations():
            where = f"{view_location(view_class)} {method} {path}"
            if not any(400 <= code < 500 for code in codes):
                broken.append(f"{where}: no 4xx answer")
            if view_class().get_authenticators() and 401 not in codes:
                broken.append(f"{where}: reads a Bearer token, no 401")
            if 503 in codes and path != HEALTH_PATH:
                broken.append(f"{where}: 503 belongs to health/")
        self.assertEqual(broken, [])

    def test_serializer_length_comes_from_the_model(self) -> None:
        """No serializer field of apps/ has max_length=<number>: it takes the limit of its model field."""
        literal = [
            f"{path.relative_to(APPS_DIR)}:{number}"
            for path, text in code_files() if "serializers" in path.relative_to(APPS_DIR).parts
            for number in literal_serializer_lengths(ast.parse(text))
            if not GUARD_MARK.search(text.splitlines()[number - 1])
        ]
        self.assertEqual(literal, [])

    def test_every_text_has_its_translations(self) -> None:
        """Every text marked with _() has a translation with the same placeholders into each language but English.

        The compiled catalog holds exactly the texts of the edited one: a forgotten "pybabel compile" fails here.
        """
        texts = marked_texts()
        for language, _name in settings.LANGUAGES:
            if language == settings.LANGUAGE_CODE:
                continue
            with self.subTest(language=language):
                source, compiled = read_catalogs(language)
                translated = {message.id: message.string for message in source
                              if message.id and message.string and not message.fuzzy}
                self.assertEqual(sorted(texts - set(translated)), [], "texts without a translation")
                self.assertEqual(sorted(set(translated) - texts), [], "translations of texts that are gone")
                self.assertEqual([text for text in sorted(texts) if set(PLACEHOLDER.findall(text))
                                  != set(PLACEHOLDER.findall(translated[text]))], [], "other placeholders")
                self.assertEqual({message.id: message.string for message in compiled if message.id}, translated,
                                 "django.mo is not compiled from django.po")

    def test_translated_text_is_not_formatted_at_import(self) -> None:
        """No _("...") % ... outside a function: the text would keep the language of the import for every request."""
        written = [
            f"{path.relative_to(APPS_DIR)}:{number}"
            for path, text in code_files() for number in texts_formatted_at_import(ast.parse(text))
        ]
        self.assertEqual(written, [])

    def test_tests_do_not_open_network_connections(self) -> None:
        """A test that opens a network connection fails with an error instead: outside services get a fake in tests.

        The error is not an OSError, so code that survives a network failure does not swallow it.
        """
        with self.assertRaisesMessage(RuntimeError, "Tests do not open network connections"):
            socket.create_connection(NETWORK_PROBE, timeout=NETWORK_PROBE_TIMEOUT)

    def test_tests_resolve_no_names_and_have_no_outside_services(self) -> None:
        """A name lookup (DNS) fails like a connection, the geocoder and Gemini are off whatever .env says.

        A callback after the commit swallows the error of a blocked connection (on_commit with robust=True), but the
        DNS query would already have left the computer: the empty NOMINATIM_USER_AGENT sends nothing at all, and only
        a test that sets it with override_settings and a fake geocoder turns it on.
        """
        with self.assertRaisesMessage(RuntimeError, "Tests do not open network connections"):
            socket.getaddrinfo(DNS_PROBE, NETWORK_PROBE[1])
        self.assertEqual((settings.NOMINATIM_USER_AGENT, settings.GEMINI_API_KEY), ("", ""))
