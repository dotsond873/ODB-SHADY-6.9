import json

from shady.images import plan_picture


class FakeRouter:
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    def complete(self, *, system_prompt, messages, preferred=None):
        self.calls += 1
        return self.answer


def test_plan_picture_returns_prompt_without_generating(monkeypatch):
    monkeypatch.setenv("SHADY_IMAGE_PROVIDER", "local_dream")
    router = FakeRouter(json.dumps({
        "prompt": "Four whole green apples inside one bowl.",
        "negative_prompt": "extra fruit, people",
    }))

    status, result = plan_picture(
        {"prompt": "Four green apples in a bowl.", "preferred_model": "openai"},
        router=router,
    )

    assert status == 200
    assert result["prompt"] == "Four whole green apples inside one bowl."
    assert "Four green apples in a bowl." not in result["prompt"]
    assert result["negative_prompt"] == "extra fruit, people"
    assert router.calls == 1


def test_plan_picture_rejects_empty_prompt(monkeypatch):
    monkeypatch.setenv("SHADY_IMAGE_PROVIDER", "local_dream")

    status, result = plan_picture({"prompt": " "})

    assert status == 400
    assert "error" in result


def test_plan_picture_keeps_non_local_prompt_unchanged(monkeypatch):
    monkeypatch.setenv("SHADY_IMAGE_PROVIDER", "gemini")
    original = "One red apple on a wooden table."

    status, result = plan_picture({"prompt": original})

    assert status == 200
    assert result == {"prompt": original, "negative_prompt": ""}
