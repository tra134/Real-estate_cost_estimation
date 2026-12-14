"""Static checks on dags/: thin, and calling only `dn` subcommands that exist.

Airflow is not a project dependency, so the DAG files are parsed with `ast`, never imported.
"""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DAG_FILES = sorted((ROOT / "dags").glob("*.py"))
DN_CALL = re.compile(r"(?<![\w-])dn ([a-z][a-z-]*)")
DATED = {"audit-pii", "silver", "score", "monitor"}  # crawl takes today's date itself
# Subcommands that may be referenced before they exist (none at the moment).
PENDING: set[str] = set()


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _cli_subcommands() -> set[str]:
    names: set[str] = set()
    # The model commands (gate, promote, ...) are registered from lifecycle/modelcli.py.
    trees = [_tree(ROOT / "src" / "dnprice" / f) for f in ("cli.py", "lifecycle/modelcli.py")]
    for node in (n for tree in trees for n in ast.walk(tree)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            names.add(str(node.args[0].value))
    return names


def _strings(tree: ast.Module) -> list[str]:
    """Every string literal, including the literal parts of f-strings."""
    return [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def _commands(tree: ast.Module) -> list[str]:
    """Each `bash_command=` value with its literal pieces joined (f-strings are split)."""
    return [
        "".join(_strings_in(k.value))
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        for k in n.keywords
        if k.arg == "bash_command"
    ]


def _strings_in(node: ast.AST) -> list[str]:
    return [
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def test_dag_files_exist() -> None:
    names = {p.stem for p in DAG_FILES}
    assert {
        "ingest_mogi",
        "ingest_muaban",
        "silver_daily",
        "gold_daily",
        "score_daily",
        "train_weekly",
    } <= names


def test_cli_subcommands_found() -> None:
    assert {
        "crawl",
        "audit-pii",
        "silver",
        "gold-export",
        "score",
        "backtest-report",
        "monitor",
        "gate",
    } <= (_cli_subcommands())


@pytest.mark.parametrize("path", DAG_FILES, ids=lambda p: p.name)
def test_dn_subcommands_exist(path: Path) -> None:
    known = _cli_subcommands()
    for text in _strings(_tree(path)):
        for sub in DN_CALL.findall(text):
            assert sub in known | PENDING, (
                f"{path.name} calls `dn {sub}`, which cli.py does not define"
            )


@pytest.mark.parametrize("path", DAG_FILES, ids=lambda p: p.name)
def test_dag_is_thin(path: Path) -> None:
    for node in ast.walk(_tree(path)):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        for module in modules:
            assert module.split(".")[0] != "dnprice", f"{path.name} imports {module}"


def test_dated_steps_pass_ds() -> None:
    """Idempotent steps (plan.md §5.1) must be told which partition they own."""
    found: set[str] = set()
    for path in DAG_FILES:
        for text in _commands(_tree(path)):
            for sub in DN_CALL.findall(text):
                if sub in DATED:
                    found.add(sub)
                    assert "--ds" in text, f"{path.name}: `dn {sub}` has no --ds"
    assert found == DATED


def test_train_weekly_checks_first_and_never_promotes() -> None:
    text = (ROOT / "dags" / "train_weekly.py").read_text(encoding="utf-8")
    assert "AirflowSkipException" in text
    assert "check >> fit >> gate" in text
    assert "dn promote" not in "".join(_commands(_tree(ROOT / "dags" / "train_weekly.py")))


def test_every_dag_sets_catchup_explicitly() -> None:
    """Each file that creates a DAG states `catchup=` itself (plan.md §5.5)."""
    for path in DAG_FILES:
        calls = [
            n
            for n in ast.walk(_tree(path))
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "DAG"
        ]
        for call in calls:
            assert "catchup" in {k.arg for k in call.keywords}, f"{path.name}: DAG without catchup"
