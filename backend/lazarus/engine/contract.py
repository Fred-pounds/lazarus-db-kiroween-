"""Lazarus verification contract v1 for modern applications.

A modern application can be differentially verified when it provides:

* app/core/db.py      - a module-level SQLAlchemy ``engine`` built from DATABASE_URL
* app/core/schema.sql - PostgreSQL DDL for the legacy tables
* app/core/<module>.py for every legacy business module, defining each legacy
  public function with the same name and the same parameter names, in order.

The HTTP layer (FastAPI routes) must call these functions; it is not itself
differentially verified.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from pydantic import BaseModel, Field

CONTRACT_VERSION = "v1"


class FunctionSpec(BaseModel):
    module: str
    name: str
    params: list[str]


class ContractCheck(BaseModel):
    version: str = CONTRACT_VERSION
    satisfied: bool
    problems: list[str] = Field(default_factory=list)
    required: list[FunctionSpec] = Field(default_factory=list)


def _functions(source: str) -> dict[str, list[str]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Python 2-only syntax: fall back to signatures by regex.
        out = {}
        for name, params in re.findall(r"^def ([a-z]\w*)\(([^)]*)\):", source, flags=re.M):
            out[name] = [p.split("=")[0].strip() for p in params.split(",") if p.strip()]
        return out
    return {n.name: [a.arg for a in n.args.args] for n in tree.body
            if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}


def interface_from_sources(sources: dict[str, str], infrastructure: dict[str, str] | None = None) -> list[FunctionSpec]:
    """sources maps legacy file names (e.g. 'pricing.py') to their text."""
    infra = infrastructure or {}
    specs = []
    for name in sorted(sources):
        module = Path(name).stem
        if not name.endswith(".py") or "/" in name or module in ("db", "__init__"):
            continue
        for func, params in _functions(sources[name]).items():
            if func not in infra:
                specs.append(FunctionSpec(module=module, name=func, params=params))
    return specs


def required_interface(legacy_dir: str | Path, infrastructure: dict[str, str] | None = None) -> list[FunctionSpec]:
    return interface_from_sources({p.name: p.read_text() for p in Path(legacy_dir).glob("*.py")}, infrastructure)


def check_contract(app_dir: str | Path, legacy_dir: str | Path,
                   infrastructure: dict[str, str] | None = None) -> ContractCheck:
    root = Path(app_dir)
    required = required_interface(legacy_dir, infrastructure)
    problems = []
    for rel in ("app/__init__.py", "app/core/__init__.py", "app/core/db.py", "app/core/schema.sql"):
        if not (root / rel).is_file():
            problems.append("missing %s" % rel)
    db = root / "app/core/db.py"
    if db.is_file() and not re.search(r"^engine\s*=", db.read_text(), flags=re.M):
        problems.append("app/core/db.py does not define a module-level `engine`")
    cache: dict[str, dict[str, list[str]] | None] = {}
    for spec in required:
        if spec.module not in cache:
            path = root / "app/core" / (spec.module + ".py")
            if not path.is_file():
                cache[spec.module] = None
                problems.append("missing app/core/%s.py" % spec.module)
            else:
                try:
                    tree = ast.parse(path.read_text())
                    cache[spec.module] = {n.name: [a.arg for a in n.args.args] for n in tree.body
                                          if isinstance(n, ast.FunctionDef)}
                except SyntaxError as exc:
                    cache[spec.module] = None
                    problems.append("app/core/%s.py does not parse: %s" % (spec.module, exc))
        found = cache[spec.module]
        if found is None:
            continue
        if spec.name not in found:
            problems.append("app/core/%s.py lacks %s(%s)" % (spec.module, spec.name, ", ".join(spec.params)))
        elif found[spec.name] != spec.params:
            problems.append("app/core/%s.py: %s has parameters (%s), legacy has (%s)" % (
                spec.module, spec.name, ", ".join(found[spec.name]), ", ".join(spec.params)))
    return ContractCheck(satisfied=not problems, problems=problems, required=required)
