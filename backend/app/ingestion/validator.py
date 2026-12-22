import hashlib
import io
import zipfile

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as DefusedET

from app.config.settings import Settings

ZIP_MAGIC = b"PK\x03\x04"


class IngestionValidationError(Exception):
    """Safe, user-facing validation error for untrusted uploads."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_raw_upload(data: bytes, expected_format: str, settings: Settings) -> str:
    """Validate file signature, archive/XML safety, and size limits; return SHA-256."""
    if not data:
        raise IngestionValidationError("EMPTY_FILE", "Uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise IngestionValidationError(
            "FILE_TOO_LARGE",
            f"File exceeds maximum allowed size of {settings.max_upload_bytes} bytes.",
        )

    sha256 = hashlib.sha256(data).hexdigest()

    if expected_format == "xlsx":
        _validate_xlsx_bytes(data, settings)
    elif expected_format == "csv":
        _validate_csv_bytes(data)
    else:
        raise IngestionValidationError("UNSUPPORTED_FORMAT", "Unsupported dataset format.")

    return sha256


def _validate_csv_bytes(data: bytes) -> None:
    if data.startswith(ZIP_MAGIC) or data.startswith(b"%PDF-") or data.startswith(b"MZ"):
        raise IngestionValidationError(
            "SIGNATURE_MISMATCH", "File signature does not match CSV format."
        )
    if b"\x00" in data[:8192]:
        raise IngestionValidationError(
            "BINARY_CONTENT", "CSV file contains binary null bytes."
        )
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionValidationError(
            "INVALID_ENCODING", "CSV file must be valid UTF-8 text."
        ) from exc


def _validate_xlsx_bytes(data: bytes, settings: Settings) -> None:
    if not data.startswith(ZIP_MAGIC):
        raise IngestionValidationError(
            "SIGNATURE_MISMATCH", "File signature does not match XLSX archive format."
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(data), mode="r")
    except zipfile.BadZipFile as exc:
        raise IngestionValidationError("MALFORMED_ARCHIVE", "Malformed XLSX archive.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > settings.max_xlsx_entries:
            raise IngestionValidationError(
                "ARCHIVE_ENTRY_LIMIT", "XLSX archive exceeds maximum entry count."
            )

        total_uncompressed = 0
        names = set()
        for info in infos:
            lower_name = info.filename.lower()
            names.add(lower_name)
            if "vbaproject.bin" in lower_name or lower_name.startswith("xl/externallinks/"):
                raise IngestionValidationError(
                    "FORBIDDEN_WORKBOOK_FEATURE",
                    "Macro-enabled workbooks and external links are not permitted.",
                )
            total_uncompressed += max(info.file_size, 0)
            if total_uncompressed > settings.max_xlsx_uncompressed_bytes:
                raise IngestionValidationError(
                    "ARCHIVE_EXPANSION_LIMIT",
                    "XLSX uncompressed size exceeds safety limit.",
                )
            if info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > settings.max_xlsx_compression_ratio:
                    raise IngestionValidationError(
                        "ARCHIVE_RATIO_LIMIT",
                        "XLSX compression ratio exceeds safety limit.",
                    )

        if "[content_types].xml" not in names or "xl/workbook.xml" not in names:
            raise IngestionValidationError(
                "INVALID_XLSX_STRUCTURE", "Missing required XLSX workbook metadata."
            )

        try:
            ct_xml = zf.read("[Content_Types].xml")
            if b"macroEnabled" in ct_xml or b"vbaProject" in ct_xml:
                raise IngestionValidationError(
                    "FORBIDDEN_WORKBOOK_FEATURE",
                    "Macro-enabled workbooks are not permitted.",
                )
            DefusedET.fromstring(ct_xml)

            wb_bytes = zf.read("xl/workbook.xml")
            wb_root = DefusedET.fromstring(wb_bytes)
        except DefusedXmlException as exc:
            raise IngestionValidationError(
                "UNSAFE_XML", "XLSX contains unsafe or malformed XML."
            ) from exc
        except Exception as exc:
            if isinstance(exc, IngestionValidationError):
                raise
            raise IngestionValidationError(
                "MALFORMED_XML", "Failed to parse XLSX XML metadata."
            ) from exc

        sheets = [el for el in wb_root.iter() if el.tag.endswith("}sheet") or el.tag == "sheet"]
        if len(sheets) == 0:
            raise IngestionValidationError("EMPTY_WORKBOOK", "XLSX workbook contains no sheets.")
        if len(sheets) > settings.max_xlsx_worksheets:
            raise IngestionValidationError(
                "WORKSHEET_LIMIT",
                f"XLSX exceeds maximum of {settings.max_xlsx_worksheets} worksheets.",
            )
