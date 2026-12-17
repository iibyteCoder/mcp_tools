"""Architecture and structural contracts for ``zentao_cli`` (AST, package aggregated).

Rulings encoded here
--------------------
* Layer direction follows the fix-plan §3 matrix: ``application`` never imports
  concrete ``adapters``/``bootstrap``; ``platform`` never imports ``application``;
  ``rendering`` never imports ``modules``; modules keep only the declared
  inter-module edges (``bugs -> catalog``, ``efforts -> tasks``,
  ``tasks -> catalog``); ``bootstrap`` is imported only by ``composition``.
* ``presentation/**`` never imports ``adapters`` or ``bootstrap``. **Ruling:** the
  single sanctioned ``composition`` runtime/wiring entry is
  ``zentao_cli.presentation.execution``; every other presentation module reaches
  the wired graph through it (``bug_commands`` uses ``application_scope`` and
  constructs no runtime itself).
* ``modules.*.adapters`` never imports its own module's service layer.
* The package-level dependency graph is acyclic (root modules are nodes;
  ``modules.<X>`` and ``workflows.<X>`` keep their second level; deeper modules
  collapse to the package); file-level cycles are also zero.
* W8d's structural decisions are locked: task scoping goes through
  ``CatalogQueryPort``; the Bug creation adapter reads ``capped`` from
  ``creation_policy``; ``workflows.daily`` only exports; the mutation commands
  are split by responsibility; ``ReplSkin`` lives in ``presentation``; and the
  public CLI surface (command tree + 16 registered renderers) is frozen.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import click
import pytest

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
PACKAGE_ROOT = SRC_ROOT / "zentao_cli"

ADAPTERS = "zentao_cli.adapters"
APPLICATION = "zentao_cli.application"
BOOTSTRAP = "zentao_cli.bootstrap"
COMPOSITION = "zentao_cli.composition"
DOMAIN = "zentao_cli.domain"
MODULES = "zentao_cli.modules"
PLATFORM = "zentao_cli.platform"
PRESENTATION = "zentao_cli.presentation"
RENDERING = "zentao_cli.rendering"
WORKFLOWS = "zentao_cli.workflows"

# W13 public surface: 13 architecture packages own a facade ``__init__``; four
# package inits are internal markers (docstring-only) and never a public face.
PACKAGE_FACADES: tuple[str, ...] = (
    "zentao_cli",
    "zentao_cli.domain",
    "zentao_cli.application",
    "zentao_cli.adapters",
    "zentao_cli.platform",
    "zentao_cli.modules.bugs",
    "zentao_cli.modules.catalog",
    "zentao_cli.modules.efforts",
    "zentao_cli.modules.tasks",
    "zentao_cli.workflows.daily",
    "zentao_cli.rendering",
    "zentao_cli.bootstrap",
    "zentao_cli.presentation",
)
INTERNAL_PACKAGE_INITS: tuple[str, ...] = (
    "zentao_cli.modules",
    "zentao_cli.platform.operations",
    "zentao_cli.modules.bugs.adapters",
    "zentao_cli.modules.catalog.adapters",
)
# Root facade keeps the README-documented public names (README.md:307).
ROOT_PUBLIC_NAMES: frozenset[str] = frozenset(
    {"CommandError", "CommandResult", "__version__"}
)

# W8d ruling: the only presentation module allowed to import the composition root.
PRESENTATION_COMPOSITION_ENTRY = "zentao_cli.presentation.execution"

# Service-layer modules each module's adapters must never import.
MODULE_SERVICE_MODULES: dict[str, tuple[str, ...]] = {
    "bugs": (
        "assignment",
        "comments",
        "creation",
        "creation_discovery",
        "operations",
        "resolution",
        "service",
    ),
    "catalog": ("service",),
    "efforts": ("service",),
    "tasks": ("service", "write_engine"),
}

# The only cross-module edges the fix-plan §3 matrix allows.
ALLOWED_MODULE_EDGES = frozenset(
    {
        ("zentao_cli.modules.bugs", "zentao_cli.modules.catalog"),
        ("zentao_cli.modules.efforts", "zentao_cli.modules.tasks"),
        ("zentao_cli.modules.tasks", "zentao_cli.modules.catalog"),
    }
)

SPLIT_COMMAND_MODULES: dict[str, str] = {
    "comment_commands.py": "register_comments",
    "capability_commands.py": "register_capabilities",
    "ops_commands.py": "register_operations",
}

# Frozen public surface, captured on the baseline tree (HEAD e0aad89).
EXPECTED_RENDERERS = (
    "project.project.list",
    "product.product.list",
    "project.build.list",
    "qa.bug.list",
    "qa.bug.show",
    "qa.bug.export",
    "qa.bug.options",
    "qa.bug.create",
    "qa.bug.resolve",
    "system.profile.list",
    "project.task.list",
    "project.task.show",
    "project.task.inspect",
    "work.effort.list",
    "work.daily.show",
    "work.daily.export",
)

EXPECTED_LEAF_PATHS = (
    ("system", "profile", "list"),
    ("system", "profile", "show"),
    ("system", "profile", "path"),
    ("system", "profile", "set"),
    ("system", "doctor"),
    ("system", "auth", "store"),
    ("system", "auth", "check"),
    ("system", "auth", "clear"),
    ("system", "server", "probe"),
    ("system", "capability", "list"),
    ("system", "capability", "show"),
    ("system", "file", "download"),
    ("project", "project", "list"),
    ("project", "build", "list"),
    ("project", "task", "list"),
    ("project", "task", "show"),
    ("project", "task", "inspect"),
    ("project", "task", "edit"),
    ("project", "task", "finish"),
    ("product", "product", "list"),
    ("qa", "bug", "list"),
    ("qa", "bug", "show"),
    ("qa", "bug", "export"),
    ("qa", "bug", "options"),
    ("qa", "bug", "create"),
    ("qa", "bug", "resolve"),
    ("qa", "bug", "assign"),
    ("qa", "bug", "comment"),
    ("org", "user", "me"),
    ("debug", "raw", "get"),
    ("debug", "repl"),
    ("ops", "apply"),
    ("ops", "show"),
    ("ops", "verify"),
    ("ops", "resume"),
    ("work", "effort", "list"),
    ("work", "effort", "add"),
    ("work", "effort", "edit"),
    ("work", "daily", "show"),
    ("work", "daily", "export"),
)


# ------------------------------------------------------------------ AST helpers


def _module_name(path: Path) -> tuple[str, bool]:
    """Dotted module name plus whether the file is a package ``__init__``."""
    relative = path.relative_to(SRC_ROOT).with_suffix("")
    parts = list(relative.parts)
    is_init = parts[-1] == "__init__"
    if is_init:
        parts.pop()
    return ".".join(parts), is_init


def _resolve_relative(module: str, is_init: bool, level: int, base: str) -> str:
    parts = module.split(".") if module else []
    frame = parts if is_init else parts[:-1]
    if not level:
        return base
    keep = len(frame) - (level - 1)
    prefix = frame[:keep] if keep > 0 else []
    if base:
        return ".".join([*prefix, base])
    return ".".join(prefix) if prefix else ""


def _imported_targets(tree: ast.AST, module: str, is_init: bool) -> list[tuple[str, int]]:
    """Absolute module names this file imports, with 1-based line numbers."""
    targets: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_relative(module, is_init, node.level, node.module or "")
            if not base:
                continue
            if node.level and not node.module:
                targets.extend((f"{base}.{alias.name}", node.lineno) for alias in node.names)
            else:
                targets.append((base, node.lineno))
    return targets


def _import_routes(
    tree: ast.AST, module: str, is_init: bool, known: set[str]
) -> list[tuple[str, int]]:
    """Every imported module that actually exists in ``known``, with line numbers."""
    routes: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            routes.extend(
                (alias.name, node.lineno) for alias in node.names if alias.name in known
            )
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_relative(module, is_init, node.level, node.module or "")
            if not base:
                continue
            named = f"{base}.{node.names[0].name}" if node.names else None
            if node.level and not node.module:
                routes.extend(
                    (f"{base}.{alias.name}", node.lineno)
                    for alias in node.names
                    if f"{base}.{alias.name}" in known
                )
                continue
            if base in known:
                routes.append((base, node.lineno))
            if named is not None and named in known:
                routes.append((named, node.lineno))
    return routes


def _under(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def _package_node(module: str) -> str:
    """Architecture package of one module (same granularity as the W8b SCC probe)."""
    parts = module.split(".")
    if len(parts) == 1:
        return module
    if parts[1] in ("modules", "workflows") and len(parts) >= 3:
        return ".".join(parts[:3])
    return ".".join(parts[:2])


def _is_module_adapter(module: str) -> bool:
    """Whether the module belongs to ``zentao_cli.modules.<X>.adapters``."""
    parts = module.split(".")
    return len(parts) >= 4 and parts[1] == "modules" and parts[3] == "adapters"


def _strong_components(edges: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan SCC over a small explicit graph, cycles only, deterministic order."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []
    counter = 0

    def visit(node: str) -> None:
        nonlocal counter
        index[node] = low[node] = counter
        counter += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(edges.get(node, ())):
            if target not in index:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], index[target])
        if low[node] == index[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1:
                components.append(sorted(component))

    for node in sorted(edges):
        if node not in index:
            visit(node)
    return sorted(components)


# --------------------------------------------------------------- source loading


def _load_sources() -> dict[str, tuple[bool, str, str]]:
    sources: dict[str, tuple[bool, str, str]] = {}
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        module, is_init = _module_name(path)
        sources[module] = (
            is_init,
            path.relative_to(SRC_ROOT).as_posix(),
            path.read_text(encoding="utf-8"),
        )
    return sources


@pytest.fixture(scope="module")
def sources() -> dict[str, tuple[bool, str, str]]:
    return _load_sources()


# ------------------------------------------------------------ assertion helpers


def _layer_violations(
    sources: dict[str, tuple[bool, str, str]],
    source_predicate: Callable[[str], bool],
    forbidden: tuple[str, ...],
) -> list[str]:
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        if not source_predicate(module):
            continue
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            if any(_under(target, package) for package in forbidden):
                problems.append(f"{label}:{line}: {module} imports {target}")
    return problems


def _assert_clean(problems: list[str]) -> None:
    assert problems == [], "Architecture violations:\n" + "\n".join(problems)


def _module_targets(sources: dict[str, tuple[bool, str, str]], module: str) -> set[str]:
    is_init, _, source = sources[module]
    return {target for target, _ in _imported_targets(ast.parse(source), module, is_init)}


def _module_definitions(sources: dict[str, tuple[bool, str, str]], module: str) -> set[str]:
    _, _, source = sources[module]
    return {
        node.name
        for node in ast.parse(source).body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _module_exports(sources: dict[str, tuple[bool, str, str]], module: str) -> tuple[str, ...]:
    _, _, source = sources[module]
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            return tuple(ast.literal_eval(node.value))
    return ()


def _package_edges(
    sources: dict[str, tuple[bool, str, str]],
) -> tuple[dict[str, set[str]], dict[tuple[str, str], list[str]]]:
    known = set(sources)
    edges: dict[str, set[str]] = defaultdict(set)
    origins: dict[tuple[str, str], list[str]] = defaultdict(list)
    for module, (is_init, label, source) in sorted(sources.items()):
        source_package = _package_node(module)
        for target, line in _import_routes(ast.parse(source), module, is_init, known):
            target_package = _package_node(target)
            if target_package == source_package:
                continue
            edges[source_package].add(target_package)
            origins[(source_package, target_package)].append(f"{label}:{line}")
    return {key: value for key, value in edges.items()}, dict(origins)


def _file_cycles(sources: dict[str, tuple[bool, str, str]]) -> list[list[str]]:
    known = set(sources)
    edges: dict[str, set[str]] = defaultdict(set)
    for module, (is_init, _, source) in sources.items():
        for target, _ in _import_routes(ast.parse(source), module, is_init, known):
            if target != module:
                edges[module].add(target)
    return _strong_components({node: sorted(targets) for node, targets in edges.items()})


# ------------------------------------------------------------- layer boundaries


def test_application_does_not_import_adapters_or_bootstrap(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, APPLICATION),
        (ADAPTERS, BOOTSTRAP, PRESENTATION, COMPOSITION),
    )
    _assert_clean(problems)


def test_rendering_does_not_import_modules(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, RENDERING),
        (
            MODULES,
            APPLICATION,
            WORKFLOWS,
            ADAPTERS,
            PLATFORM,
            BOOTSTRAP,
            PRESENTATION,
            COMPOSITION,
        ),
    )
    _assert_clean(problems)


def test_platform_does_not_import_application(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, PLATFORM),
        (APPLICATION, ADAPTERS, MODULES, WORKFLOWS, PRESENTATION, BOOTSTRAP, COMPOSITION),
    )
    _assert_clean(problems)


def test_presentation_does_not_import_adapters_or_bootstrap(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, PRESENTATION),
        (ADAPTERS, BOOTSTRAP),
    )
    _assert_clean(problems)


def test_presentation_composition_entry_is_only_execution(sources) -> None:
    """Ruling: presentation reaches composition only through ``execution.py``."""
    importers: list[str] = []
    runtime_modules: set[str] = set()
    for module, (is_init, label, source) in sorted(sources.items()):
        if not _under(module, PRESENTATION):
            continue
        tree = ast.parse(source)
        for target, _ in _imported_targets(tree, module, is_init):
            if _under(target, COMPOSITION):
                importers.append(module)
                break
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "ApplicationRuntime":
                runtime_modules.add(label)

    assert importers == [PRESENTATION_COMPOSITION_ENTRY]
    assert runtime_modules == {"zentao_cli/presentation/execution.py"}

    execution_tree = ast.parse(sources[PRESENTATION_COMPOSITION_ENTRY][2])
    assert any(
        isinstance(node, ast.AsyncFunctionDef) and node.name == "application_scope"
        for node in execution_tree.body
    )

    bug_commands = "zentao_cli.presentation.bug_commands"
    bug_targets = _module_targets(sources, bug_commands)
    assert "zentao_cli.composition" not in bug_targets
    assert "zentao_cli.presentation.execution" in bug_targets
    bug_tree = ast.parse(sources[bug_commands][2])
    assert not any(
        isinstance(node, ast.Name) and node.id == "ApplicationRuntime"
        for node in ast.walk(bug_tree)
    )

    for module in (
        "zentao_cli.presentation.cli",
        "zentao_cli.presentation.config_commands",
        "zentao_cli.presentation.access_commands",
    ):
        assert "zentao_cli.presentation.execution" in _module_targets(sources, module), module


def test_only_adapters_and_assembly_import_the_adapter_package(sources) -> None:
    allowed_sources = (ADAPTERS, BOOTSTRAP, COMPOSITION)
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        if any(_under(module, package) for package in allowed_sources) or _is_module_adapter(
            module
        ):
            continue
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            if _under(target, ADAPTERS):
                problems.append(f"{label}:{line}: {module} imports {target}")
    _assert_clean(problems)


def test_workflows_do_not_import_outer_layers(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, WORKFLOWS),
        (ADAPTERS, APPLICATION, PRESENTATION, BOOTSTRAP, COMPOSITION),
    )
    _assert_clean(problems)


def test_adapters_do_not_import_inner_layers(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, ADAPTERS),
        (APPLICATION, MODULES, WORKFLOWS, PRESENTATION, PLATFORM, BOOTSTRAP, COMPOSITION),
    )
    _assert_clean(problems)


def test_bootstrap_is_only_imported_by_composition(sources) -> None:
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        if _under(module, BOOTSTRAP):
            continue
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            if _under(target, BOOTSTRAP) and module != COMPOSITION:
                problems.append(f"{label}:{line}: {module} imports bootstrap {target}")
    _assert_clean(problems)


def test_composition_does_not_import_presentation(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, COMPOSITION),
        (PRESENTATION,),
    )
    _assert_clean(problems)


def test_domain_depends_only_on_domain(sources) -> None:
    problems = _layer_violations(
        sources,
        lambda module: _under(module, DOMAIN),
        (
            ADAPTERS,
            APPLICATION,
            BOOTSTRAP,
            COMPOSITION,
            MODULES,
            PLATFORM,
            PRESENTATION,
            RENDERING,
            WORKFLOWS,
            "zentao_cli.files",
            "zentao_cli.security",
        ),
    )
    _assert_clean(problems)


# ------------------------------------------------------- module coupling matrix


def test_module_adapters_do_not_import_own_module_service(sources) -> None:
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        if not _is_module_adapter(module):
            continue
        own = module.split(".")[2]
        forbidden = tuple(
            f"zentao_cli.modules.{own}.{name}" for name in MODULE_SERVICE_MODULES.get(own, ())
        )
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            if any(_under(target, package) for package in forbidden):
                problems.append(f"{label}:{line}: adapter imports own service {target}")
    _assert_clean(problems)


def test_module_inter_dependencies_are_explicit(sources) -> None:
    actual: set[tuple[str, str]] = set()
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        if not _under(module, MODULES) or module == MODULES:
            continue
        source_package = _package_node(module)
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            target_package = _package_node(target)
            if _under(target_package, MODULES) and target_package != MODULES:
                if target_package != source_package:
                    actual.add((source_package, target_package))
                continue
            if any(
                _under(target, package)
                for package in (APPLICATION, WORKFLOWS, PRESENTATION, BOOTSTRAP, COMPOSITION)
            ):
                problems.append(f"{label}:{line}: module imports {target}")
    assert actual <= ALLOWED_MODULE_EDGES, f"unexpected module edges: {sorted(actual)}"
    missing = sorted(ALLOWED_MODULE_EDGES - actual)
    assert not missing, f"declared module edges vanished: {missing}"
    _assert_clean(problems)


# ----------------------------------------------------------- package-level acyclicity


def test_package_dependency_graph_is_acyclic(sources) -> None:
    edges, origins = _package_edges(sources)
    cycles = _strong_components(edges)
    details: list[str] = []
    for cycle in cycles:
        details.append("CYCLE " + " <-> ".join(cycle))
        for source in cycle:
            for target in sorted(edges[source]):
                if target in cycle:
                    origins_text = ", ".join(sorted(set(origins[(source, target)])))
                    details.append(f"  {source} -> {target}: {origins_text}")
    assert cycles == [], "Package-level cycles:\n" + "\n".join(details)
    assert _file_cycles(sources) == []


# ------------------------------------------------- W8d structural contracts


def test_tasks_scope_uses_the_catalog_query_port(sources) -> None:
    service_targets = _module_targets(sources, "zentao_cli.modules.tasks.service")
    assert not any(_under(target, "zentao_cli.modules.catalog") for target in service_targets)

    ports_tree = ast.parse(sources["zentao_cli.modules.tasks.ports"][2])
    port = next(
        (
            node
            for node in ports_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "CatalogQueryPort"
        ),
        None,
    )
    assert port is not None
    methods = {
        item.name
        for item in port.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert methods == {"projects"}
    # W13: the catalog package is imported through its facade; the target still
    # belongs to ``zentao_cli.modules.catalog`` (same architecture package).
    assert "zentao_cli.modules.catalog" in _module_targets(
        sources, "zentao_cli.modules.tasks.ports"
    )

    service_tree = ast.parse(sources["zentao_cli.modules.tasks.service"][2])
    task_service = next(
        node
        for node in service_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "TaskService"
    )
    constructor = next(
        node
        for node in task_service.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    annotations = [
        ast.unparse(argument.annotation)
        for argument in constructor.args.args
        if argument.annotation is not None
    ]
    assert any("CatalogQueryPort" in annotation for annotation in annotations)

    work_targets = _module_targets(sources, "zentao_cli.bootstrap.work")
    # W13: ``CatalogQueryPort`` is re-exported by the tasks facade, so the
    # bootstrap imports it by name from ``zentao_cli.modules.tasks``.
    work_tree = ast.parse(sources["zentao_cli.bootstrap.work"][2])
    work_task_names = {
        alias.name
        for node in work_tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "zentao_cli.modules.tasks"
        for alias in node.names
    }
    assert "CatalogQueryPort" in work_task_names
    assert not any(_under(target, "zentao_cli.modules.catalog") for target in work_targets)


def test_bug_creation_adapter_reads_policy_instead_of_service(sources) -> None:
    adapter_targets = _module_targets(sources, "zentao_cli.modules.bugs.adapters.creation")
    assert "zentao_cli.modules.bugs.creation" not in adapter_targets
    assert "zentao_cli.modules.bugs.creation_policy" in adapter_targets

    creation_module = "zentao_cli.modules.bugs.creation"
    discovery_module = "zentao_cli.modules.bugs.creation_discovery"
    policy_module = "zentao_cli.modules.bugs.creation_policy"
    assert "capped" in _module_definitions(sources, policy_module)
    assert "capped" not in _module_definitions(sources, creation_module)
    assert "capped" not in _module_exports(sources, creation_module)
    assert "preferred" not in _module_exports(sources, creation_module)
    assert "BugCreationService" not in _module_definitions(sources, creation_module)
    assert "BugCreationService" in _module_definitions(sources, discovery_module)
    assert "assignables_with_evidence" in _module_definitions(sources, discovery_module)
    assert discovery_module in _module_targets(sources, creation_module)


def test_daily_package_init_only_exports(sources) -> None:
    init_tree = ast.parse(sources["zentao_cli.workflows.daily"][2])
    assert not [
        node
        for node in init_tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    # W13: the facade exports every name another architecture package uses.
    assert set(_module_exports(sources, "zentao_cli.workflows.daily")) == {
        "CAPABILITIES",
        "DailyService",
        "ExportFormat",
        "render_export",
        "render_show",
    }
    assert "zentao_cli.workflows.daily.service" in _module_targets(
        sources, "zentao_cli.workflows.daily"
    )
    assert "DailyService" in _module_definitions(sources, "zentao_cli.workflows.daily.service")


def test_mutation_commands_are_split_by_responsibility(sources) -> None:
    assert not (PACKAGE_ROOT / "presentation/mutation_commands.py").exists()
    cli_targets = _module_targets(sources, "zentao_cli.presentation.cli")
    for filename, function in SPLIT_COMMAND_MODULES.items():
        module = f"zentao_cli.presentation.{filename[:-3]}"
        assert module in sources, f"missing {filename}"
        assert function in _module_definitions(sources, module), f"{filename} lacks {function}"
        assert module in cli_targets, f"cli.py does not import {module}"
    assert "zentao_cli.presentation.mutation_commands" not in cli_targets

    cli_tree = ast.parse(sources["zentao_cli.presentation.cli"][2])
    called = {
        node.func.id
        for node in ast.walk(cli_tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert set(SPLIT_COMMAND_MODULES.values()) <= called


def test_repl_skin_lives_in_presentation(sources) -> None:
    assert not (PACKAGE_ROOT / "utils").exists()
    assert (PACKAGE_ROOT / "presentation/repl.py").is_file()
    assert "ReplSkin" in _module_definitions(sources, "zentao_cli.presentation.repl")
    resource_targets = _module_targets(sources, "zentao_cli.presentation.resource_commands")
    assert "zentao_cli.presentation.repl" in resource_targets
    assert "zentao_cli.utils.repl_skin" not in resource_targets


# ------------------------------------------------------------ public CLI surface


def _command_paths(
    command: click.Command, prefix: list[str]
) -> list[tuple[str, ...]]:
    paths = [tuple(prefix)]
    if isinstance(command, click.Group):
        for name, child in command.commands.items():
            paths.extend(_command_paths(child, [*prefix, name]))
    return paths


def _is_group(command: click.Command, path: tuple[str, ...]) -> bool:
    current: click.Command = command
    for token in path:
        assert isinstance(current, click.Group)
        current = current.commands[token]
    return isinstance(current, click.Group)


def test_public_cli_surface_is_frozen() -> None:
    from zentao_cli.presentation import output
    from zentao_cli.presentation.cli import cli

    paths = [path for path in _command_paths(cli, []) if path]
    leaves = tuple(path for path in paths if not _is_group(cli, path))
    groups = tuple(path for path in paths if _is_group(cli, path))
    assert leaves == EXPECTED_LEAF_PATHS
    assert len(groups) == 22
    assert len(paths) == 62
    assert len(_command_paths(cli, [])) == 63
    assert tuple(output._renderers) == EXPECTED_RENDERERS
    assert len(output._renderers) == 16


# ------------------------------------------------ W13 unified package facades


def _is_internal_module(module: str) -> bool:
    return module == "zentao_cli" or module.startswith("zentao_cli.")


def _facade_consumers(
    sources: dict[str, tuple[bool, str, str]],
) -> dict[str, dict[str, list[str]]]:
    """Names imported from each facade by another architecture package."""
    consumers: dict[str, dict[str, list[str]]] = {facade: {} for facade in PACKAGE_FACADES}
    for module, (is_init, label, source) in sorted(sources.items()):
        source_node = _package_node(module)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.ImportFrom):
                continue
            base = _resolve_relative(module, is_init, node.level, node.module or "")
            if base not in consumers or base == source_node:
                continue
            for alias in node.names:
                consumers[base].setdefault(alias.name, []).append(f"{label}:{node.lineno}")
    return consumers


def _direct_child_modules(
    sources: dict[str, tuple[bool, str, str]], facade: str
) -> set[str]:
    """Direct child module and package names of ``facade`` (``.py`` files or dirs)."""
    children: set[str] = set()
    prefix = facade + "."
    for module in sources:
        if module != facade and module.startswith(prefix):
            children.add(module[len(prefix) :].split(".")[0])
    return children


def test_cross_package_imports_use_package_facade(sources) -> None:
    """Every src import crossing an architecture package targets the target facade itself."""
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        source_node = _package_node(module)
        for target, line in _imported_targets(ast.parse(source), module, is_init):
            if not _is_internal_module(target):
                continue
            target_node = _package_node(target)
            if target_node == source_node:
                continue
            if target != target_node:
                problems.append(f"{label}:{line}: {module} -> {target}")
    assert problems == [], (
        "Cross-package imports must go through the target package facade:\n"
        + "\n".join(problems)
    )


def test_package_facades_export_only_consumed_names(sources) -> None:
    """Each facade ``__all__`` name is consumed by another architecture package."""
    consumers = _facade_consumers(sources)
    problems: list[str] = []
    for facade in PACKAGE_FACADES:
        exported = _module_exports(sources, facade)
        if not exported:
            problems.append(f"{facade}: missing or empty __all__")
            continue
        if len(set(exported)) != len(exported):
            duplicates = sorted({name for name in exported if exported.count(name) > 1})
            problems.append(f"{facade}: duplicate __all__ names {duplicates}")
        allowed = set(consumers[facade])
        if facade == "zentao_cli":
            allowed |= ROOT_PUBLIC_NAMES
            if set(exported) != ROOT_PUBLIC_NAMES:
                problems.append(
                    f"{facade}: root public surface must be {sorted(ROOT_PUBLIC_NAMES)}, "
                    f"got {list(exported)}"
                )
        for name in exported:
            if name not in allowed:
                problems.append(
                    f"{facade}.{name}: exported but not imported by another architecture package"
                )
    assert problems == [], (
        "Facade __all__ may only contain cross-package consumed names (plus root public names):\n"
        + "\n".join(problems)
    )


def test_package_facades_do_not_shadow_submodules(sources) -> None:
    """A facade must never export a name equal to one of its direct submodules."""
    problems: list[str] = []
    for facade in PACKAGE_FACADES:
        children = _direct_child_modules(sources, facade)
        for name in _module_exports(sources, facade):
            if name in children:
                problems.append(f"{facade}.{name}: exported name shadows a direct child module")
    _assert_clean(problems)


def test_non_facade_inits_are_markers(sources) -> None:
    """The four internal package inits are docstring-only markers (no imports/logic)."""
    package_inits = {module for module, (is_init, _, _) in sources.items() if is_init}
    assert package_inits == set(PACKAGE_FACADES) | set(INTERNAL_PACKAGE_INITS)
    problems: list[str] = []
    for internal in INTERNAL_PACKAGE_INITS:
        _, label, source = sources[internal]
        for node in ast.parse(source).body:
            is_marker = (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            )
            if not is_marker:
                problems.append(f"{label}:{node.lineno}: {type(node).__name__} in internal init")
    assert problems == [], (
        "Internal package inits must be docstring-only markers:\n" + "\n".join(problems)
    )


def test_facade_inits_only_reexport(sources) -> None:
    """Facade inits contain only a docstring, re-export imports and ``__all__``."""
    problems: list[str] = []
    for facade in PACKAGE_FACADES:
        _, label, source = sources[facade]
        tree = ast.parse(source)
        imported: set[str] = set()
        all_seen = False
        for index, node in enumerate(tree.body):
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                if index != 0:
                    problems.append(f"{label}:{node.lineno}: docstring is not the first statement")
                continue
            if isinstance(node, ast.ImportFrom):
                imported.update(alias.asname or alias.name for alias in node.names)
                continue
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "__all__"
            ):
                all_seen = True
                continue
            problems.append(f"{label}:{node.lineno}: {type(node).__name__} is not a re-export")
        if not all_seen:
            problems.append(f"{label}: missing __all__ assignment")
        elif imported != set(_module_exports(sources, facade)):
            problems.append(
                f"{label}: re-exported names {sorted(imported)} != __all__ "
                f"{sorted(_module_exports(sources, facade))}"
            )
    assert problems == [], (
        "Facade inits may only contain a docstring, re-export imports and __all__:\n"
        + "\n".join(problems)
    )


def test_cross_package_names_are_declared_in_facade_all(sources) -> None:
    """A name imported across packages must be declared in the target facade ``__all__``."""
    all_names = {facade: set(_module_exports(sources, facade)) for facade in PACKAGE_FACADES}
    problems: list[str] = []
    for module, (is_init, label, source) in sorted(sources.items()):
        source_node = _package_node(module)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.ImportFrom):
                continue
            base = _resolve_relative(module, is_init, node.level, node.module or "")
            if not _is_internal_module(base):
                continue
            target_node = _package_node(base)
            if target_node == source_node:
                continue
            if base in sources and not sources[base][0]:
                continue  # top-level single-file module: files/security/version/composition
            if target_node not in all_names:
                problems.append(
                    f"{label}:{node.lineno}: {module} imports internal package {base} directly"
                )
                continue
            for alias in node.names:
                if alias.name == "*":
                    problems.append(f"{label}:{node.lineno}: star import from {base}")
                elif alias.name not in all_names[target_node]:
                    problems.append(
                        f"{label}:{node.lineno}: {module} imports {alias.name} from {base}, "
                        f"not declared in {target_node}.__all__"
                    )
    assert problems == [], (
        "Cross-package imported names must be declared in the target facade __all__:\n"
        + "\n".join(problems)
    )
