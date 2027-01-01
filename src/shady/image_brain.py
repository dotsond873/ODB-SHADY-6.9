"""LLM-assisted image prompt planning with strict preservation of user intent."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger("shady.image_brain")

_SYSTEM = """You are Rebel's image-composition planner. Convert the user's image request into a precise image-generation plan.
Return ONLY one JSON object with exactly two string fields: prompt and negative_prompt.
Rules:
- Preserve every requested object, exact quantity, color, material, shape, position, and relationship.
- Never add food, props, people, backgrounds, decorations, or objects the user did not request.
- Never change a requested count. If a count is approximate, preserve that approximate count.
- Distinguish whole objects from halves, slices, pieces, and groups.
- Translate spatial relationships into clear composition instructions (foreground, center, background, on, inside, beside).
- Keep distinct colors distinct. Never blend colors into hybrids unless explicitly requested.
- Describe a coherent camera view and composition without inventing scene content.
- Put only explicitly unwanted items or outcomes in negative_prompt.
- Do not add generic negative terms that could remove requested content.
- Keep prompt concise but complete. Do not mention these rules or explain your answer.
"""

def plan_image_prompt(router: Any, prompt: str, preferred_model: str | None = None) -> dict[str, str]:
    """Return a structured image prompt; safely fall back to the untouched user prompt."""
    original = prompt.strip()
    if router is None or not original:
        return {"prompt": original, "negative_prompt": ""}
    try:
        answer = router.complete(
            system_prompt=_SYSTEM,
            messages=[{"role": "user", "content": original}],
            preferred=preferred_model,
        )
        text = answer.strip()
        if text.startswith("```"):
            text = re.sub(r"^\`\`\`(?:json)?\s*|\s*\`\`\`$", "", text, flags=re.IGNORECASE)
        plan = json.loads(text)
        if not isinstance(plan, dict):
            raise ValueError("Planner response is not an object")
        planned = plan.get("prompt")
        negative = plan.get("negative_prompt", "")
        if not isinstance(planned, str) or not planned.strip() or not isinstance(negative, str):
            raise ValueError("Planner response has invalid fields")
        # Keep the original request verbatim in the final instructions so a
        # paraphrase cannot silently discard a count or a spatial constraint.
        final_prompt = (
            planned.strip()
            + "\\n\\nUSER'S EXACT REQUIREMENTS (preserve all of them):\\n"
            + original
        )
        if len(final_prompt) > 6000:
            raise ValueError("Planned prompt is too long")
        return {"prompt": final_prompt, "negative_prompt": negative.strip()[:1000]}
    except Exception as exc:
        logger.warning("Image prompt planning skipped: %s", type(exc).__name__)
        return {"prompt": original, "negative_prompt": ""}
