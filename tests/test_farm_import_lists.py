"""Two import contracts name the modules of a package one by one (DES-B2b 2.9), so a new module that nobody adds to the
list may be imported without `lint-imports` saying a word. These tests compare the lists with the folders."""

import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("contract, package, allowed", [
    # the app reads the farm through these four: `session` is built in F4 of DES-B2b, `plan_score` is for the farm editor (DES-B7 1.2)
    ("p gui reaches farm only through four modules", "farm", {"session", "plan", "plan_score", "needs_look"}),
    ("k profile is low", "input", {"protocol"}),  # a profile takes the keys' names from it, and nothing that sends them
])
def test_every_other_module_of_the_package_is_forbidden(contract, package, allowed):
    folder = REPO / "src" / package
    modules = {p.stem for p in folder.glob("*.py")} - {"__init__"}
    modules |= {p.name for p in folder.iterdir() if (p / "__init__.py").is_file()}  # a package counts as one
    contracts = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["importlinter"]["contracts"]
    listed = [set(c["forbidden_modules"]) for c in contracts if c["name"] == contract]
    assert [{m for m in one if m.startswith(f"src.{package}.")} for one in listed] == [
        {f"src.{package}.{m}" for m in modules - allowed}]
