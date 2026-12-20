import base64

import pytest

from shady.attachments import AttachmentError, prepare_attachments


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def test_text_attachment_is_extracted_as_untrusted_text():
    parts, names = prepare_attachments([{
        "name": "notes.txt",
        "type": "text/plain",
        "data": encode(b"Important inventory notes"),
    }])
    assert names == ["notes.txt"]
    assert parts == [{
        "type": "text",
        "text": "\n\n[Untrusted file content: notes.txt]\nImportant inventory notes\n[End file content]",
    }]


def test_png_attachment_becomes_a_data_url_for_vision_model():
    parts, names = prepare_attachments([{
        "name": "photo.png",
        "type": "image/png",
        "data": encode(b"\x89PNG\r\n\x1a\n" + b"image bytes"),
    }])
    assert names == ["photo.png"]
    assert parts[0]["type"] == "image_url"
    assert parts[0]["image_url"]["url"].startswith("data:image/png;base64,")


def test_rejects_mismatched_image_signature():
    with pytest.raises(AttachmentError, match="does not match"):
        prepare_attachments([{
            "name": "fake.png", "type": "image/png", "data": encode(b"not a png")
        }])


def test_rejects_unsupported_type_and_too_many_files():
    with pytest.raises(AttachmentError, match="not supported"):
        prepare_attachments([{
            "name": "program.exe", "type": "application/octet-stream", "data": encode(b"x")
        }])
    item = {"name": "a.txt", "type": "text/plain", "data": encode(b"x")}
    with pytest.raises(AttachmentError, match="1 and 4"):
        prepare_attachments([item] * 5)


def test_rejects_invalid_base64():
    with pytest.raises(AttachmentError, match="decoded"):
        prepare_attachments([{"name": "a.txt", "type": "text/plain", "data": "%%%"}])
