import base64
import json
from unittest.mock import MagicMock, patch

from shady.local_dream import picture


def test_local_dream_stream(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    event = {"type": "complete", "width": 1, "height": 1, "channels": 3,
             "image": base64.b64encode(b"abc").decode()}
    with patch("shady.local_dream.requests.Session") as factory:
        session = factory.return_value.__enter__.return_value
        response = session.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"event: complete", b"data: " + json.dumps(event).encode()]
        status, result = picture({"prompt": "cat"}, edit=False)
        assert status == 200
        assert result["image"].startswith("data:image/png;base64,iVBOR")
        assert session.post.call_args.kwargs["json"]["steps"] == 20
        assert session.post.call_args.kwargs["headers"]["Accept"] == "text/event-stream"
        assert session.trust_env is False



def test_explicit_exclusions_become_negative_prompt(monkeypatch):
    from shady.local_dream import _negative_prompt

    prompt = "A green apple orchard, no people, animals, or buildings; clear blue sky without clouds."
    assert _negative_prompt(prompt) == "people, animals, buildings, clouds"


def test_negative_prompt_is_sent_to_local_dream(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    event = {"type": "complete", "width": 1, "height": 1, "channels": 3,
             "image": base64.b64encode(b"abc").decode()}
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: " + json.dumps(event).encode()]
        status, _ = picture(
            {"prompt": "A green apple orchard, no people, animals, or buildings; clear blue sky without clouds."},
            edit=False,
        )
        assert status == 200
        fields = factory.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        assert fields["negative_prompt"] == "people, animals, buildings, clouds"

def test_reject_public_host(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "8.8.8.8")
    assert picture({"prompt": "cat"}, edit=False)[0] == 503


def test_mask_preserves_original_pixels(monkeypatch):
    import io
    from PIL import Image
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    def encode(image):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode()
    original = Image.new("RGB", (2, 1), (255, 0, 0))
    mask = Image.new("L", (2, 1), 0)
    mask.putpixel((1, 0), 255)
    event = {"type": "complete", "width": 2, "height": 1, "channels": 3,
             "image": base64.b64encode(bytes([0, 0, 255] * 2)).decode()}
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: " + json.dumps(event).encode()]
        status, result = picture({"prompt": "beach", "photo": encode(original), "mask": encode(mask)}, edit=True)
        assert status == 200, result
        fields = factory.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        sent_mask = Image.open(io.BytesIO(base64.b64decode(fields["mask"])))
        assert [sent_mask.getpixel((x, 0)) for x in range(2)] == [0, 255]
        output = Image.open(io.BytesIO(base64.b64decode(result["image"].split(",")[1])))
        assert output.getpixel((0, 0)) == (255, 0, 0)
        assert output.getpixel((1, 0)) == (0, 0, 255)


def test_network_diagnostics(monkeypatch):
    import requests
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    for error, expected_status, message in [
        (requests.Timeout(), 504, "timed out"),
        (requests.ConnectionError(), 502, "connection failed"),
        (requests.RequestException(), 502, "network request failed"),
    ]:
        with patch("shady.local_dream.requests.Session") as factory:
            factory.return_value.__enter__.return_value.post.side_effect = error
            status, result = picture({"prompt": "cat"}, edit=False)
            assert status == expected_status
            assert message in result["error"]


def test_http_diagnostic(monkeypatch):
    import requests
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    upstream = requests.Response()
    upstream.status_code = 503
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.raise_for_status.side_effect = requests.HTTPError(response=upstream)
        status, result = picture({"prompt": "cat"}, edit=False)
        assert status == 502
        assert "HTTP 503" in result["error"]


def test_invalid_stream_diagnostic(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: invalid-json"]
        status, result = picture({"prompt": "cat"}, edit=False)
        assert status == 502
        assert "invalid image data" in result["error"]


def test_edit_and_generation_read_timeouts(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    event = {"type": "complete", "width": 1, "height": 1, "channels": 3,
             "image": base64.b64encode(b"abc").decode()}
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: " + json.dumps(event).encode()]
        assert picture({"prompt": "cat"}, edit=False)[0] == 200
        generation_timeout = factory.return_value.__enter__.return_value.post.call_args.kwargs["timeout"]
        assert generation_timeout == (10, 180)

        assert picture({"prompt": "cat", "photo": base64.b64encode(b"not-an-image") .decode()}, edit=True)[0] == 400


def test_edit_timeout_is_600_seconds(monkeypatch):
    import io
    from PIL import Image

    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    buffer = io.BytesIO()
    Image.new("RGB", (1, 1), "white").save(buffer, format="PNG")
    photo = base64.b64encode(buffer.getvalue()).decode()
    event = {"type": "complete", "width": 1, "height": 1, "channels": 3,
             "image": base64.b64encode(b"abc").decode()}
    with patch("shady.local_dream.requests.Session") as factory:
        session = factory.return_value.__enter__.return_value
        response = session.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: " + json.dumps(event).encode()]
        assert picture({"prompt": "cat", "photo": photo}, edit=True)[0] == 200
        assert session.post.call_args.kwargs["timeout"] == (10, 600)


def test_sse_error_is_reported(monkeypatch):
    import io
    from PIL import Image

    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    buffer = io.BytesIO()
    Image.new("RGB", (1, 1), "white").save(buffer, format="PNG")
    photo = base64.b64encode(buffer.getvalue()).decode()
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [
            b"data: " + json.dumps({"type": "progress", "step": 4}).encode(),
            b"data: " + json.dumps({"type": "error", "message": "model out of memory"}).encode(),
        ]
        status, result = picture({"prompt": "cat", "photo": photo}, edit=True)
        assert status == 502
        assert "model out of memory" in result["error"]


def test_stream_without_completion_is_reported(monkeypatch):
    monkeypatch.setenv("LOCAL_DREAM_HOST", "100.64.0.1")
    with patch("shady.local_dream.requests.Session") as factory:
        response = factory.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.iter_lines.return_value = [b"data: " + json.dumps({"type": "progress", "step": 2}).encode()]
        status, result = picture({"prompt": "cat"}, edit=False)
        assert status == 502
        assert "ended without delivering an image" in result["error"]
