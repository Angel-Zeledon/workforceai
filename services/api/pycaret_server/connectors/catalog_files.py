"""Gallery entries of the file formats (uploads and links, not connections).

They are not registered drivers: choosing one opens the file dialog with the options of that
format. Every file is normalised to CSV at ingest (see ``formats.py``).
"""

from __future__ import annotations

from pycaret_server.connectors.spec import ConnectorSpec, Field

_BROWSE = frozenset({"browse"})

_DELIM = Field("delimiter", "select", options=("", "comma", "semicolon", "tab", "pipe"))
_ENC = Field("encoding", "select", options=("", "utf-8", "cp1252", "latin-1", "utf-16"))
_DEC = Field("decimal", "select", options=("", ".", ","))
_HEADER = Field("header_row", "number", default="1")
_SHEET = Field("sheet_name", "text")
_MEMBER = Field("member", "text", advanced=True)
_RECORD = Field("record_path", "text", placeholder="data.items", advanced=True)


def _file(kind: str, label: str, badge: str, fmt: str, options: tuple[Field, ...], **kw: object) -> ConnectorSpec:
    return ConnectorSpec(
        kind, label, "files", badge, options=options, secret="none", capabilities=_BROWSE,
        docs="files", upload_format=fmt, **kw,  # type: ignore[arg-type]
    )


SPECS: tuple[ConnectorSpec, ...] = (
    _file("file_csv", "CSV", "CSV", "csv", (_DELIM, _ENC, _DEC, _HEADER, _MEMBER),
          note="Delimiter, encoding and decimal mark are detected; change them if the preview is wrong."),
    _file("file_tsv", "TSV", "TSV", "tsv", (_ENC, _DEC, _HEADER, _MEMBER)),
    _file("file_excel", "Excel (.xlsx, .xlsm, .xls)", "XLS", "excel", (_SHEET, _HEADER, _MEMBER),
          module="xlrd", package="xlrd", extra="excel-legacy", license="BSD-3-Clause",
          note="Legacy .xls needs the optional xlrd package."),
    _file("file_ods", "OpenDocument (.ods)", "ODS", "ods", (_SHEET, _HEADER)),
    _file("file_json", "JSON", "JSON", "json", (_RECORD, _MEMBER)),
    _file("file_jsonl", "JSON Lines", "JSL", "jsonl", (_MEMBER,)),
    _file("file_parquet", "Parquet", "PQ", "parquet", (_MEMBER,)),
    _file("file_avro", "Avro", "AVR", "avro", (_MEMBER,), module="fastavro", package="fastavro",
          extra="avro", license="MIT"),
    _file("file_orc", "ORC", "ORC", "orc", (_MEMBER,)),
    _file("file_xml", "XML (simple tables)", "XML", "xml", (_RECORD,)),
    _file("file_url", "Link (HTTPS)", "URL", "url", (_SHEET, _HEADER),
          note="A public or shared link to a file in any of the formats above."),
    ConnectorSpec("file_bucket", "Bucket (S3, GCS, Azure)", "files", "BKT", secret="none",
                  capabilities=_BROWSE, docs="files",
                  note="Opens the cloud storage connections: pick a file or a folder."),
)
