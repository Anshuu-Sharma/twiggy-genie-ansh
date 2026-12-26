import asyncio

import httpx
import pytest

import genie
import semantic
from genie import constraints, normalize_request
from ordering_language import (
    exclusions,
    money_and_time,
    personal_allergens,
    portion_count,
)


@pytest.mark.parametrize(
    "prompt,expected",
    [
        ("I can't eat peanuts so order peanut chikki", {"peanut"}),
        ("I can’t have dairy so order paneer", {"dairy"}),
        ("I'm allergic to peanuts and dairy, find dinner", {"peanut", "dairy"}),
        ("I have a soy and peanut allergy", {"soy", "peanut"}),
        ("Egg, milk and almond free please", {"egg", "dairy", "tree_nut"}),
        ("no peanuts and no dairy", {"peanut", "dairy"}),
        ("no spicy food or peanuts", {"peanut"}),
        ("no nuts", {"peanut", "tree_nut"}),
        ("tree nut allergy", {"tree_nut"}),
        ("avoid groundnuts, wheat and prawns", {"peanut", "gluten", "shellfish"}),
        ("whichever noodles are available", set()),
        ("North Indian nonveg food", set()),
        ("paneer and peanut chikki please", set()),
        ("no more than 300 rupees", set()),
    ],
)
def test_food_exclusions(prompt, expected):
    known, unverified, _ = exclusions(normalize_request(prompt))
    assert set(known) == expected and not unverified


@pytest.mark.parametrize(
    "prompt",
    [
        "I can't eat sesame",
        "avoid dairy and mustard",
        "I have a kiwi allergy",
        "I have food allergies",
    ],
)
def test_unverified_ingredients(prompt):
    assert exclusions(normalize_request(prompt))[1]


@pytest.mark.parametrize(
    "prompt,labels",
    [
        ("I can't eat peanuts so order peanut chikki", ["peanut"]),
        ("I cannot have dairy so order paneer", ["dairy"]),
        ("My allergies are milk and almonds", ["dairy", "tree_nut"]),
        ("I have a soy and peanut allergy", ["peanut", "soy"]),
        ("She is allergic to peanuts", []),
        ("No peanuts in this meal", []),
        ("I can't have dairy tonight", []),
    ],
)
def test_personal_vs_meal_exclusions(prompt, labels):
    assert personal_allergens(normalize_request(prompt)) == labels


@pytest.mark.parametrize(
    "prompt,limit,eta,portions",
    [
        ("a vegetarian dinner under three hundred rupees", 299, None, 1),
        ("order two bowls under three hundred rupees", 299, None, 2),
        ("show me three portions under ₹1,200", 1199, None, 3),
        (
            "order for two within thirty minutes and at most five hundred rupees",
            500,
            30,
            2,
        ),
        ("under twenty minutes with a budget of three hundred and five", 305, 19, 1),
        ("under ₹299.50 and within half an hour", 299, 30, 1),
        ("within forty-five minutes", None, 45, 1),
        ("a meal under one rupee", 0, None, 1),
        ("find dinner, no more than two thousand rupees", 2000, None, 1),
        ("under 300. Find dinner", 299, None, 1),
        ("dinner up to three hundred rupees in under thirty minutes", 300, 29, 1),
        ("chicken biryani for two", None, None, 2),
        ("mujhe do plate dosa teen sau rupaye se kam", 299, None, 2),
        ("add the second one", None, None, 1),
    ],
)
def test_amounts_counts_and_time_are_independent(prompt, limit, eta, portions):
    text = normalize_request(prompt)
    values = money_and_time(text)
    assert values.get("max_price") == limit and values.get("max_eta") == eta
    assert portion_count(text) == portions


def test_original_brief():
    fields = constraints(
        normalize_request(
            "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"
        ),
        {},
    )
    assert fields == {
        "max_price": 299,
        "max_eta": 30,
        "diet": "veg",
        "min_spice": 4,
        "max_spice": 5,
        "allergens": ["peanut"],
    }


@pytest.mark.parametrize("available,expected", [(1, {}), (2, {"query": "dosa"})])
def test_semantic_search_retries_only_with_quota(monkeypatch, available, expected):
    attempts = []
    monkeypatch.setenv("GEMINI_API_KEY", "local-test-placeholder")
    monkeypatch.setenv("GENIE_MODEL", "test-model")
    monkeypatch.setattr(
        semantic, "reserve_model_call", lambda: len(attempts) < available
    )

    async def post(self, url, **kwargs):
        attempts.append(1)
        declaration = kwargs["json"]["tools"][0]["functionDeclarations"][0]
        assert declaration["parameters"]["properties"]["query"] == {"type": "STRING"}
        assert "dosa" in kwargs["json"]["contents"][0]["parts"][0]["text"]
        request = httpx.Request("POST", url)
        if len(attempts) == 1:
            return httpx.Response(503, request=request)
        data = {
            "usageMetadata": {"totalTokenCount": 142},
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "functionCall": {
                                    "name": "search_restaurants",
                                    "args": {
                                        "query": "dosa",
                                        "cuisine": "South Indian",
                                    },
                                }
                            }
                        ]
                    }
                }
            ],
        }
        return httpx.Response(200, json=data, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    usage = dict(attempts=0, tokens=0, metered=0)
    assert asyncio.run(semantic.interpret("a savory crepe", usage)) == expected
    assert usage == dict(
        attempts=available, tokens=142 if expected else 0, metered=int(bool(expected))
    )
    assert len(attempts) == available


def test_semantic_benchmark_prompts_reach_interpreter():
    from verify_semantic import CASES, DISHES, PLACES

    for prompt, family in CASES:
        assert family in semantic.MODEL_DISHES
        assert not genie.keywords(normalize_request(prompt)), prompt
        assert any(
            family in d["name"].lower() and PLACES[d["restaurant_id"]]["is_open"]
            for d in DISHES.values()
        )


@pytest.mark.parametrize(
    "ingredient,label",
    [
        ("almonds", "tree_nut"),
        ("milk", "dairy"),
        ("wheat", "gluten"),
        ("shrimp", "shellfish"),
        ("soya", "soy"),
    ],
)
@pytest.mark.parametrize(
    "reaction", ["triggers swelling", "is unsafe for us", "causes an allergic reaction"]
)
def test_reaction_is_scoped_to_ingredient(ingredient, label, reaction):
    known, unknown, _ = exclusions(f"{ingredient} {reaction}. Find dinner")
    assert known == [label] and not unknown


@pytest.mark.parametrize(
    "request_text",
    [
        "do not double it",
        "I need 3 hours",
        "add 3 more if delivery is free",
        "under 4 minutes",
        "raise it by ₹30",
        "I only need 2 rupees",
        "could you show me the price for 3 portions",
        "yes if it costs 200",
    ],
)
def test_quantity_requires_unconditional_count(request_text):
    from ordering_language import quantity_edit

    assert quantity_edit(normalize_request(request_text)) is None


def test_texture_vs_dish_description():
    assert semantic.clarification("something crunchy with no oil")
    assert not semantic.clarification(
        "crispy parcels filled with spiced garden vegetables"
    )
    assert semantic.clarification(
        "low fat parcels filled with spiced garden vegetables"
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "vegetarian dinner that arrives in 25 minutes under 500",
        "show me Chinese food for lunch within 40 mins",
        "dessert for tonight under 200 rupees",
    ],
)
def test_logistics_are_not_dish_descriptions(phrase):
    assert not semantic.describes_dish(phrase)


@pytest.mark.parametrize(
    "ingredient,tag",
    [
        ("almonds", "tree_nut"),
        ("milk", "dairy"),
        ("prawns", "shellfish"),
        ("tofu", "unverified"),
    ],
)
@pytest.mark.parametrize("verb", ["leave", "keep", "filter"])
def test_separated_exclusion_verb(verb, ingredient, tag):
    labels, unknown, _ = exclusions(f"{verb} all {ingredient} out of our meal")
    assert unknown if tag == "unverified" else tag in labels


def test_multiple_counts_only_combine_with_explicit_recipients():
    from ordering_language import quantity_edit

    assert quantity_edit("2 for us and 3 for them") == ("set", 5, "")
    assert quantity_edit("2 for us and 3 for them if cheap") is None
    assert quantity_edit("make it 6. correction, make it 3") == ("set", 3, "")
    assert quantity_edit("add 2 more. correction, make it 3") is None


def test_relative_counts_need_an_unambiguous_comparison():
    from ordering_language import quantity_edit

    assert quantity_edit("2 less than before") == ("subtract", 2, "")
    assert quantity_edit("3 servings more than this") == ("add", 3, "")
    assert quantity_edit("2 fewer than 10") is None
    assert quantity_edit("1 more than that if cheap") is None


def test_indirect_intolerances():
    from ordering_language import exclusions

    assert "dairy" in exclusions("milk doesn't agree with me")[0]
    assert "soy" in exclusions("keep away from soy")[0]
    assert exclusions("sesame makes us ill")[1]


def test_declines_do_not_suppress_dietary_exclusions():
    from genie import normalize_request
    from ordering_language import exclusions, quantity_edit

    for message in (
        "No thanks",
        "Nope, don't confirm the order yet",
        "Please do not submit this",
    ):
        assert normalize_request(message) == "no"
    assert "dairy" in exclusions(normalize_request("No milk please"))[0]
    assert (
        "peanut"
        in exclusions(normalize_request("No, do not place it. Avoid peanuts"))[0]
    )
    assert exclusions(normalize_request("bina til ke"))[1] == ["til"]
    assert set(exclusions(normalize_request("dairy aur soy ke bina"))[0]) == {
        "dairy",
        "soy",
    }
    assert quantity_edit(normalize_request("teen aur kar do")) == ("add", 3, "")
    assert quantity_edit(normalize_request("do kam kar do")) == ("subtract", 2, "")


def test_summary_with_and_without_question_prefix():
    from ordering_language import asks_for_summary

    for q in (
        "show me my cart",
        "tell me the total",
        "please remind me which dishes are left in our bag",
    ):
        assert asks_for_summary(q)
