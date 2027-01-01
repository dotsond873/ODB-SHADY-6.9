import json

from shady.image_brain import plan_image_prompt


class FakeRouter:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def complete(self, *, system_prompt, messages, preferred=None):
        self.calls.append((system_prompt, messages, preferred))
        return self.answer


def test_planner_preserves_exact_user_request_and_returns_negative_prompt():
    original = "Exactly 4 whole red apples and 2 halves on a light board. No dip."
    router = FakeRouter(json.dumps({
        "prompt": "A carefully composed still life with four whole red apples and two apple halves.",
        "negative_prompt": "ranch dip, extra fruit",
    }))

    result = plan_image_prompt(router, original, "openai")

    assert result["prompt"] == (
        "A carefully composed still life with four whole red apples and two apple halves."
    )
    assert "USER'S EXACT REQUIREMENTS" not in result["prompt"]
    assert original not in result["prompt"]
    assert result["negative_prompt"] == "ranch dip, extra fruit"
    assert router.calls[0][2] == "openai"


def test_planner_falls_back_to_original_prompt_on_bad_model_output():
    original = "Seven yellow apples in a blue bowl."
    result = plan_image_prompt(FakeRouter("not valid JSON"), original)

    assert result == {"prompt": original, "negative_prompt": ""}


def test_planner_without_router_leaves_prompt_untouched():
    original = "One green apple on a dark table."
    assert plan_image_prompt(None, original) == {
        "prompt": original,
        "negative_prompt": "",
    }
