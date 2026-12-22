from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_spreadsheet_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in generated exports."""
    if not isinstance(value, str):
        return value
    if value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def sanitize_export_rows(rows: list[list[Any]]) -> list[list[Any]]:
    """Neutralize formula injection across all cells of a tabular export."""
    return [[sanitize_spreadsheet_cell(cell) for cell in row] for row in rows]
