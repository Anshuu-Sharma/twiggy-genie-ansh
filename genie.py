"""Intent extraction, safe multi-turn decisions and streamed, verified results."""

import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import httpx
from pydantic import BaseModel, Field

import commerce as c
from ordering_language import (
    exclusions,
    money_and_time,
    normalize_numbers,
    normalize_preferences,
    personal_allergens,
    portion_count,
)
from protocol import invoke
from store import (
    Diet,
    Problem,
    connect,
    declare_meal_rules,
    meal_rules,
    reserve_model_call,
    user,
)


def moment():
    hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
    return (
        "Breakfast"
        if 5 <= hour < 11
        else "Lunch"
        if 11 <= hour < 16
        else "Evening snacks"
        if 16 <= hour < 19
        else "Dinner"
        if 19 <= hour < 23
        else "Late-night bites"
    )


class Intent(BaseModel):
    query: str = Field("", max_length=70)
    diet: Diet | None = None
    allergens: list[str] = Field(default_factory=list)
    max_price: int | None = Field(None, ge=0)
    max_eta: int | None = Field(None, ge=1)
    quantity: int = Field(1, ge=1, le=99)
    min_spice: int = Field(1, ge=1, le=5)
    max_spice: int = Field(5, ge=1, le=5)
    cuisine: str | None = None


DISH_NAMES = sorted(
    {dish["name"].partition(" (")[0].casefold() for dish in c.dishes.values()}
)
DISH_WORDS = {word for name in DISH_NAMES for word in name.split()}
# These search categories may cover more than one item, such as both dosa recipes.
DISH_FAMILIES = {
    "biryani",
    "dosa",
    "idli",
    "upma",
    "vada",
    "chaat",
    "paratha",
    "puri",
    "paneer",
    "salad",
    "khichdi",
    "roll",
    "noodles",
    "rice",
    "bowl",
    "brownie",
    "soup",
}
MODEL_DISHES = sorted(set(DISH_NAMES) | (DISH_FAMILIES & DISH_WORDS))
MODEL_CUISINES = sorted({place["cuisine"] for place in c.restaurants.values()})


async def interpret(text, usage=None):
    """Offer only known dish terms and cuisine labels for a read-only search."""
    token = os.getenv("GEMINI_API_KEY", "").strip()
    if not token or os.getenv("GENIE_MODEL", "off").strip() == "off":
        return {}
    model = os.environ["GENIE_MODEL"].strip()
    body = {
        "contents": [
            {
                "parts": [
                    {
                        "text": "Translate this request into an Indian menu search. For a described dish, choose the matching dish name or family as query. Use cuisine alone only for a regional cuisine request. Leave query empty if unclear. Use only explicit limits and quantities. Menu terms: "
                        + ", ".join(MODEL_DISHES)
                        + ". Cuisines: "
                        + ", ".join(MODEL_CUISINES)
                        + "."
                    },
                    {"text": "Customer request: " + text},
                ]
            }
        ],
        "tools": [
            {
                "functionDeclarations": [
                    {
                        "name": "search_restaurants",
                        "description": "Search dishes, rupee price and ETA minutes",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "query": {"type": "STRING"},
                                "max_price": {"type": "INTEGER"},
                                "max_eta": {"type": "INTEGER"},
                                "quantity": {"type": "INTEGER"},
                                "cuisine": {"type": "STRING"},
                            },
                        },
                    }
                ]
            }
        ],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
        "generationConfig": {"maxOutputTokens": 512, "temperature": 0},
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(16, connect=5)) as client:
        for _ in range(2):
            if not reserve_model_call():
                return {}
            if usage is not None:
                usage["attempts"] += 1
            try:
                response = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": token},
                    json=body,
                )
                response.raise_for_status()
                if usage is not None:
                    tokens = (
                        response.json().get("usageMetadata", {}).get("totalTokenCount")
                    )
                    if isinstance(tokens, int):
                        usage["tokens"] += tokens
                        usage["metered"] += 1
                parts = response.json()["candidates"][0]["content"]["parts"]
                call = next(
                    (p["functionCall"] for p in parts if "functionCall" in p), {}
                )
                if call.get("name") != "search_restaurants":
                    return {}
                proposal = Intent(**call["args"]).model_dump(exclude_defaults=True)
                query = proposal.get("query", "").casefold()
                if query and query not in MODEL_DISHES:
                    return {}
                if query:
                    proposal["query"] = query
                    proposal.pop("cuisine", None)
                elif proposal.get("cuisine") not in MODEL_CUISINES:
                    return {}
                return proposal
            except httpx.HTTPStatusError as error:
                if error.response.status_code < 500:
                    return {}
            except httpx.RequestError:
                continue
            except (KeyError, IndexError, ValueError, TypeError):
                return {}
    return {}


def normalize_request(text):
    text = normalize_preferences(text.strip().casefold().strip(" .?!"))
    for original, replacement in [
        ("shakahari", "vegetarian"),
        ("bina ", "without "),
        ("tees minute", "30 minutes"),
        ("aadhe ghante", "30 minutes"),
        ("half an hour", "30 minutes"),
        ("half hour", "30 minutes"),
        ("kam mirch", "mild"),
        ("zyada mirch", "spicy"),
        ("mujhe do plate", "order two"),
        ("do plate", "two"),
        ("order kar do", "order"),
    ]:
        text = text.replace(original, replacement)
    hindi = {
        "ek": 1,
        "do": 2,
        "teen": 3,
        "chaar": 4,
        "char": 4,
        "paanch": 5,
        "panch": 5,
        "chhe": 6,
        "saat": 7,
        "aath": 8,
        "nau": 9,
        "das": 10,
    }
    text = re.sub(
        r"\b(ek|do|teen|chaar|char|paanch|panch|chhe|saat|aath|nau|das)\s+(sau|hazaar|hazar)\b",
        lambda m: str(hindi[m[1]] * (100 if m[2] == "sau" else 1000)),
        text,
    )
    text = normalize_numbers(text)
    return re.sub(r"(\d+)\s*(?:rupaye|rupees|rs)?\s*se kam", r"under \1", text)


def constraints(t, old):
    fields = dict(old)
    fields.update(money_and_time(t))
    if "jain" in t:
        fields["diet"] = "jain"
    elif re.search(r"\beggetarian", t):
        fields["diet"] = "eggetarian"
    elif re.search(r"\bveg(?:etarian)?\b", re.sub(r"non[- ]?veg", "", t)):
        fields["diet"] = "veg"
    if re.search("less spicy|not spicy|mild|kam teekha|light", t):
        fields.update(min_spice=1, max_spice=3)
    elif re.search("spicy|teekha|tikha|teekhi", t):
        fields.update(min_spice=4, max_spice=5)
    avoid, _, _ = exclusions(t)
    fields["allergens"] = sorted(set(fields.get("allergens", [])) | set(avoid))
    return fields


def keywords(t):
    _, _, t = exclusions(t)
    t = re.sub(r"non[- ]?veg", "", t)
    t = re.sub(r"\bbiryanis\b", "biryani", t)
    names = DISH_WORDS
    t = re.sub(r"[^\w-]+", " ", t)
    return " ".join(
        dict.fromkeys(
            w.removesuffix("s") if w not in names else w
            for w in t.split()
            if (w in names or w.removesuffix("s") in names)
            and w not in {"veg", "chickenless", "eggless", "special"}
        )
    )


def guard(fields):
    return {
        ("max_total" if k == "max_price" else k): v
        for k, v in fields.items()
        if k in {"max_price", "max_eta", "diet", "allergens"}
    }


def referenced_lines(items, reference):
    """Resolve a named edit against the actual cart. Pronouns need one unambiguous line."""
    generic = re.fullmatch(
        r"(?:it|that|this|the item|the dish|my item|the quantity|that one|this one|one)?",
        reference.strip(),
    )
    if generic:
        return items
    words = set(re.findall(r"\w+", reference.casefold())) - {
        "the",
        "my",
        "please",
        "one",
    }
    if not words:
        return []
    matches = []
    for item in items:
        tokens = set(re.findall(r"\w+", item["name"].casefold()))
        if all(word in tokens or word.removesuffix("s") in tokens for word in words):
            matches.append(item)
    return matches


def remaining_budget(retained, fields, profile):
    limits = [
        v for v in (fields.get("max_price"), profile.get("budget")) if v is not None
    ]
    subtotal = sum(i["quantity"] * i["price"] for i in retained)
    return min(limits) - subtotal if limits else None


class Turn:
    def __init__(self, uid, auth, send):
        self.uid, self.auth, self.send = uid, auth, send
        with connect() as db:
            record = user(db, uid)
        self.state, self.profile = record["chat"], record["profile"]
        self.calls = 0
        self.model = False
        self.usage = dict(attempts=0, tokens=0, metered=0)
        self.saved_allergens = []

    async def call(self, name, **args):
        self.calls += 1
        await self.send("tool", {"name": name})
        start = time.monotonic()
        try:
            result = await invoke(self.auth, name, args)
        except c.SecondApproval:
            await self.send(
                "trace",
                {
                    "name": name,
                    "ms": round((time.monotonic() - start) * 1000),
                    "status": "AWAITING_SECOND_CONFIRMATION",
                },
            )
            raise
        except Problem:
            await self.send("trace", {"name": name, "error": True})
            raise
        await self.send(
            "trace",
            {
                "name": name,
                "ms": round((time.monotonic() - start) * 1000),
                "count": len(result.get("dishes", result.get("items", []))),
                "total": result.get("total"),
                "status": result.get("status"),
            },
        )
        return result

    async def match_dishes(self, args, alternatives, named, items, replacing):
        """Round-robin distinct matches so each requested family gets a slot."""
        places, groups = {}, []
        for term in alternatives or [args["query"]]:
            filters = dict(args, query=term)
            if alternatives:
                filters["cuisine"] = None
            data = await self.call("search_restaurants", **filters)
            places.update((r["id"], r) for r in data["restaurants"])
            group = []
            for dish in data["dishes"]:
                if (
                    items
                    and (not replacing or len(items) > 1)
                    and dish["restaurant_id"] != items[0]["restaurant_id"]
                ):
                    continue
                if (
                    term
                    and not named
                    and not all(
                        w in dish["name"].casefold() for w in term.casefold().split()
                    )
                ):
                    continue
                group.append(dish)
            groups.append(group)
        return [
            group[i]
            for i in range(max(map(len, groups)))
            for group in groups
            if i < len(group)
        ], places

    async def preview(self):
        quote = await self.call("preview_order")
        fields = self.state.get("fields", {})
        if any(
            not c.compatible(
                c.dishes[i["id"]],
                fields.get("diet", "nonveg"),
                fields.get("allergens", []),
            )
            for i in quote["items"]
        ):
            raise Problem(
                "Review your cart. It conflicts with this conversation’s preferences."
            )
        if quote["total"] > fields.get("max_price", 10**9) or quote["eta"] > fields.get(
            "max_eta", 10**9
        ):
            raise Problem("The cart exceeds the current budget or delivery time.")
        self.state["pending"] = quote
        return dict(
            kind="preview",
            preview=quote,
            text="Here’s your cart. Place this simulated order for ₹%s? Say yes to confirm."
            % quote["total"],
        )

    async def run(self, message, action, dish_id, version, confirmation_id=None):
        t = normalize_request(message) if action == "chat" else ""
        s = self.state
        if action == "reset":
            s.clear()
            return dict(kind="reset", text="")
        changes = constraints(t, {}) if action == "chat" else {}
        changes = {
            k: v
            for k, v in changes.items()
            if k in {"allergens", "diet", "max_price", "max_eta"} and v != []
        }
        personal = []
        if action == "chat" and t not in {"no", "nope", "nahi", "never mind"}:
            _, unverified, _ = exclusions(t)
            personal = personal_allergens(t)
            if s.get("awaiting_allergen") and not changes and not unverified:
                known, unknown, _ = exclusions("avoid " + t)
                if known and not unknown:
                    changes["allergens"] = known
                    if s["awaiting_allergen"] == "personal":
                        personal = known
            if personal:
                changes["allergens"] = sorted(
                    set(changes.get("allergens", [])) | set(personal)
                )
            if re.search(r"\bvegan\b", t):
                unverified.append("vegan ingredients")
            if unverified:
                changes["unverified"] = unverified
        self.saved_allergens = sorted(set(personal) - set(self.profile["allergens"]))
        active = declare_meal_rules(self.uid, changes, personal)
        if "unspecified ingredient" not in active.get("unverified", []):
            s.pop("awaiting_allergen", None)
        pending = s.pop("pending", None)

        if confirmation_id and (
            not pending or confirmation_id != pending["confirmation_id"]
        ):
            if pending:
                s["pending"] = pending
            raise Problem(
                "That review is outdated. Open the current cart to review it again."
            )
        if action == "chat" and t in {
            "yes",
            "yes please",
            "confirm",
            "haan",
            "ha",
            "haan ji",
            "yes confirm",
        }:
            if not pending:
                return dict(
                    kind="clarify", text="Which meal would you like to review first?"
                )
            try:
                order = await self.call(
                    "place_order",
                    confirmation_id=pending["confirmation_id"],
                    confirm_high_value=pending.get("twice", False),
                )
            except c.SecondApproval:
                pending["twice"] = True
                s["pending"] = pending
                return dict(
                    kind="high_value",
                    text=f"This is above ₹2,000. Confirm ₹{pending['total']} a second time?",
                    preview=pending,
                )
            s.clear()
            return dict(
                kind="placed",
                order=order,
                text="Order placed! I’ll keep you updated here.",
            )
        if action == "preview" or t in {
            "checkout",
            "check out",
            "order now",
            "place order",
            "place my order",
            "review order",
            "confirm order",
            "order it",
        }:
            return await self.preview()
        if t in {"no", "nope", "nahi", "never mind"}:
            return dict(
                kind="declined", text="Nothing placed. You can keep editing your cart."
            )
        if changes.get("unverified"):
            missing = changes["unverified"]
            if missing == ["unspecified ingredient"]:
                s["awaiting_allergen"] = (
                    "personal" if re.search(r"\b(?:i have|my)\b", t) else "meal"
                )
                return dict(
                    kind="clarify",
                    text="Which ingredient do you need to avoid? I’ll pause checkout until you tell me.",
                )
            return dict(
                kind="refuse",
                text="The catalog lacks enough ingredient information to check "
                + ", ".join(missing)
                + ". I can’t recommend or check out this meal.",
            )
        if action in ("cancel", "track") or re.search(
            r"track|where.*order|order status|cancel.*order", t
        ):
            orders = c.history(self.uid)
            if not orders:
                return dict(
                    kind="clarify",
                    text="You have no orders yet. What would you like to eat?",
                )
            cancel = action == "cancel" or "cancel" in t
            if cancel and action == "chat":
                return dict(
                    kind="cancel_prompt",
                    order=orders[0].model_dump(),
                    text="Use Cancel on this order to confirm cancellation.",
                )
            order = await self.call(
                "cancel_order" if cancel else "track_order",
                order_id=dish_id or orders[0].order_id,
            )
            return dict(
                kind="tracked",
                order=order,
                text="Order " + order["status"].lower().replace("_", " ") + ".",
            )
        cart = await self.call("view_cart")
        items = cart["items"]
        if action == "clear" or t in {"clear cart", "empty cart", "clear my cart"}:
            await self.call(
                "add_to_cart",
                dish_id="",
                action="clear",
                expected_version=version if version is not None else cart["version"],
            )
            s.clear()
            return dict(kind="edited", text="Cart cleared.")
        fields = {
            k: v
            for k, v in s.get("fields", {}).items()
            if k in {"min_spice", "max_spice"}
        }
        if action == "chat":
            fields.update(
                {
                    k: v
                    for k, v in constraints(t, {}).items()
                    if k in {"min_spice", "max_spice"}
                }
            )
        fields.update(
            {
                k: v
                for k, v in active.items()
                if k in {"allergens", "diet", "max_price", "max_eta"}
            }
        )
        fields.setdefault("allergens", [])
        s["fields"] = fields
        amount = portion_count(t)
        offered = s.get("offers", [])
        choose = re.search(r"\b(first|second|third|1st|2nd|3rd)\b", t)
        if choose and offered:
            idx = {"first": 0, "second": 1, "third": 2, "1st": 0, "2nd": 1, "3rd": 2}[
                choose[1]
            ]
            if idx >= len(offered):
                return dict(kind="clarify", text="Which available dish should I add?")
            if not (
                re.match(r"^(add|choose|select|take|order|i'll take|i want)\b", t)
                or re.fullmatch(
                    r"(?:the )?(?:first|second|third|1st|2nd|3rd)(?: one)?(?: please)?",
                    t,
                )
            ):
                selected = offered[idx]
                return dict(
                    kind="details",
                    text=f"{selected['name']} costs ₹{selected['price']} per portion. Its estimated delivery time is {selected['eta']} minutes. Your cart is unchanged.",
                )
            dish_id = offered[idx]["id"]
            action = "add"
        if re.search(r"\b(?:usual|reorder|same again|repeat my order)\b", t):
            history = [
                o
                for o in c.history(self.uid)
                if o.status != "CANCELLED" and o.city == self.profile["city"]
            ]
            named = re.search(
                r"\bfrom (.+?)(?:\s+(?:under|within|please|for lunch|for dinner)\b|$)",
                t,
            )
            if named:
                words = set(re.findall(r"\w+", named[1]))
                history = [
                    o
                    for o in history
                    if words.issubset(re.findall(r"\w+", o.cart.restaurant.casefold()))
                ]
            if not history:
                return dict(
                    kind="clarify",
                    text="I have no previous order matching that kitchen and city. Which dish would you like?",
                )
            recent = history[0]
            lines = recent.cart.items
            if re.match(r"^(?:what|which|where|remind|tell me)", t):
                return dict(
                    kind="details",
                    text="Your last order from "
                    + recent.cart.restaurant
                    + " included "
                    + ", ".join(i.name for i in lines)
                    + ".",
                )
            s.pop("swap", None)
            if len(lines) > 1:
                menu = await self.call("get_menu", restaurant_id=lines[0].restaurant_id)
                previous_ids = {i.id for i in lines}
                options = [
                    d | {"restaurant": recent.cart.restaurant}
                    for d in menu["dishes"]
                    if d["id"] in previous_ids
                ]
                s["offers"] = (
                    options
                    if menu["restaurants"] and menu["restaurants"][0]["is_open"]
                    else []
                )
                if not s["offers"]:
                    return dict(
                        kind="unavailable",
                        text="Those dishes are unavailable with your current preferences.",
                    )
                return dict(
                    kind="clarify",
                    text="Your previous order had several dishes. Which would you like again?",
                    offers=s["offers"],
                )
            dish_id, amount, action = lines[0].id, lines[0].quantity, "menu_add"
        if action in {"plus", "minus", "add", "menu_add", "remove"}:
            item = next((i for i in items if i["id"] == dish_id), None)
            mode = "add"
            if action == "add":
                selected = next((i for i in offered if i["id"] == dish_id), None)
                if selected:
                    amount = selected["quantity"]
            if action == "minus" or action == "remove":
                if not item:
                    raise Problem("Cart changed. Refresh and try again.")
                amount = item["quantity"] - 1
                mode = "remove" if not amount or action == "remove" else "set"
            if (
                action == "add"
                and s.get("swap")
                and any(i["id"] == dish_id for i in offered)
            ):
                mode = "replace"
            await self.call(
                "add_to_cart",
                dish_id=dish_id,
                quantity=max(amount, 1),
                action=mode,
                replace_id=s.get("swap"),
                expected_version=version if version is not None else cart["version"],
                **(guard(fields) if action in {"add", "menu_add", "plus"} else {}),
            )
            s.pop("swap", None)
            return (
                await self.preview()
                if action in {"add", "menu_add"}
                else dict(kind="edited", text="Your cart is up to date.")
            )
        remove_match = re.fullmatch(
            r"(?:remove|delete)\s+(.+?)(?: from (?:my |the )?(?:cart|bag))?", t
        )
        hindi_remove = re.fullmatch(r"(.+?)\s+hata do", t)
        resize = re.fullmatch(
            r"(?:please )?(?:make (?:it|that)|(?:set )?(?:the )?quantity(?: to)?)\s+(\d+|one|two|three|do|teen)(?: please)?",
            t,
        )
        double = re.fullmatch(r"double (.+)", t)
        if remove_match or hindi_remove or resize or double or t == "do kar":
            remove = bool(remove_match or hindi_remove)
            ref = remove_match or hindi_remove or double
            matches = referenced_lines(items, ref[1]) if ref else items
            if len(matches) != 1:
                return dict(kind="clarify", text="Which dish should I change?")
            if resize:
                word = resize[1]
                amount = (
                    int(word)
                    if word.isdigit()
                    else {"one": 1, "two": 2, "three": 3, "do": 2, "teen": 3}[word]
                )
            elif double:
                amount = matches[0]["quantity"] * 2
            if not 1 <= amount <= 99:
                return dict(kind="clarify", text="Choose a quantity between 1 and 99.")
            await self.call(
                "add_to_cart",
                dish_id=matches[0]["id"],
                action="remove" if remove else "set",
                quantity=amount,
                expected_version=cart["version"],
                **({} if remove else guard(fields)),
            )
            return (
                dict(kind="edited", text="Removed from your cart.")
                if remove
                else await self.preview()
            )
        swap_match = re.match(
            r"^(?:please )?(?:swap|replace)\s+(.+?)\s+(?:for|with)\s+(.+)$", t
        )
        swap = bool(swap_match)
        s.pop("swap", None)
        if swap:
            original = referenced_lines(items, swap_match[1])
            if len(original) != 1:
                return dict(kind="clarify", text="Which item should I replace?")
            s["swap"] = original[0]["id"]
            amount = original[0]["quantity"]
            if "less spicy" in t:
                fields["max_spice"] = original[0]["spice_level"] - 1
                if fields["max_spice"] < 1:
                    fields["max_spice"] = 1
                    return dict(
                        kind="unavailable",
                        text="That’s already the mildest spice level.",
                    )
            t = swap_match[2]
        requested = keywords(t)
        parts = re.split(r"\s+or\s+", exclusions(t)[2])
        alternatives = list(dict.fromkeys(keywords(part) for part in parts))
        if "" in alternatives or len(alternatives) < 2:
            alternatives = []
        if len(alternatives) > 3:
            return dict(
                kind="clarify", text="Which three dishes should I compare first?"
            )
        cuisine = next(
            (
                r["cuisine"]
                for r in c.restaurants.values()
                if r["cuisine"].lower().rstrip("s") in t
            ),
            None,
        )
        if re.search("dessert|sweet|meetha", t):
            cuisine = "Desserts"
        if "biryani" in requested:
            cuisine = "Biryani"
        if t in {
            "something nice",
            "anything",
            "food",
            "hi",
            "hello",
            "kuch bhi",
            "order",
            "something",
            "i am hungry",
        }:
            return dict(
                kind="clarify",
                text="What sounds good right now, something spicy, light or sweet?",
            )
        blocked = set(fields["allergens"] + self.profile["allergens"])
        if ("egg" in blocked and "egg" in requested.split()) or (
            "shellfish" in blocked and re.search("prawn|crab|shrimp", requested)
        ):
            return dict(
                kind="refuse",
                text="That conflicts with your listed allergy. Would you like a different dish?",
            )
        cheaper_unit_price = None
        if "cheaper" in t:
            if items:
                if len(items) != 1:
                    return dict(
                        kind="clarify",
                        text="Which dish should I find a cheaper replacement for?",
                    )
                s["swap"] = items[0]["id"]
                amount = items[0]["quantity"]
                cheaper_unit_price = items[0]["price"] - 1
            elif offered:
                cheaper_unit_price = min(i["price"] for i in offered) - 1
        named = re.search(r"from (.+? \d+)\b", t)
        if named:
            requested = named[1]
        if not (
            requested
            or cuisine
            or named
            or swap
            or re.search(
                "spicy|dinner|lunch|breakfast|vegetarian|jain|teekh|mild|cheaper|khana|snack|under|quick|fast|light|bites",
                t,
            )
        ):
            proposal = await interpret(t, self.usage)
            self.model = bool(proposal)
            if not proposal.get("query") and not proposal.get("cuisine"):
                return dict(
                    kind="clarify",
                    text="Which dish or cuisine would you like me to look for?",
                )
            requested = proposal.get("query", "")
            cuisine = proposal.get("cuisine")
            for k in ["max_price", "max_eta"]:
                if k in proposal:
                    fields[k] = min(fields.get(k, 10**9), proposal[k])
            if any(k in proposal for k in ("max_price", "max_eta")):
                declare_meal_rules(
                    self.uid,
                    {k: fields[k] for k in ("max_price", "max_eta") if k in proposal},
                )
            amount = proposal.get("quantity", amount)
        args = dict(
            fields, query=requested, cuisine=cuisine, quantity=amount, limit=500
        )
        retained = [i for i in items if i["id"] != s.get("swap")]
        for line in retained:
            if not c.compatible(
                line, fields.get("diet", "nonveg"), fields["allergens"]
            ):
                return dict(
                    kind="clarify",
                    text=f"{line['name']} in your cart conflicts with your new dietary preferences. Which item would you like to remove or replace?",
                )
            if line["eta"] > fields.get("max_eta", float("inf")):
                return dict(
                    kind="clarify",
                    text=f"{line['name']} takes about {line['eta']} minutes. Would you like to replace it to meet your delivery time?",
                )
        available = remaining_budget(retained, fields, self.profile)
        if available is not None:
            args["max_price"] = max(0, available)
        if cheaper_unit_price is not None:
            ceiling = cheaper_unit_price * amount
            args["max_price"] = min(args.get("max_price", ceiling), ceiling)
        found, places = await self.match_dishes(
            args, alternatives, named, items, s.get("swap")
        )
        if "cheaper" in t:
            found.sort(key=lambda i: i["price"])
        if "quick" in t or "fast" in t:
            found.sort(key=lambda i: i["eta"])
        if "light" in t or "breakfast" in t:
            found.sort(
                key=lambda i: (
                    not re.search("idli|salad|sprouts|upma|dosa", i["name"], re.I)
                )
            )
        elif "suggest" in t:
            dayparts = {
                "lunch": "biryani|thali|rice|khichdi",
                "dinner": "paneer|curry|dal|bowl",
                "evening snacks": "vada|puri|chaat|pav",
                "late-night bites": "dosa|roll|noodles",
            }
            pattern = next(
                (words for period, words in dayparts.items() if period in t), None
            )
            if pattern:
                found.sort(key=lambda i: not re.search(pattern, i["name"], re.I))
        if not found:
            s["offers"] = []
            if requested and amount > 1:
                prices = [
                    d["price"]
                    for d in c.dishes.values()
                    if all(w in d["name"].lower() for w in requested.split())
                ]
                if prices and max(prices) * amount > 2000:
                    budget = self.profile.get("budget")
                    limit = f" Your saved limit is ₹{budget}." if budget else ""
                    return dict(
                        kind="high_value",
                        text=f"No local match for {amount} portions with these filters. Across the catalog this quantity can exceed ₹2,000.{limit} Should I look for fewer portions within your budget?",
                    )
            return dict(
                kind="unavailable",
                text="No match in "
                + self.profile["city"]
                + " with your current filters and cart. Would you like a different dish?",
            )
        offers = []
        for item in found:
            if not any(i["name"] == item["name"] for i in offers):
                offers.append(
                    item | {"restaurant": places[item["restaurant_id"]]["name"]}
                )
            if len(offers) == 3:
                break
        s["offers"] = offers
        wants_add = bool(
            re.search(r"\b(order|get me|add|chahiye|mangao|lao)\b", t)
            or (requested and amount > 1)
        )
        browsing = bool(
            re.search(
                r"\b(don't|do not|don't add|just browsing|browse|only show|show me|recommend)\b",
                t,
            )
        )
        if not alternatives and (swap or (wants_add and not browsing)):
            pick = offers[0]
            await self.call(
                "add_to_cart",
                dish_id=pick["id"],
                quantity=amount,
                expected_version=cart["version"],
                action="replace" if swap else "add",
                replace_id=s.pop("swap", None),
                **guard(fields),
            )
            return await self.preview()
        return dict(
            kind="offers",
            offers=offers,
            text=(
                "Yeh options mile! " if re.search("kuch|teekha|khana|meetha", t) else ""
            )
            + "Here’s what matches in "
            + self.profile["city"]
            + ". Choose a dish to see the full cart.",
        )

    async def respond(self, *args):
        try:
            result = await self.run(*args)
        except Problem as e:
            result = dict(kind="error", text=str(e))
        if self.saved_allergens:
            names = ", ".join(a.replace("_", " ") for a in self.saved_allergens)
            result["text"] += f" I’ve saved {names} in your allergen preferences."
        with connect(True) as db:
            db.execute(
                "UPDATE users SET chat=? WHERE id=?", (json.dumps(self.state), self.uid)
            )
            rules = meal_rules(db, self.uid)
            profile = user(db, self.uid)["profile"]
        for chunk in re.findall(r"\S+\s*", result["text"]):
            await self.send("delta", chunk)
            await asyncio.sleep(0.018)
        await self.send(
            "done",
            result
            | {
                "cart": c.view(self.uid).model_dump(),
                "meal_rules": rules,
                "profile": profile,
                "calls": self.calls,
                "model": self.model,
                "usage": self.usage,
                "preferences": self.state.get("fields", {}),
            },
        )
