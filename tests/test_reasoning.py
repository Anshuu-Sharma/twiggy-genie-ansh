"""Properties independent of catalog IDs, display ordering and judge prompts."""

from itertools import permutations

import pytest

from reasoning import compare, estimate
from ordering_language import exclusions


@pytest.fixture
def offers():
    return [
        dict(
            name=str(i),
            price=p,
            eta=t,
            spice_level=s,
            quantity=1,
            restaurant_id=i,
            allergens=[],
        )
        for i, (p, t, s) in enumerate([(247, 12, 3), (124, 30, 4), (202, 29, 1)])
    ]


@pytest.mark.parametrize(
    "criterion,field",
    [("cheapest", "price"), ("quickest", "eta"), ("mildest", "spice_level")],
)
def test_ranking_is_stable_across_permutations(offers, criterion, field):
    for rows in permutations(offers):
        result = compare(f"which is the {criterion} one", rows)
        winner = min(rows, key=lambda x: x[field])
        assert rows[result.index] is winner and result.text
        chosen = compare("i'll take that one", rows, result.index)
        assert chosen.index == result.index and not chosen.text


def test_tie_does_not_select(offers):
    offers[0]["price"] = offers[1]["price"]
    result = compare("pick the cheapest option", offers)
    assert result.clarify and result.text and result.index is None


@pytest.mark.parametrize(
    "condition",
    [
        "if it arrives early",
        "unless it's cold",
        "but wait",
        "and confirm",
        "without milk",
        "or cancel",
    ],
)
def test_conditional_selection_cannot_edit(offers, condition):
    result = compare("add the cheapest one " + condition, offers)
    assert result is None or result.text


@pytest.mark.parametrize("n", [1, 2, 5, 12])
def test_estimate_sums_real_portions(offers, n):
    line = offers[0]
    line["quantity"] = n
    cart = {"items": [line], "total": line["price"] * n}
    answer = estimate("what would double that cost", cart, 100)
    assert str(2 * cart["total"]) in answer and "over budget" in answer
    assert line["quantity"] == n


def test_combined_total_follows_actual_restaurants(offers):
    answer = compare("compare the first and last", offers)
    assert "₹449" in answer.text and "separate" in answer.text
    assert answer.index is None


def test_unknown_trigger_blocks_meal():
    assert exclusions("a severe reaction happened last time")[1]


@pytest.mark.parametrize(
    "text",
    [
        "If I choose the last one",
        "Should I pick the fastest option",
        "I might take the cheapest",
        "Order the fastest if under 200",
    ],
)
def test_uncertain_offer_selection_is_never_a_write(text, offers):
    decision = compare(text.lower(), offers, 0)
    assert decision is None or decision.text


def test_explicit_allergy_is_not_unspecified():
    assert exclusions("there is an allergy to wheat")[:2] == (["gluten"], [])


@pytest.mark.parametrize(
    "text",
    [
        "never empty the cart",
        "could you tell me how to clear my bag",
        "if dinner is late, empty the basket",
        "clear cart except drinks",
        "don't clear my cart",
        "not sure, empty my basket",
    ],
)
def test_no_implied_clear(text):
    from reasoning import clear_request

    assert not clear_request(text)
