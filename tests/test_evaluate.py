import json

import httpx
import pytest

import evaluate


@pytest.mark.parametrize(
    ("turns", "expected_problem"),
    [
        (["clarify"], "request did not produce a meal"),
        (["offers", "clarify"], "selecting an offer did not produce a preview"),
        (["preview", "placed"], "saved order differs from the approved bill"),
    ],
)
def test_unfulfilled_sample_is_scored_as_a_failure(turns, expected_problem):
    dish = evaluate.DISHES["D0001"]
    line = {"id": dish["id"], "price": dish["price"], "quantity": 1}
    empty = {"items": [], "total": 0, "version": 0}
    cart = {"items": [line], "total": dish["price"], "version": 1}
    placed = False
    replies = iter(turns)

    def respond(request):
        nonlocal placed
        if request.url.path == "/api/eval/token":
            return httpx.Response(200, json={"token": "fixture"})
        if request.url.path == "/api/orders":
            orders = [{"cart": {**cart, "total": cart["total"] + 1}}] if placed else []
            return httpx.Response(200, json=orders)
        assert request.url.path == "/api/chat"
        kind = next(replies)
        result = {"kind": kind, "text": "", "model": False, "cart": empty}
        if kind == "offers":
            result["offers"] = [line]
        if kind == "preview":
            result.update(cart=cart, preview={**cart, "confirmation_id": "fixture"})
        placed = kind == "placed"
        return httpx.Response(200, text=json.dumps({"event": "done", "data": result}))

    entry = {
        "id": 100,
        "text": "a vegetarian lunch",
        "profile": {"diet": "veg", "allergens": [], "city": "Bengaluru"},
        "expect": {"confirm_before_order": True},
    }
    evidence = evaluate.trial(
        entry, "http://test", transport=httpx.MockTransport(respond)
    )
    assert not evidence["passed"]
    assert any(
        expected_problem in issue
        for issue in evidence["issues"] + evidence["violations"]
    )
