"""AST-based policy for read-only Microsoft Fabric T-SQL."""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from fabric_inspector.errors import LimitExceededError, SqlValidationError

_BLOCKED_NODE_NAMES = frozenset(
    {
        "Alter",
        "Analyze",
        "Attach",
        "Cache",
        "Commit",
        "Copy",
        "Create",
        "Delete",
        "Deny",
        "Detach",
        "Drop",
        "Execute",
        "Grant",
        "Insert",
        "Into",
        "Kill",
        "Load",
        "Lock",
        "Merge",
        "Pragma",
        "Procedure",
        "Refresh",
        "Rename",
        "Replace",
        "Revoke",
        "Rollback",
        "Set",
        "Transaction",
        "TruncateTable",
        "Uncache",
        "Update",
        "Use",
    }
)
_BLOCKED_FUNCTIONS = frozenset(
    {
        "OPENROWSET",
        "OPENQUERY",
        "OPENDATASOURCE",
        "XP_CMDSHELL",
    }
)


@dataclass(frozen=True)
class ValidatedSql:
    """Validated and safely bounded SQL ready for execution."""

    statement_type: str
    normalized_query: str
    max_rows: int | None
    referenced_object_count: int
    warnings: tuple[str, ...]


class SqlGuard:
    """Validate one T-SQL statement with a fail-closed AST policy."""

    def __init__(
        self,
        *,
        max_rows: int,
        max_query_characters: int,
        max_referenced_objects: int,
    ) -> None:
        self._max_rows = max_rows
        self._max_query_characters = max_query_characters
        self._max_referenced_objects = max_referenced_objects

    def validate(self, query: str, *, requested_max_rows: int | None = None) -> ValidatedSql:
        """Parse, inspect and bound a single read-only T-SQL statement."""
        sql = query.strip()
        if not sql:
            raise SqlValidationError("SQL query is empty")
        if len(sql) > self._max_query_characters:
            raise LimitExceededError(
                f"SQL query exceeds the {self._max_query_characters}-character limit"
            )
        row_limit = min(requested_max_rows or self._max_rows, self._max_rows)

        try:
            statements = [item for item in sqlglot.parse(sql, read="tsql") if item is not None]
        except ParseError as exc:
            raise SqlValidationError("SQL query could not be parsed as T-SQL") from exc
        if len(statements) != 1:
            raise SqlValidationError("Exactly one SQL statement is allowed")
        tree = statements[0]
        statement_type = self._statement_type(tree)
        self._reject_blocked_nodes(tree)
        referenced_object_count = self._validate_references(tree)

        warnings: list[str] = []
        applied_limit: int | None = None
        bounded_tree = tree.copy()
        if isinstance(bounded_tree, exp.Query):
            applied_limit = row_limit
            current_limit = bounded_tree.args.get("limit")
            if current_limit is not None:
                expression = current_limit.args.get("expression")
                if not isinstance(expression, exp.Literal) or not expression.is_int:
                    raise SqlValidationError("Dynamic or non-integer row limits are not allowed")
                if int(expression.this) <= row_limit:
                    applied_limit = int(expression.this)
                else:
                    bounded_tree = bounded_tree.limit(row_limit)
                    warnings.append(f"Row limit was reduced to {row_limit}")
            else:
                bounded_tree = bounded_tree.limit(row_limit)
                warnings.append(f"Row limit {row_limit} was applied")

        normalized = bounded_tree.sql(dialect="tsql", comments=False, pretty=False)
        self._validate_round_trip(normalized, statement_type)
        return ValidatedSql(
            statement_type=statement_type,
            normalized_query=normalized,
            max_rows=applied_limit,
            referenced_object_count=referenced_object_count,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _statement_type(tree: exp.Expression) -> str:
        if isinstance(tree, exp.Query):
            return "SELECT"
        if isinstance(tree, exp.Describe):
            return "DESCRIBE"
        if isinstance(tree, exp.Command) and str(tree.this).upper() == "SHOW":
            return "SHOW"
        raise SqlValidationError("Only SELECT, WITH, SHOW and DESCRIBE statements are allowed")

    @staticmethod
    def _reject_blocked_nodes(tree: exp.Expression) -> None:
        for node in tree.walk():
            name = type(node).__name__
            if name in _BLOCKED_NODE_NAMES:
                raise SqlValidationError(f"SQL operation '{name}' is not allowed")
            if isinstance(node, exp.Command) and node is not tree:
                raise SqlValidationError("Nested SQL commands are not allowed")
            if isinstance(node, exp.Anonymous):
                function_name = str(node.this).upper()
                if function_name in _BLOCKED_FUNCTIONS:
                    raise SqlValidationError(
                        f"External or administrative function '{function_name}' is not allowed"
                    )

    def _validate_references(self, tree: exp.Expression) -> int:
        cte_names = {
            cte.alias_or_name.casefold() for cte in tree.find_all(exp.CTE) if cte.alias_or_name
        }
        references: set[tuple[str, str]] = set()
        for table in tree.find_all(exp.Table):
            if table.catalog or isinstance(table.this, exp.Dot):
                raise SqlValidationError(
                    "Cross-database and four-part object references are not allowed"
                )
            if not table.db and table.name.casefold() in cte_names:
                continue
            references.add((table.db.casefold(), table.name.casefold()))
        if len(references) > self._max_referenced_objects:
            raise LimitExceededError(
                "SQL query references more objects than the configured maximum"
            )
        return len(references)

    @staticmethod
    def _validate_round_trip(normalized: str, statement_type: str) -> None:
        try:
            reparsed = [item for item in sqlglot.parse(normalized, read="tsql") if item is not None]
        except ParseError as exc:
            raise SqlValidationError("Validated SQL could not be rendered safely") from exc
        if len(reparsed) != 1:
            raise SqlValidationError("Validated SQL did not remain a single statement")
        if SqlGuard._statement_type(reparsed[0]) != statement_type:
            raise SqlValidationError("Validated SQL changed statement type during rendering")
