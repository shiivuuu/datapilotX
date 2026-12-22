import re
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pandas as pd

from app.config.settings import Settings
from app.ingestion.validator import IngestionValidationError

_CURRENCY_RE = re.compile(r"([$€£¥₹])")
_UNIT_RE = re.compile(
    r"^\s*[-+]?\d+(?:[.,]\d+)?\s*(kg|g|lb|lbs|usd|eur|gbp|km|mi|m|cm|ms|s|%)\s*$",
    re.IGNORECASE,
)


def parse_and_profile(
    data: bytes,
    file_format: str,
    settings: Settings,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse CSV/XLSX in an isolated temp directory and return normalized rows + profile."""
    deadline = time.monotonic() + settings.parser_timeout_seconds
    with tempfile.TemporaryDirectory(prefix="datapilotx_parse_") as tmp_dir:
        tmp_path = Path(tmp_dir) / f"input.{file_format}"
        tmp_path.write_bytes(data)

        if file_format == "csv":
            df = _parse_csv(tmp_path, settings)
        elif file_format == "xlsx":
            df = _parse_xlsx(tmp_path, settings, deadline)
        else:
            raise IngestionValidationError("UNSUPPORTED_FORMAT", "Unsupported dataset format.")

    if len(df.columns) == 0:
        raise IngestionValidationError("EMPTY_DATASET", "Dataset contains no columns.")
    if len(df.columns) > settings.max_dataset_columns:
        raise IngestionValidationError(
            "COLUMN_LIMIT",
            f"Dataset exceeds maximum of {settings.max_dataset_columns} columns.",
        )
    if len(df) > settings.max_dataset_rows:
        raise IngestionValidationError(
            "ROW_LIMIT",
            f"Dataset exceeds maximum of {settings.max_dataset_rows} rows.",
        )

    profile = _profile_dataframe(df)
    normalized_rows: list[dict[str, Any]] = df.where(pd.notna(df), None).to_dict(orient="records")
    return normalized_rows, profile


def _parse_csv(path: Path, settings: Settings) -> pd.DataFrame:
    try:
        df = pd.read_csv(
            path,
            nrows=settings.max_dataset_rows + 1,
            encoding="utf-8-sig",
        )
    except Exception as exc:
        raise IngestionValidationError("MALFORMED_CSV", "Unable to parse CSV file.") from exc
    return df


def _parse_xlsx(path: Path, settings: Settings, deadline: float) -> pd.DataFrame:
    wb = None
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if not wb.sheetnames:
            raise IngestionValidationError("EMPTY_WORKBOOK", "XLSX workbook contains no sheets.")
        ws = wb[wb.sheetnames[0]]

        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if header_row is None:
            raise IngestionValidationError("EMPTY_DATASET", "Worksheet is empty.")

        headers = [
            str(cell).strip() if cell is not None and str(cell).strip() else f"column_{idx + 1}"
            for idx, cell in enumerate(header_row)
        ]
        if len(headers) > settings.max_dataset_columns:
            raise IngestionValidationError(
                "COLUMN_LIMIT",
                f"Dataset exceeds maximum of {settings.max_dataset_columns} columns.",
            )

        data_rows: list[list[Any]] = []
        for idx, row in enumerate(rows_iter):
            if idx % 500 == 0 and time.monotonic() > deadline:
                raise IngestionValidationError(
                    "PROCESSING_TIMEOUT", "Dataset parsing exceeded time limit."
                )
            if idx >= settings.max_dataset_rows:
                raise IngestionValidationError(
                    "ROW_LIMIT",
                    f"Dataset exceeds maximum of {settings.max_dataset_rows} rows.",
                )
            padded = list(row[: len(headers)])
            if len(padded) < len(headers):
                padded.extend([None] * (len(headers) - len(padded)))
            data_rows.append(padded)

        return pd.DataFrame(data_rows, columns=headers)
    except IngestionValidationError:
        raise
    except Exception as exc:
        raise IngestionValidationError("MALFORMED_XLSX", "Unable to parse XLSX worksheet.") from exc
    finally:
        if wb is not None:
            wb.close()


def _infer_column_type(series: pd.Series) -> str:
    non_null = series.dropna()
    if len(non_null) == 0:
        return "empty"
    if pd.api.types.is_bool_dtype(non_null):
        return "boolean"
    if pd.api.types.is_integer_dtype(non_null):
        return "integer"
    if pd.api.types.is_float_dtype(non_null):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(non_null):
        return "datetime"

    # Attempt datetime parsing on string columns
    if pd.api.types.is_object_dtype(non_null) or pd.api.types.is_string_dtype(non_null):
        sample = non_null.astype(str).head(50)
        parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.8:
            return "datetime"
    return "string"


def _detect_unit_inconsistency(series: pd.Series) -> str | None:
    non_null = series.dropna()
    if len(non_null) == 0 or pd.api.types.is_numeric_dtype(non_null):
        return None
    str_vals = non_null.astype(str).head(500)
    currencies = set()
    units = set()
    for val in str_vals:
        for match in _CURRENCY_RE.findall(val):
            currencies.add(match)
        unit_match = _UNIT_RE.match(val)
        if unit_match:
            units.add(unit_match.group(1).lower())
    if len(currencies) > 1:
        return f"Mixed currency symbols detected: {sorted(currencies)}"
    if len(units) > 1:
        return f"Mixed unit suffixes detected: {sorted(units)}"
    return None


def _profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    row_count = int(len(df))
    column_count = int(len(df.columns))
    duplicate_row_count = int(df.duplicated().sum()) if row_count > 0 else 0

    columns_profile: list[dict[str, Any]] = []
    unit_inconsistencies: list[dict[str, str]] = []

    for col_name in df.columns:
        series = df[col_name]
        inferred_type = _infer_column_type(series)
        missing_count = int(series.isna().sum())
        distinct_count = int(series.nunique(dropna=True))

        col_entry: dict[str, Any] = {
            "name": str(col_name),
            "inferred_type": inferred_type,
            "missing_count": missing_count,
            "distinct_count": distinct_count,
        }

        if inferred_type in ("integer", "float"):
            numeric_s = pd.to_numeric(series, errors="coerce").dropna()
            if len(numeric_s) > 0:
                col_entry["numeric_summary"] = {
                    "min": float(numeric_s.min()),
                    "max": float(numeric_s.max()),
                    "mean": float(numeric_s.mean()),
                    "median": float(numeric_s.median()),
                    "std": float(numeric_s.std(ddof=1)) if len(numeric_s) > 1 else 0.0,
                    "q25": float(np.quantile(numeric_s, 0.25)),
                    "q75": float(np.quantile(numeric_s, 0.75)),
                }
        elif inferred_type == "datetime":
            dt_s = pd.to_datetime(series, errors="coerce", format="mixed").dropna()
            if len(dt_s) > 0:
                col_entry["date_range"] = {
                    "min_date": dt_s.min().isoformat(),
                    "max_date": dt_s.max().isoformat(),
                }
        else:
            top_counts = series.dropna().astype(str).value_counts().head(5)
            col_entry["top_values"] = [
                {"value": str(k), "count": int(v)} for k, v in top_counts.items()
            ]

        inconsistency = _detect_unit_inconsistency(series)
        if inconsistency:
            col_entry["unit_inconsistency"] = inconsistency
            unit_inconsistencies.append({"column": str(col_name), "detail": inconsistency})

        columns_profile.append(col_entry)

    return {
        "row_count": row_count,
        "column_count": column_count,
        "duplicate_row_count": duplicate_row_count,
        "columns": columns_profile,
        "unit_inconsistencies": unit_inconsistencies,
    }
