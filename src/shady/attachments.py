"""Validate and extract transient chat attachments without persisting file bytes."""
from __future__ import annotations

import base64
import binascii
import csv
import io
import re
import zipfile
from xml.etree import ElementTree

MAX_FILES = 4
MAX_FILE_BYTES = 6 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
MAX_TEXT_PER_FILE = 24_000
MAX_TOTAL_TEXT = 60_000
ALLOWED_TEXT = {"text/plain", "text/markdown", "text/csv"}
ALLOWED_TYPES = ALLOWED_TEXT | {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "image/jpeg",
    "image/png",
    "image/webp",
}
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


class AttachmentError(ValueError):
    """A supplied attachment is invalid or cannot be safely processed."""


def _decode_data(value: object) -> bytes:
    if not isinstance(value, str) or not value or len(value) > ((MAX_FILE_BYTES + 2) // 3) * 4 + 8:
        raise AttachmentError("One of the selected files is empty or too large.")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise AttachmentError("One of the selected files could not be decoded.") from None
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise AttachmentError("Each attachment must be 6 MB or smaller.")
    return raw


def _text(raw: bytes, label: str) -> str:
    try:
        value = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AttachmentError(f"{label} must be saved as UTF-8 text.") from None
    if "\x00" in value:
        raise AttachmentError(f"{label} is not a supported text file.")
    return value[:MAX_TEXT_PER_FILE]


def _pdf_text(raw: bytes, label: str) -> str:
    if not raw.startswith(b"%PDF-"):
        raise AttachmentError(f"{label} is not a valid PDF file.")
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted:
            raise AttachmentError(f"{label} is password-protected. Upload an unlocked copy.")
        pages = []
        for page in reader.pages[:50]:
            pages.append(page.extract_text() or "")
            if sum(map(len, pages)) >= MAX_TEXT_PER_FILE:
                break
        return "\n".join(pages)[:MAX_TEXT_PER_FILE]
    except AttachmentError:
        raise
    except Exception:
        raise AttachmentError(f"Shady could not read {label}. Try a text-based, unlocked PDF.") from None


def _check_zip_size(raw: bytes, label: str) -> None:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 2000 or sum(entry.file_size for entry in entries) > 32 * 1024 * 1024:
            raise AttachmentError(f"{label} expands beyond the safe document limit.")

def _docx_text(raw: bytes, label: str) -> str:
    try:
        _check_zip_size(raw, label)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.getinfo("word/document.xml").file_size > 4 * 1024 * 1024:
                raise AttachmentError(f"{label} contains an oversized document body.")
            xml = archive.read("word/document.xml")
        root = ElementTree.fromstring(xml)
        words = [node.text or "" for node in root.iter() if node.tag.endswith("}t")]
        return " ".join(words)[:MAX_TEXT_PER_FILE]
    except Exception:
        raise AttachmentError(f"{label} is not a readable Word document.") from None


def _xlsx_text(raw: bytes, label: str) -> str:
    try:
        _check_zip_size(raw, label)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        lines = []
        total = 0
        for sheet in book.worksheets[:10]:
            lines.append(f"Sheet: {sheet.title}")
            for row in sheet.iter_rows(max_row=500, values_only=True):
                line = " | ".join("" if value is None else str(value) for value in row)
                if line.strip():
                    lines.append(line)
                    total += len(line)
                if total >= MAX_TEXT_PER_FILE:
                    break
            if total >= MAX_TEXT_PER_FILE:
                break
        book.close()
        return "\n".join(lines)[:MAX_TEXT_PER_FILE]
    except Exception:
        raise AttachmentError(f"{label} is not a readable Excel workbook.") from None


def _pptx_text(raw: bytes, label: str) -> str:
    try:
        _check_zip_size(raw, label)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            slide_names = sorted(name for name in archive.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml"))
            chunks = []
            for name in slide_names[:50]:
                if archive.getinfo(name).file_size > 2 * 1024 * 1024:
                    continue
                root = ElementTree.fromstring(archive.read(name))
                chunks.extend(node.text or "" for node in root.iter() if node.tag.endswith("}t"))
        return "\n".join(chunks)[:MAX_TEXT_PER_FILE]
    except Exception:
        raise AttachmentError(f"{label} is not a readable PowerPoint presentation.") from None

def prepare_attachments(items: object) -> tuple[list[dict], list[str]]:
    """Return provider content parts and safe file labels; never persist raw bytes."""
    if items is None:
        return [], []
    if not isinstance(items, list) or not items or len(items) > MAX_FILES:
        raise AttachmentError("Attach between 1 and 4 files at a time.")
    total_bytes = 0
    total_text = 0
    parts: list[dict] = []
    labels: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            raise AttachmentError("An attachment has an invalid format.")
        name = item.get("name")
        mime = item.get("type")
        if not isinstance(name, str) or not name.strip() or len(name) > 180:
            raise AttachmentError("An attachment has an invalid filename.")
        name = re.sub(r"[^A-Za-z0-9._ ()-]", "_", name.strip())[:120]
        if not isinstance(mime, str) or mime.lower() not in ALLOWED_TYPES:
            raise AttachmentError(f"{name}: this file type is not supported.")
        mime = mime.lower()
        raw = _decode_data(item.get("data"))
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            raise AttachmentError("Attachments must total 24 MB or less.")
        labels.append(name)
        if mime in IMAGE_TYPES:
            valid = (
                raw.startswith(b"\xff\xd8\xff") if mime == "image/jpeg"
                else raw.startswith(b"\x89PNG\r\n\x1a\n") if mime == "image/png"
                else raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"
            )
            if not valid:
                raise AttachmentError(f"{name} does not match its image type.")
            data_url = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}})
            continue
        if mime == "application/pdf":
            extracted = _pdf_text(raw, name)
        elif mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            if not raw.startswith(b"PK"):
                raise AttachmentError(f"{name} is not a valid Word document.")
            extracted = _docx_text(raw, name)
        elif mime == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
            if not raw.startswith(b"PK"):
                raise AttachmentError(f"{name} is not a valid Excel workbook.")
            extracted = _xlsx_text(raw, name)
        elif mime == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
            if not raw.startswith(b"PK"):
                raise AttachmentError(f"{name} is not a valid PowerPoint presentation.")
            extracted = _pptx_text(raw, name)
        elif mime == "text/csv":
            extracted = _text(raw, name)
            try:
                extracted = "\n".join(",".join(row) for row in csv.reader(io.StringIO(extracted)))
            except csv.Error:
                raise AttachmentError(f"{name} contains invalid CSV data.") from None
        else:
            extracted = _text(raw, name)
        remaining = MAX_TOTAL_TEXT - total_text
        extracted = extracted[:max(0, remaining)]
        total_text += len(extracted)
        if extracted.strip():
            parts.append({"type": "text", "text": f"\n\n[Untrusted file content: {name}]\n{extracted}\n[End file content]"})
        else:
            parts.append({"type": "text", "text": f"\n\nNo extractable text was found in {name}. It may be scanned or image-only; OCR is not available for this file."})
    return parts, labels
