"""Deterministic SQLite -> PostgreSQL schema translation (no LLM).

Each rule exists to preserve observable legacy behaviour and is reported so the
resurrection report can list it as a database compatibility note.
"""
from __future__ import annotations

from pydantic import BaseModel

import sqlglot
from sqlglot import exp


class TranslationNote(BaseModel):
    table: str
    column: str
    rule: str
    detail: str


class SchemaTranslation(BaseModel):
    postgres_sql: str
    notes: list[TranslationNote]


FLOAT_TYPES = {exp.DataType.Type.FLOAT, exp.DataType.Type.DOUBLE, exp.DataType.Type.DECIMAL}


def _is_now_default(node: exp.Expression) -> bool:
    text = node.sql(dialect="sqlite").lower().replace(" ", "")
    return text in ("datetime('now')", "(datetime('now'))", "current_timestamp")


def translate_schema(sqlite_sql: str) -> SchemaTranslation:
    notes: list[TranslationNote] = []
    statements = []
    for stmt in sqlglot.parse(sqlite_sql, read="sqlite"):
        if stmt is None:
            continue
        if not isinstance(stmt, exp.Create) or stmt.args.get("kind", "").upper() != "TABLE":
            statements.append(stmt.sql(dialect="postgres"))
            continue
        table = stmt.this.this.name if isinstance(stmt.this, exp.Schema) else stmt.this.name
        for col in stmt.find_all(exp.ColumnDef):
            name = col.name
            kind = col.args.get("kind")
            constraints = col.args.get("constraints") or []
            is_pk = any(isinstance(c.args.get("kind"), exp.PrimaryKeyColumnConstraint) for c in constraints)
            if kind is not None and kind.this in FLOAT_TYPES and kind.sql(dialect="sqlite").upper().startswith("REAL"):
                col.set("kind", exp.DataType.build("DOUBLE PRECISION", dialect="postgres"))
                notes.append(TranslationNote(table=table, column=name, rule="REAL->DOUBLE PRECISION",
                             detail="SQLite REAL is an 8-byte IEEE float; PostgreSQL REAL is 4 bytes and would change stored values."))
            if is_pk and kind is not None and kind.this in (exp.DataType.Type.INT, exp.DataType.Type.BIGINT):
                constraints.insert(0, exp.ColumnConstraint(kind=exp.GeneratedAsIdentityColumnConstraint(this=False)))
                notes.append(TranslationNote(table=table, column=name, rule="INTEGER PRIMARY KEY->IDENTITY",
                             detail="SQLite assigns rowids 1,2,3... when id is omitted; BY DEFAULT AS IDENTITY reproduces that and still accepts explicit ids."))
            for c in constraints:
                default = c.args.get("kind")
                if isinstance(default, exp.DefaultColumnConstraint) and _is_now_default(default.this):
                    default.set("this", sqlglot.parse_one(
                        "TO_CHAR(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')", read="postgres"))
                    notes.append(TranslationNote(table=table, column=name, rule="datetime('now')->TO_CHAR(NOW())",
                                 detail="Keeps the legacy TEXT format 'YYYY-MM-DD HH:MM:SS' in UTC."))
        statements.append(stmt.sql(dialect="postgres", pretty=True))
    return SchemaTranslation(postgres_sql=";\n\n".join(statements) + ";\n", notes=notes)
