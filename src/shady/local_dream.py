"""Private Local Dream image generation via userspace Tailscale."""
import base64
import io
import ipaddress
import json
import logging
import os
import threading
import time

import requests
from PIL import Image

_lock = threading.Lock()
logger = logging.getLogger("shady.local_dream")


def _negative_prompt(prompt, supplied=None):
    """Collect explicit exclusions without inventing restrictions for the scene."""
    terms = []
    if isinstance(supplied, str) and supplied.strip():
        terms.extend([supplied.strip()[:1000]])
    import re
    for match in re.finditer(r"\\b(?:no|without|exclude|excluding|avoid)\\s+([^.;!?]+)", prompt, re.IGNORECASE):
        clause = match.group(1)
        for term in re.split(r",|\\band\\b|\\bor\\b", clause, flags=re.IGNORECASE):
            term = re.sub(r"^\\s*(?:any|the)\\s+", "", term).strip(" ,")
            if term and len(term) <= 100:
                terms.append(term)
    # Keep order while removing duplicate terms.
    unique = list(dict.fromkeys(terms))
    return ", ".join(unique)[:1000]


def picture(payload, *, edit):
    from .images import photo_file
    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 6000:
        return 400, {"error": "Enter picture instructions."}
    try:
        host = ipaddress.IPv4Address(os.environ["LOCAL_DREAM_HOST"])
        if host not in ipaddress.IPv4Network("100.64.0.0/10"):
            raise ValueError()
    except (KeyError, ValueError):
        return 503, {"error": "Configure the private Local Dream host."}
    fields = {"prompt": prompt.strip(), "steps": 20, "cfg": 7, "size": 512, "scheduler": "dpm"}
    negative_prompt = _negative_prompt(prompt.strip(), payload.get("negative_prompt"))
    if negative_prompt:
        fields["negative_prompt"] = negative_prompt
    original = mask = None
    if edit:
        try:
            _, raw, mime = photo_file(payload.get("photo"))
            if mime == "image/webp":
                return 400, {"error": "Use PNG or JPEG for local editing."}
            if payload.get("mask"):
                from PIL import ImageOps
                original = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
                if original.width * original.height > 12000000:
                    return 400, {"error": "Use a photo under 12 megapixels for selective editing."}
                mask_raw = base64.b64decode(payload["mask"], validate=True)
                if len(mask_raw) > 2000000:
                    raise ValueError("Mask too large.")
                mask = Image.open(io.BytesIO(mask_raw)).convert("L")
                if mask.width * mask.height > 4000000:
                    raise ValueError("Mask dimensions too large.")
                mask = mask.resize(original.size, Image.Resampling.NEAREST).point(lambda p: 255 if p >= 128 else 0)
                if not mask.getbbox():
                    raise ValueError("Select the area to edit.")
                mask_buffer = io.BytesIO()
                mask.save(mask_buffer, format="PNG")
                fields["mask"] = base64.b64encode(mask_buffer.getvalue()).decode("ascii")
            fields.update(image=base64.b64encode(raw).decode("ascii"), denoise_strength=0.6)
        except (ValueError, OSError, TypeError) as exc:
            return 400, {"error": str(exc)}
    if not _lock.acquire(blocking=False):
        return 503, {"error": "Local Dream is busy. Try again shortly."}
    started = time.monotonic()
    logger.warning("Local Dream edit request started" if edit else "Local Dream generation request started")
    try:
        read_timeout = 600 if edit else 180
        with requests.Session() as session:
            session.trust_env = False
            with session.post(f"http://{host}:8081/generate", json=fields,
                              headers={"Accept": "text/event-stream"},
                              proxies={"http": "http://127.0.0.1:1055"},
                              stream=True, allow_redirects=False, timeout=(10, read_timeout)) as response:
                response_status = getattr(response, "status_code", 0)
                logger.warning("Local Dream response status=%s edit=%s elapsed=%.3fs",
                               response_status, edit, time.monotonic() - started)
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith(b"data:"):
                        continue
                    event = json.loads(line[5:])
                    event_type = event.get("type")
                    if event_type:
                        logger.warning("Local Dream SSE event=%s edit=%s elapsed=%.3fs",
                                       event_type, edit, time.monotonic() - started)
                    if event_type == "error":
                        message = event.get("message") or event.get("error")
                        if isinstance(message, str) and message.strip():
                            return 502, {"error": "Local Dream editing failed: " + message.strip()[:500]}
                        return 502, {"error": "Local Dream reported an image-editing error. Try again shortly."}
                    if event_type != "complete":
                        continue
                    w, h = int(event["width"]), int(event["height"])
                    if not (1 <= w <= 2048 and 1 <= h <= 2048 and event.get("channels") == 3):
                        raise ValueError("Invalid dimensions")
                    raw = base64.b64decode(event["image"], validate=True)
                    if len(raw) != w*h*3:
                        raise ValueError("Invalid image")
                    output = io.BytesIO()
                    generated = Image.frombytes("RGB", (w,h), raw)
                    if mask is not None:
                        generated = Image.composite(generated.resize(original.size, Image.Resampling.LANCZOS), original, mask)
                    generated.save(output, format="PNG")
                    encoded = base64.b64encode(output.getvalue()).decode("ascii")
                    if not encoded:
                        raise ValueError("Missing image")
                    elapsed = time.monotonic() - started
                    logger.warning("Local Dream completed edit=%s elapsed=%.3fs", edit, elapsed)
                    return 200, {"image": "data:image/png;base64," + encoded}
    except requests.Timeout:
        elapsed = time.monotonic() - started
        logger.warning("Local Dream timed out edit=%s elapsed=%.3fs", edit, elapsed)
        return 504, {"error": "Local Dream timed out. It may still be processing; try again shortly."}
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        elapsed = time.monotonic() - started
        logger.warning("Local Dream HTTP failure status=%s upstream_status=%s elapsed=%.3fs",
                       status, getattr(exc.response, "status_code", 0), elapsed)
        return 502, {"error": f"Local Dream returned HTTP {status}. Check host mode and model selection."}
    except requests.ConnectionError:
        elapsed = time.monotonic() - started
        logger.warning("Local Dream connection failed edit=%s elapsed=%.3fs", edit, elapsed)
        return 502, {"error": "Local Dream connection failed. Check Tailscale and the spare phone."}
    except requests.RequestException as exc:
        elapsed = time.monotonic() - started
        logger.warning("Local Dream network failure edit=%s elapsed=%.3fs error=%s",
                       edit, elapsed, type(exc).__name__)
        return 502, {"error": "Local Dream network request failed."}
    except (ValueError, KeyError, TypeError, OSError) as exc:
        elapsed = time.monotonic() - started
        logger.warning("Local Dream invalid response edit=%s elapsed=%.3fs error=%s",
                       edit, elapsed, type(exc).__name__)
        return 502, {"error": "Local Dream returned invalid image data."}
    finally:
        _lock.release()
    elapsed = time.monotonic() - started
    logger.warning("Local Dream returned no completed image edit=%s elapsed=%.3fs", edit, elapsed)
    return 502, {"error": "Local Dream ended without delivering an image. Check host mode and model selection."}
