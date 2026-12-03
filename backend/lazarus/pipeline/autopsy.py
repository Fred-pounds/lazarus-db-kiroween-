"""
Static autopsy engine: purely static analysis of a SourceBundle.
No code is executed. Uses ast for Python 3-compatible files,
falls back to regex for Python 2 files that ast cannot parse.
Uses sqlglot where available for SQL parsing, regex as fallback.
"""
import ast
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

try:
    import sqlglot
    import sqlglot.expressions as exp
    _SQLGLOT_AVAILABLE = True
except ImportError:
    _SQLGLOT_AVAILABLE = False

from lazarus.models.autopsy import (
    AutopsyReport,
    ColumnDefinition,
    DatabaseSchemaItem,
    DependencyItem,
    EntryPoint,
    LanguageVersion,
    UnsupportedConstruct,
    VulnerabilityFinding,
    VulnerabilitySeverity,
)
from lazarus.models.common import ConfidenceLevel
from lazarus.models.source import DetectedLanguage, SourceBundle, SourceFile


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

class AutopsyAnalyzer:
    """Perform Stage 1 static analysis on a SourceBundle."""

    def analyze(self, bundle: SourceBundle) -> AutopsyReport:
        detected_languages: list[LanguageVersion] = _detect_languages(bundle)
        dependencies: list[DependencyItem] = _extract_dependencies(bundle)
        schema_items: list[DatabaseSchemaItem] = _extract_schema(bundle)
        entry_points: list[EntryPoint] = _detect_entry_points(bundle)
        vulnerability_findings: list[VulnerabilityFinding] = _scan_vulnerabilities(bundle)
        unsupported_constructs: list[UnsupportedConstruct] = _detect_unsupported(bundle)
        limitations: list[str] = _collect_limitations(bundle)

        return AutopsyReport(
            job_id=bundle.job_id,
            completed_at=datetime.now(timezone.utc),
            source_hash=bundle.root_hash,
            detected_languages=detected_languages,
            dependencies=dependencies,
            schema_items=schema_items,
            entry_points=entry_points,
            vulnerability_findings=vulnerability_findings,
            unsupported_constructs=unsupported_constructs,
            analysis_limitations=limitations,
            supported_execution=_is_supported(bundle),
        )


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

_PY2_MARKERS = [
    (r"\bprint\s+[^(=]", "print statement"),
    (r"\bprint\t", "print statement"),
    (r"\bbasestring\b", "basestring builtin"),
    (r"\bunicode\(", "unicode() builtin"),
    (r"\bxrange\(", "xrange() builtin"),
    (r"\braw_input\(", "raw_input() builtin"),
    (r"except\s+\w[\w.]*\s*,\s*\w", "except Type, var syntax"),
    (r"\braise\s+\w[\w.]*\s*,\s*", "raise Exception, msg syntax"),
    (r"^\s*#.*coding:\s*utf-8", "explicit coding declaration"),
    # % string formatting in SQL queries or print-style strings is a strong Python 2 signal
    (r'"[^"]*%[disfr][^"]*"\s*%\s*\w', "% string interpolation"),
    (r"'[^']*%[disfr][^']*'\s*%\s*[\w(]", "% string interpolation"),
    (r"Python 2", "explicit Python 2 reference"),
]


def _detect_languages(bundle: SourceBundle) -> list[LanguageVersion]:
    py2_count = 0
    py3_count = 0
    sql_count = 0
    py_total = 0

    for sf in bundle.files:
        if sf.language == DetectedLanguage.PYTHON2:
            py2_count += 1
            py_total += 1
        elif sf.language == DetectedLanguage.PYTHON3:
            py3_count += 1
            py_total += 1
        elif sf.language == DetectedLanguage.SQL:
            sql_count += 1

    # Scan content for Python 2 markers across all Python files.
    # Count the total number of files that have at least one marker (not unique types).
    py2_marker_file_count = 0
    all_py2_evidence: list[str] = []
    for sf in bundle.files:
        if sf.path.endswith(".py"):
            hits = _count_py2_markers(sf.content)
            if hits:
                py2_marker_file_count += 1
                all_py2_evidence.extend(hits)
    py2_evidence_types = set(all_py2_evidence)

    results: list[LanguageVersion] = []

    # PRIMARY_LANGUAGE from the bundle provides an additional signal
    bundle_says_py2 = bundle.detected_primary_language == DetectedLanguage.PYTHON2

    is_py2 = py2_count > 0 or py2_marker_file_count >= 1 or bundle_says_py2

    if is_py2:
        # HIGH confidence when: multiple Python files with markers OR multiple distinct evidence types
        high = (
            py2_count >= 2
            or len(py2_evidence_types) >= 2
            or py2_marker_file_count >= 2
            or (bundle_says_py2 and py_total >= 2)
        )
        confidence = ConfidenceLevel.HIGH if high else ConfidenceLevel.MEDIUM
        results.append(
            LanguageVersion(
                language=DetectedLanguage.PYTHON2,
                version="2.7",
                confidence=confidence,
            )
        )
    elif py3_count > 0:
        results.append(
            LanguageVersion(
                language=DetectedLanguage.PYTHON3,
                version="3.x",
                confidence=ConfidenceLevel.MEDIUM,
            )
        )

    if sql_count > 0:
        results.append(
            LanguageVersion(
                language=DetectedLanguage.SQL,
                version="SQLite",
                confidence=ConfidenceLevel.HIGH,
            )
        )

    return results


def _count_py2_markers(content: str) -> list[str]:
    found = []
    for pattern, label in _PY2_MARKERS:
        if re.search(pattern, content, re.MULTILINE):
            found.append(label)
    return found


# ---------------------------------------------------------------------------
# Schema extraction
# ---------------------------------------------------------------------------

def _extract_schema(bundle: SourceBundle) -> list[DatabaseSchemaItem]:
    items: list[DatabaseSchemaItem] = []

    for sf in bundle.files:
        if sf.path.endswith(".sql"):
            items.extend(_parse_sql_schema(sf))
        elif sf.path.endswith(".py"):
            items.extend(_extract_schema_from_python(sf))

    # Deduplicate by table name, keeping first occurrence
    seen: set[str] = set()
    deduped: list[DatabaseSchemaItem] = []
    for item in items:
        if item.table_name not in seen:
            seen.add(item.table_name)
            deduped.append(item)

    return deduped


def _parse_sql_schema(sf: SourceFile) -> list[DatabaseSchemaItem]:
    if _SQLGLOT_AVAILABLE:
        result = _parse_sql_with_sqlglot(sf)
        if result:
            return result
    return _parse_sql_with_regex(sf)


def _parse_sql_with_sqlglot(sf: SourceFile) -> list[DatabaseSchemaItem]:
    items: list[DatabaseSchemaItem] = []
    try:
        statements = sqlglot.parse(sf.content, dialect="sqlite")
        for stmt in statements:
            if not isinstance(stmt, exp.Create):
                continue
            if not isinstance(stmt.this, exp.Schema):
                continue
            schema_node = stmt.this
            table_node = schema_node.this
            table_name = table_node.name if table_node else None
            if not table_name:
                continue

            columns: list[ColumnDefinition] = []
            constraints: list[str] = []

            for col_def in schema_node.expressions:
                if isinstance(col_def, exp.ColumnDef):
                    col_name = col_def.name
                    col_type = col_def.args.get("kind")
                    type_str = col_type.sql() if col_type else "UNKNOWN"
                    not_null = any(
                        isinstance(c, exp.NotNullColumnConstraint)
                        for c in col_def.constraints
                    )
                    pk = any(
                        isinstance(c.kind, exp.PrimaryKeyColumnConstraint)
                        for c in col_def.constraints
                        if hasattr(c, "kind") and c.kind
                    )
                    columns.append(
                        ColumnDefinition(
                            name=col_name,
                            type=type_str,
                            nullable=not not_null,
                            primary_key=pk,
                        )
                    )
                elif isinstance(col_def, exp.ForeignKey):
                    constraints.append(f"FOREIGN KEY {col_def.sql()}")
                elif isinstance(col_def, exp.PrimaryKey):
                    constraints.append(f"PRIMARY KEY {col_def.sql()}")

            # Find line number via regex fallback
            line_no = _find_create_table_line(sf.content, table_name)

            items.append(
                DatabaseSchemaItem(
                    table_name=table_name,
                    columns=columns,
                    detected_constraints=constraints,
                    source_file=sf.path,
                    line_start=line_no,
                )
            )
    except Exception:
        return []
    return items


def _parse_sql_with_regex(sf: SourceFile) -> list[DatabaseSchemaItem]:
    """Regex-based fallback CREATE TABLE parser."""
    items: list[DatabaseSchemaItem] = []
    # Match CREATE TABLE name ( ... )
    pattern = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\((.*?)\)\s*;",
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(sf.content):
        table_name = match.group(1)
        body = match.group(2)
        line_no = sf.content[: match.start()].count("\n") + 1

        columns, constraints = _parse_column_defs(body)
        items.append(
            DatabaseSchemaItem(
                table_name=table_name,
                columns=columns,
                detected_constraints=constraints,
                source_file=sf.path,
                line_start=line_no,
            )
        )
    return items


def _parse_column_defs(body: str) -> tuple[list[ColumnDefinition], list[str]]:
    columns: list[ColumnDefinition] = []
    constraints: list[str] = []

    for raw_line in body.split(","):
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()

        # Table-level constraints
        if upper.startswith("PRIMARY KEY"):
            constraints.append(line)
            continue
        if upper.startswith("FOREIGN KEY"):
            constraints.append(line)
            continue
        if upper.startswith("UNIQUE"):
            constraints.append(line)
            continue
        if upper.startswith("CHECK"):
            constraints.append(line)
            continue

        # Column definition: name type [constraints...]
        parts = line.split()
        if len(parts) < 2:
            continue
        col_name = parts[0]
        col_type = parts[1]
        rest = " ".join(parts[2:]).upper()

        not_null = "NOT NULL" in rest
        primary_key = "PRIMARY KEY" in rest

        columns.append(
            ColumnDefinition(
                name=col_name,
                type=col_type,
                nullable=not not_null and not primary_key,
                primary_key=primary_key,
            )
        )

    return columns, constraints


def _extract_schema_from_python(sf: SourceFile) -> list[DatabaseSchemaItem]:
    """Extract CREATE TABLE statements embedded in Python string literals."""
    items: list[DatabaseSchemaItem] = []
    # Find triple-quoted or regular strings containing CREATE TABLE
    string_pattern = re.compile(
        r'(?:"""|\'\'\')(.*?)(?:"""|\'\'\')|(\'[^\'\\]*(?:\\.[^\'\\]*)*\'|"[^"\\]*(?:\\.[^"\\]*)*")',
        re.DOTALL,
    )
    for match in string_pattern.finditer(sf.content):
        fragment = match.group(1) or match.group(2) or ""
        if "CREATE TABLE" not in fragment.upper():
            continue
        # Create a synthetic SourceFile and delegate
        synthetic = SourceFile(
            path=sf.path + "(embedded SQL)",
            content=fragment,
            size_bytes=len(fragment),
            language=DetectedLanguage.SQL,
        )
        items.extend(_parse_sql_with_regex(synthetic))
    return items


def _find_create_table_line(content: str, table_name: str) -> int:
    pattern = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?" + re.escape(table_name),
        re.IGNORECASE,
    )
    m = pattern.search(content)
    if m:
        return content[: m.start()].count("\n") + 1
    return 1


# ---------------------------------------------------------------------------
# Entry point detection
# ---------------------------------------------------------------------------

def _detect_entry_points(bundle: SourceBundle) -> list[EntryPoint]:
    entries: list[EntryPoint] = []
    main_guard = re.compile(r'if\s+__name__\s*==\s*["\']__main__["\']')
    argparse_import = re.compile(r"\bimport\s+argparse\b|\bfrom\s+argparse\b")

    for sf in bundle.files:
        if not sf.path.endswith(".py"):
            continue
        for lineno, line in enumerate(sf.content.splitlines(), start=1):
            if main_guard.search(line):
                entries.append(
                    EntryPoint(
                        file_path=sf.path,
                        line=lineno,
                        pattern="__main__ guard",
                    )
                )
            elif argparse_import.search(line):
                entries.append(
                    EntryPoint(
                        file_path=sf.path,
                        line=lineno,
                        pattern="argparse usage",
                    )
                )

    return entries


# ---------------------------------------------------------------------------
# Dependency extraction
# ---------------------------------------------------------------------------

_STDLIB_MODULES = frozenset(
    [
        "os", "sys", "re", "io", "json", "math", "time", "datetime", "hashlib",
        "random", "string", "struct", "types", "copy", "itertools", "functools",
        "collections", "operator", "contextlib", "pathlib", "uuid", "traceback",
        "logging", "warnings", "unittest", "abc", "typing", "enum", "dataclasses",
        "sqlite3", "csv", "pickle", "shelve", "tempfile", "shutil", "glob",
        "threading", "multiprocessing", "subprocess", "socket", "http", "urllib",
        "urllib2", "httplib", "email", "smtplib", "xml", "html", "base64",
        "binascii", "codecs", "locale", "gettext", "argparse", "configparser",
        "ast", "tokenize", "dis", "inspect", "importlib", "pkgutil", "zipfile",
        "tarfile", "gzip", "zlib", "bz2", "lzma", "heapq", "bisect", "array",
        "queue", "asyncio", "concurrent", "__future__",
    ]
)


def _extract_dependencies(bundle: SourceBundle) -> list[DependencyItem]:
    seen: set[str] = set()
    deps: list[DependencyItem] = []
    import_re = re.compile(
        r"^\s*(?:import\s+([\w.]+)|from\s+([\w.]+)\s+import)", re.MULTILINE
    )

    for sf in bundle.files:
        if not sf.path.endswith(".py"):
            continue
        for match in import_re.finditer(sf.content):
            raw = (match.group(1) or match.group(2) or "").split(".")[0]
            if not raw or raw in seen:
                continue
            seen.add(raw)
            if raw in _STDLIB_MODULES or raw.startswith("_"):
                continue
            deps.append(DependencyItem(name=raw, version=None, source=sf.path))

    return deps


# ---------------------------------------------------------------------------
# Vulnerability scanning
# ---------------------------------------------------------------------------

def _scan_vulnerabilities(bundle: SourceBundle) -> list[VulnerabilityFinding]:
    findings: list[VulnerabilityFinding] = []

    for sf in bundle.files:
        if not sf.path.endswith(".py"):
            continue
        findings.extend(_scan_sql_injection_ast(sf))
        findings.extend(_scan_sql_injection_regex(sf))
        findings.extend(_scan_insecure_hashing(sf))
        findings.extend(_scan_hardcoded_credentials(sf))

    # Deduplicate by (file, line) keeping highest-severity
    return _dedup_findings(findings)


# --- SQL injection via AST ---

def _scan_sql_injection_ast(sf: SourceFile) -> list[VulnerabilityFinding]:
    findings: list[VulnerabilityFinding] = []
    try:
        tree = ast.parse(sf.content)
    except SyntaxError:
        # Python 2 file — handled by regex scanner
        return findings

    tainted, scopes = _interpolated_sql_assignments(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        # Match cursor.execute(...) or conn.execute(...)
        if not (
            isinstance(func, ast.Attribute)
            and func.attr in ("execute", "executemany", "executescript")
        ):
            continue

        if not node.args:
            continue

        first_arg = _unwrap_text_call(node.args[0])
        injection_type = _classify_string_injection(first_arg)
        variables = _extract_format_variables(first_arg) if injection_type else []
        if injection_type is None and isinstance(first_arg, ast.Name):
            built = tainted.get((id(scopes.get(id(node))), first_arg.id))
            if built is not None:
                value, assigned_at = built
                injection_type = "%s (built at line %d, executed via variable '%s')" % (
                    _classify_string_injection(value), assigned_at, first_arg.id)
                variables = _extract_format_variables(value)
        if injection_type is None:
            continue
        snippet = _get_source_snippet(sf.content, node.lineno)

        findings.append(
            VulnerabilityFinding(
                finding_id=str(uuid.uuid4()),
                severity=VulnerabilitySeverity.HIGH,
                confidence=ConfidenceLevel.HIGH,
                category="SQL_INJECTION",
                description=(
                    f"SQL query constructed via {injection_type}. "
                    "User-supplied data may be injected into the query."
                ),
                file_path=sf.path,
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno),
                evidence_snippet=snippet,
                remediation=(
                    "Use parameterized queries: "
                    "cursor.execute(sql, (param,)) instead of string formatting."
                ),
                variables_involved=variables,
            )
        )

    return findings


def _interpolated_sql_assignments(tree: ast.AST):
    """name = "SELECT ..." % x  (or + / .format / f-string), tracked per function scope.

    Returns ({(scope_id, name): (value_node, lineno)}, {id(call_node): scope_node}).
    Deliberately simple: no aliasing or cross-function flow, so a miss is possible
    but a hit is a real interpolated query reaching execute()."""
    tainted: dict = {}
    scopes: dict = {}
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def own_nodes(scope: ast.AST):
        """Nodes belonging to scope itself, not to functions nested inside it."""
        stack = list(ast.iter_child_nodes(scope))
        while stack:
            node = stack.pop()
            yield node
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                stack.extend(ast.iter_child_nodes(node))

    for scope in [tree, *functions]:
        for node in own_nodes(scope):
            if isinstance(node, ast.Call):
                scopes[id(node)] = scope
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                if _classify_string_injection(node.value) and _node_contains_sql_keyword(node.value):
                    tainted[(id(scope), node.targets[0].id)] = (node.value, node.lineno)
    return tainted, scopes


def _is_psycopg_sql_composition(node: ast.expr) -> bool:
    """`SQL("...")` / `sql.SQL("...")`: its .format() takes Identifier/Literal objects, not raw text."""
    if isinstance(node, ast.Call):
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        return name == "SQL"
    return False


def _unwrap_text_call(node: ast.expr) -> ast.expr:
    """conn.execute(text("..." % x)) is the idiomatic SQLAlchemy form: look inside text()."""
    if isinstance(node, ast.Call) and node.args:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        if name == "text":
            return node.args[0]
    return node


def _classify_string_injection(node: ast.expr) -> Optional[str]:
    """Return the injection type label if this node is an unsafe string construction."""
    # Binary % formatting: "SELECT ... WHERE id = %d" % value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return "% string formatting"

    # String concatenation: "SELECT ... WHERE id = '" + username + "'"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        # Check that at least one side looks like a SQL keyword string
        if _node_contains_sql_keyword(node):
            return "string concatenation"

    # f-string with variables
    if isinstance(node, ast.JoinedStr) and any(
        isinstance(v, ast.FormattedValue) for v in node.values
    ):
        return "f-string interpolation"

    # .format() call on a string (but not psycopg's sql.SQL(...).format(sql.Identifier(...)),
    # which is the library's safe way to compose identifiers)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
        and not _is_psycopg_sql_composition(node.func.value)
    ):
        return ".format() string"

    return None


def _node_contains_sql_keyword(node: ast.expr) -> bool:
    """Walk a BinOp tree looking for a string constant with a SQL keyword."""
    sql_keywords = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|WHERE|FROM)\b", re.I)
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            if sql_keywords.search(child.value):
                return True
    return False


def _extract_format_variables(node: ast.expr) -> list[str]:
    """Extract the names of variables used in format expressions."""
    names: list[str] = []
    if isinstance(node, ast.BinOp):
        for child in ast.walk(node.right if isinstance(node.op, ast.Mod) else node):
            if isinstance(child, ast.Name):
                names.append(child.id)
    elif isinstance(node, ast.JoinedStr):
        for child in ast.walk(node):
            if isinstance(child, ast.Name):
                names.append(child.id)
    return list(dict.fromkeys(names))  # deduplicated, order-preserving


# --- SQL injection via regex (Python 2 fallback) ---

_SQL_INTERP_RE = re.compile(
    r"""(conn|cursor|db)\.execute\s*\(\s*["'].*?["']\s*%\s*""",
    re.IGNORECASE | re.DOTALL,
)

_SQL_CONCAT_RE = re.compile(
    r"""(conn|cursor|db)\.execute\s*\(\s*(?:"[^"]*"|'[^']*')\s*\+""",
    re.IGNORECASE,
)

_SQL_FORMAT_STR_RE = re.compile(
    r"""(?:conn|cursor|db)\.execute\s*\(\s*["'].*?%[sd].*?["']\s*%\s*\w""",
    re.IGNORECASE | re.DOTALL,
)


_BUILT_SQL_RE = re.compile(
    r"^[ \t]*(\w+)[ \t]*=[ \t]*(?P<q>\"\"\"|\'\'\'|\"|\')(?P<body>.*?)(?P=q)[ \t]*(?P<op>%|\.format\(|\+)",
    re.M | re.S)
_SQL_WORDS_RE = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", re.I)


def _interpolated_sql_names_regex(content: str) -> dict[str, tuple[int, str]]:
    """{variable: (line, kind)} for `v = \"\"\"SELECT ...\"\"\" % x` style assignments (Python 2 fallback)."""
    out: dict[str, tuple[int, str]] = {}
    for m in _BUILT_SQL_RE.finditer(content):
        if _SQL_WORDS_RE.search(m.group("body")):
            kind = {"%": "% string formatting", "+": "string concatenation"}.get(m.group("op"), ".format() string")
            out[m.group(1)] = (content.count("\n", 0, m.start()) + 1, kind)
    return out


def _scan_sql_injection_regex(sf: SourceFile) -> list[VulnerabilityFinding]:
    """Regex-based SQL injection scanner — covers Python 2 files and additional patterns."""
    findings: list[VulnerabilityFinding] = []
    lines = sf.content.splitlines()

    patterns = [
        (_SQL_INTERP_RE, "% string formatting"),
        (_SQL_CONCAT_RE, "string concatenation"),
        (_SQL_FORMAT_STR_RE, "% format string"),
    ]

    # Also look for execute("... %d" % var) or execute("..." % var) line by line
    per_line_re = re.compile(
        r'\.execute\s*\(\s*(?:"[^"]*"|\'[^\']*\')\s*%\s*',
        re.IGNORECASE,
    )
    per_line_concat = re.compile(
        r'\.execute\s*\(\s*(?:"SELECT|\'SELECT|"UPDATE|\'UPDATE|"INSERT|\'INSERT|"DELETE|\'DELETE)',
        re.IGNORECASE,
    )

    try:
        ast.parse(sf.content)
        built_names: dict = {}   # the AST scanner tracks variable flow per scope; regex is file-wide
    except SyntaxError:
        built_names = _interpolated_sql_names_regex(sf.content)
    exec_var_re = re.compile(r"\.execute\s*\(\s*(\w+)\s*[,)]")
    for lineno, line in enumerate(lines, start=1):
        matched_type = None
        var_match = exec_var_re.search(line)
        if var_match and var_match.group(1) in built_names:
            matched_type = "%s (built at line %d, executed via variable '%s')" % (
                built_names[var_match.group(1)][1], built_names[var_match.group(1)][0], var_match.group(1))
        elif per_line_re.search(line):
            matched_type = "% string formatting"
        elif per_line_concat.search(line) and "+" in line:
            matched_type = "string concatenation"

        if matched_type:
            findings.append(
                VulnerabilityFinding(
                    finding_id=str(uuid.uuid4()),
                    severity=VulnerabilitySeverity.HIGH,
                    confidence=ConfidenceLevel.HIGH,
                    category="SQL_INJECTION",
                    description=(
                        f"SQL query constructed via {matched_type}. "
                        "User-supplied data may be injected into the query."
                    ),
                    file_path=sf.path,
                    line_start=lineno,
                    line_end=lineno,
                    evidence_snippet=line.strip(),
                    remediation=(
                        "Use parameterized queries: "
                        "cursor.execute(sql, (param,)) instead of string formatting."
                    ),
                    variables_involved=[],
                )
            )

    return findings


# --- Insecure password hashing ---

_HASH_PATTERNS = [
    (re.compile(r"hashlib\.md5\s*\(", re.I), "hashlib.md5"),
    (re.compile(r"hashlib\.sha1\s*\(", re.I), "hashlib.sha1"),
    (re.compile(r"\bmd5\s*\(\s*password", re.I), "md5(password)"),
    (re.compile(r"\bsha1\s*\(\s*password", re.I), "sha1(password)"),
]

_PASSWORD_CONTEXT_RE = re.compile(
    r"(password|passwd|pwd|hash_password|verify_password|login)", re.I
)


def _scan_insecure_hashing(sf: SourceFile) -> list[VulnerabilityFinding]:
    findings: list[VulnerabilityFinding] = []
    lines = sf.content.splitlines()

    # Collect lines that contain hash calls
    hash_lines: list[tuple[int, str, str]] = []
    for lineno, line in enumerate(lines, start=1):
        for pattern, label in _HASH_PATTERNS:
            if pattern.search(line):
                hash_lines.append((lineno, line, label))
                break

    if not hash_lines:
        return findings

    # Only flag if the file has password-related context (reduce false positives)
    file_has_password_context = _PASSWORD_CONTEXT_RE.search(sf.content) is not None

    for lineno, line, label in hash_lines:
        # Flag md5/sha1 unconditionally; for sha256 require password context
        if "sha256" in label.lower() and not file_has_password_context:
            continue

        findings.append(
            VulnerabilityFinding(
                finding_id=str(uuid.uuid4()),
                severity=VulnerabilitySeverity.HIGH,
                confidence=(
                    ConfidenceLevel.HIGH
                    if file_has_password_context
                    else ConfidenceLevel.MEDIUM
                ),
                category="INSECURE_HASH",
                description=(
                    f"Insecure hash function {label} used for password storage. "
                    "MD5 and SHA-1 are cryptographically broken and trivially reversible."
                ),
                file_path=sf.path,
                line_start=lineno,
                line_end=lineno,
                evidence_snippet=line.strip(),
                remediation=(
                    "Replace with Argon2id: "
                    "from argon2 import PasswordHasher; "
                    "ph = PasswordHasher(); ph.hash(password)"
                ),
                variables_involved=[],
            )
        )

    return findings


# --- Hardcoded credentials ---

_CREDENTIAL_NAME_RE = re.compile(
    r"(password|passwd|secret|token|api_key|credential|db_key|db_secret|admin_pass)",
    re.I,
)

_ASSIGN_RE = re.compile(
    r"""^\s*([A-Za-z_]\w*)\s*=\s*(['"])([^\'"]{3,})\2""",
    re.MULTILINE,
)


def _scan_hardcoded_credentials(sf: SourceFile) -> list[VulnerabilityFinding]:
    findings: list[VulnerabilityFinding] = []

    # Try ast-based scan first
    try:
        tree = ast.parse(sf.content)
        lines = sf.content.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                name = _target_name(target)
                if not name:
                    continue
                if not _CREDENTIAL_NAME_RE.search(name):
                    continue
                # Value must be a non-empty string literal
                if not isinstance(node.value, ast.Constant):
                    continue
                val = node.value.value
                if not isinstance(val, str) or len(val) < 3:
                    continue
                snippet = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
                findings.append(
                    VulnerabilityFinding(
                        finding_id=str(uuid.uuid4()),
                        severity=VulnerabilitySeverity.MEDIUM,
                        confidence=ConfidenceLevel.HIGH,
                        category="HARDCODED_CREDENTIAL",
                        description=(
                            f"Hardcoded credential in variable '{name}'. "
                            "Secrets must not be stored in source code."
                        ),
                        file_path=sf.path,
                        line_start=node.lineno,
                        line_end=node.lineno,
                        evidence_snippet=snippet,
                        remediation="Move credentials to environment variables.",
                        variables_involved=[name],
                    )
                )
        return findings
    except SyntaxError:
        pass

    # Regex fallback for Python 2
    lines = sf.content.splitlines()
    for match in _ASSIGN_RE.finditer(sf.content):
        name = match.group(1)
        value = match.group(3)
        if not _CREDENTIAL_NAME_RE.search(name):
            continue
        lineno = sf.content[: match.start()].count("\n") + 1
        snippet = lines[lineno - 1].strip() if lineno <= len(lines) else match.group(0).strip()
        findings.append(
            VulnerabilityFinding(
                finding_id=str(uuid.uuid4()),
                severity=VulnerabilitySeverity.MEDIUM,
                confidence=ConfidenceLevel.MEDIUM,
                category="HARDCODED_CREDENTIAL",
                description=(
                    f"Hardcoded credential in variable '{name}'. "
                    "Secrets must not be stored in source code."
                ),
                file_path=sf.path,
                line_start=lineno,
                line_end=lineno,
                evidence_snippet=snippet,
                remediation="Move credentials to environment variables.",
                variables_involved=[name],
            )
        )

    return findings


def _target_name(target: ast.expr) -> Optional[str]:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


# ---------------------------------------------------------------------------
# Unsupported construct detection
# ---------------------------------------------------------------------------

_UNSUPPORTED_IMPORTS = {
    "urllib2": "Python 2 urllib2 — use urllib.request in Python 3",
    "httplib": "Python 2 httplib — use http.client in Python 3",
    "urlparse": "Python 2 urlparse — use urllib.parse in Python 3",
    "cookielib": "Python 2 cookielib — use http.cookiejar in Python 3",
    "ConfigParser": "Python 2 ConfigParser — use configparser in Python 3",
}

_PRINT_STMT_RE = re.compile(r"^\s*print\s+[^(=\n]", re.MULTILINE)
_INT_DIV_RE = re.compile(r"[^/]/[^/=]")  # rough heuristic only


def _detect_unsupported(bundle: SourceBundle) -> list[UnsupportedConstruct]:
    constructs: list[UnsupportedConstruct] = []
    import_re = re.compile(r"^\s*import\s+([\w.]+)", re.MULTILINE)

    for sf in bundle.files:
        if not sf.path.endswith(".py"):
            continue
        lines = sf.content.splitlines()

        # Check imports
        for match in import_re.finditer(sf.content):
            mod = match.group(1).split(".")[0]
            if mod in _UNSUPPORTED_IMPORTS:
                lineno = sf.content[: match.start()].count("\n") + 1
                constructs.append(
                    UnsupportedConstruct(
                        file_path=sf.path,
                        line=lineno,
                        construct=f"import {mod}",
                        description=_UNSUPPORTED_IMPORTS[mod],
                    )
                )

        # Print statements
        for lineno, line in enumerate(lines, start=1):
            if re.match(r"^\s*print\s+[^(=\n]", line):
                constructs.append(
                    UnsupportedConstruct(
                        file_path=sf.path,
                        line=lineno,
                        construct="print statement",
                        description=(
                            "Python 2 print statement. "
                            "Use print() function in Python 3."
                        ),
                    )
                )

    return constructs


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

def _get_source_snippet(content: str, lineno: int) -> str:
    lines = content.splitlines()
    idx = lineno - 1
    if 0 <= idx < len(lines):
        return lines[idx].strip()
    return ""


def _dedup_findings(findings: list[VulnerabilityFinding]) -> list[VulnerabilityFinding]:
    """Remove duplicate (file_path, line_start, category) tuples, keeping first."""
    seen: set[tuple] = set()
    result: list[VulnerabilityFinding] = []
    for f in findings:
        key = (f.file_path, f.line_start, f.category)
        if key not in seen:
            seen.add(key)
            result.append(f)
    return result


def _collect_limitations(bundle: SourceBundle) -> list[str]:
    limitations: list[str] = []
    for sf in bundle.files:
        if sf.path.endswith(".py"):
            try:
                ast.parse(sf.content)
            except SyntaxError as exc:
                limitations.append(
                    f"{sf.path}: Python 2 syntax prevents full AST analysis "
                    f"(SyntaxError at line {exc.lineno}). Regex fallback used."
                )
    if not _SQLGLOT_AVAILABLE:
        limitations.append(
            "sqlglot not available — SQL schema parsed with regex fallback."
        )
    return limitations


def _is_supported(bundle: SourceBundle) -> bool:
    """Return True if the bundle contains at least one Python or SQL file."""
    for sf in bundle.files:
        if sf.path.endswith(".py") or sf.path.endswith(".sql"):
            return True
    return False
