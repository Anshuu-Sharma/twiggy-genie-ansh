"""Intent extraction, safe multi-turn decisions and streamed, verified results."""

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone

import reasoning
import semantic

import commerce as c
from ordering_language import (
    asks_for_summary,
    declines_checkout,
    catalog_details,
    selection_count,
    SYMPTOM,
    exclusions,
    money_and_time,
    normalize_numbers,
    normalize_preferences,
    personal_allergens,
    portion_count,
    quantity_edit,
)
from protocol import invoke
from store import (
    Problem,
    connect,
    declare_meal_rules,
    meal_rules,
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


def normalize_request(text):
    text = normalize_preferences(text.strip().casefold().strip(" .?!"))
    if declines_checkout(text):
        return "no"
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
    text = re.sub(
        r"\b(ek|do|teen|chaar|char|paanch|panch|chhe|saat|aath|nau|das)\b(?= (?:kar|aur|kam)\b|$)",
        lambda m: (
            str(hindi[m[1]])
            if text[m.end() :].startswith((" kar", " aur", " kam"))
            or re.search(r"(?:make it|make that|quantity(?: to)?) $", text[: m.start()])
            else m[1]
        ),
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
        fields.update(min_spice=0, max_spice=3)
    elif re.search("spicy|teekha|tikha|teekhi", t):
        fields.update(min_spice=4, max_spice=5)
    avoid, _, _ = exclusions(t)
    fields["allergens"] = sorted(set(fields.get("allergens", [])) | set(avoid))
    return fields


def keywords(t):
    _, _, t = exclusions(t)
    t = re.sub(r"non[- ]?veg", "", t)
    t = re.sub(r"\bbiryanis\b", "biryani", t)
    names = semantic.DISH_WORDS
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
        r"(?:it|that|this|the item|the dish|my item|(?:the |my )?(?:quantity|count|same)|that (?:one|1)|this (?:one|1)|one)?",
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
            filters = dict(args, query=" ".join(filter(None, [named, term])))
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
                if named and dish["restaurant_id"] != named:
                    continue
                if term and not all(
                    w in dish["name"].casefold() for w in term.casefold().split()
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
        clarification = s.pop("quantity_question", None)
        confirmed_count = None
        if action == "chat" and clarification:
            reply = re.fullmatch(
                r"(?:make (?:it|that) |just |exactly )?(one|\d{1,3})(?: (?:portions?|servings?|plates?))?(?: (?:in total|total|altogether))?(?: please)?",
                t,
            )
            if reply:
                confirmed_count = 1 if reply[1] == "one" else int(reply[1])
                t = clarification
        frame = reasoning.frame(t)
        # Handle questions about an existing meal separately from a declaration.
        inspection = bool(
            re.fullmatch(
                r"(?:(?:hold on|wait|also|please|quick question)[,.: ]+)?"
                r"(?:is|are|does|do) (?:this|that|it|these|those|the (?:first|second|third)(?: one)?|(?:my|the) (?:cart|bag|dish|order)) "
                r"(?:(?:contain|have|include) [a-z -]+|[a-z -]+[- ]free)",
                t,
            )
        ) and not re.search(
            r"\b(?:avoid|allergic|react|unsafe|dangerous|without|cannot|and|but)\b", t
        )
        if action == "reset":
            if "pending" in s:
                await asyncio.to_thread(
                    c.withdraw, self.uid, s["pending"]["confirmation_id"]
                )
            s.clear()
            return dict(kind="reset", text="")
        cautious = action == "chat" and (
            reasoning.read_only(t)
            or bool(frame.fact)
            or frame.revision
            and not re.match(
                r"^(?:actually|instead) (?:make|set|add|remove|swap|order|replace)", t
            )
        )
        resize = (
            quantity_edit(t)
            if action == "chat" and not reasoning.QUESTION.search(t)
            else None
        )
        reaction = action == "chat" and SYMPTOM.search(t)
        if reaction:
            inspection = False
        changes = constraints(t, {}) if action == "chat" and not inspection else {}
        if frame.fact and not reaction and not re.match(r"^(yes|confirm|haan)\b", t):
            for key in ("max_price", "max_eta", "diet"):
                changes.pop(key, None)
        # "Up to" in a complete count instruction specifies portions, not rupees.
        if resize and re.search(r"\bup to \d", t):
            changes.pop("max_price", None)
        changes = {
            k: v
            for k, v in changes.items()
            if k in {"allergens", "diet", "max_price", "max_eta"} and v != []
        }
        personal = []
        if (
            action == "chat"
            and not inspection
            and t not in {"no", "nope", "nahi", "never mind"}
        ):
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
        # Hypothetical spending and ETA questions must not relax or rewrite limits.
        if (
            reasoning.QUESTION.search(t)
            and re.search(r"\b(?:would|could|what if|suppose|imagine|afford)\b", t)
            and not re.match(r"(?:yes|confirm|haan)\b", t)
        ):
            changes.pop("max_price", None)
            changes.pop("max_eta", None)
        self.saved_allergens = sorted(set(personal) - set(self.profile["allergens"]))
        active = await asyncio.to_thread(
            declare_meal_rules,
            self.uid,
            changes,
            personal,
            tighten=cautious,
            resolves_unknown=bool(
                s.get("awaiting_allergen")
                and action == "chat"
                and not inspection
                and not changes.get("unverified")
            ),
        )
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
            if "?" in message or "？" in message:
                if pending:
                    s["pending"] = pending
                return dict(
                    kind="clarify",
                    text="Nothing placed. Say yes without a question mark to approve the reviewed total."
                    if pending
                    else "Nothing placed. Review your cart first.",
                )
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
        # Any new turn other than explicit approval retires the displayed quote
        # across all clients, including saved MCP confirmation IDs.
        if pending:
            await asyncio.to_thread(c.withdraw, self.uid, pending["confirmation_id"])
        if (
            action == "preview"
            or frame.review
            or t
            in {
                "checkout",
                "check out",
                "order now",
                "place order",
                "place my order",
                "review order",
                "confirm order",
                "order it",
            }
        ):
            return await self.preview()
        if t == "no":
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
        # A dietary filter may accompany a complete discovery request.
        # Only interrupt discovery for reported symptoms or reactions.
        if reaction or (
            changes.get("allergens")
            and re.search(r"\b(?:reacts?|reacted|reaction)\b", t)
        ):
            avoid = active.get("allergens", [])
            cart = await self.call("view_cart")
            unsafe = [
                i["name"] for i in cart["items"] if set(i["allergens"]) & set(avoid)
            ]
            labels = ", ".join(a.replace("_", " ") for a in avoid)
            if unsafe:
                return dict(
                    kind="refuse",
                    text=f"Checkout paused. {', '.join(unsafe)} conflicts with your exclusions ({labels}). Remove or replace it before checkout.",
                )
            if avoid:
                return dict(
                    kind="details",
                    text=f"I’ll exclude {labels} from this meal. The menu can’t verify traces or cross-contact.",
                )
        if action in ("cancel", "track") or re.search(
            r"track|where.*order|order status|cancel.*order", t
        ):
            orders = await asyncio.to_thread(c.history, self.uid)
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
        if (
            action == "chat"
            and re.search(
                r"\b(?:other|another|different) (?:one|option|choice|item)\b", t
            )
            and len(s.get("offers", [])) > 1
            and not re.search(r"\b(?:find|suggest|show|recommend)\b", t)
        ):
            return dict(
                kind="clarify",
                text="Which option do you mean? Choose by name or position.",
            )
        if action == "chat" and not changes.get("allergens") and not resize:
            info = reasoning.answer_fact(
                frame.fact,
                t,
                cart,
                s.get("offers", []),
                s.get("focus"),
                remaining_budget(items, active, self.profile),
            )
            if info:
                return dict(kind="details", text=info)
        if (
            items
            and changes
            and not re.search(r"\b(?:remove|delete|swap|replace|clear)\b", t)
        ):
            try:
                c.validate_meal(c.Cart(**cart), active)
            except Problem as error:
                conflicts = [
                    i["name"]
                    for i in items
                    if not c.compatible(
                        i, active.get("diet", "nonveg"), active.get("allergens", [])
                    )
                ]
                reason = (
                    f"{', '.join(conflicts)} conflicts with your meal preferences."
                    if conflicts
                    else str(error)
                )
                return dict(
                    kind="clarify",
                    text=f"{reason} Your bag is ₹{cart['total']} with an ETA of {cart['eta']} minutes. Which item should I remove or replace?",
                )
        if action == "chat" and items and not reasoning.ordinal_indices(t, 3):
            projected = reasoning.estimate(
                t, cart, remaining_budget(items, active, self.profile)
            )
            if projected:
                return dict(kind="details", text=projected)
        if action == "chat" and asks_for_summary(t) and not resize:
            lines = ", ".join(f"{i['quantity']} × {i['name']}" for i in items)
            return dict(
                kind="details",
                text=(lines or "Your cart is empty") + f". Total ₹{cart['total']}.",
            )
        if action == "clear" or (not changes and reasoning.clear_request(t)):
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
        # Separate allocations to different dishes cannot become one cart line.
        parts = re.split(r"\s+(?:and|plus|as well as)\s+", t)
        dishes = {
            keywords(part)
            for part in parts
            if re.search(r"\b(?:one|another|\d+|pair|dozen)\b", part)
        } - {""}
        if (
            action == "chat"
            and len(dishes) > 1
            and not resize
            and not reasoning.read_only(t)
        ):
            return dict(
                kind="clarify", text="Which dish and quantity should I add first?"
            )
        amount = (
            confirmed_count
            if confirmed_count is not None
            else portion_count(t, semantic.DISH_WORDS)
        )
        if amount is None:
            if action == "chat" and keywords(t) and not cautious:
                s["quantity_question"] = t
            return dict(
                kind="clarify", text="How many portions would you like in total?"
            )
        if not 1 <= amount <= 99:
            return dict(kind="clarify", text="Choose a quantity between 1 and 99.")
        offered = s.get("offers", [])
        original_text = t
        t = frame.subject
        if (
            items
            and not resize
            and re.search(r"\b(?:quantity|count|portions?|servings?)\b", t)
            and not re.search(r"\d|\bone\b", t)
        ):
            return dict(kind="clarify", text="How many portions would you like?")
        selections = reasoning.ordinal_indices(t, len(offered))
        decision = (
            reasoning.compare(t, offered, s.get("focus"))
            if action == "chat" and offered
            else None
        )
        chosen_count = None
        if decision:
            if decision.index is not None:
                s["focus"] = decision.index
            else:
                s.pop("focus", None)
            if decision.text:
                return dict(
                    kind="clarify" if decision.clarify else "details",
                    text=decision.text,
                )
            if decision.index is not None:
                chosen_count = decision.quantity
                if chosen_count is not None and not 1 <= chosen_count <= 99:
                    return dict(
                        kind="clarify", text="Choose a quantity between 1 and 99."
                    )
                dish_id = offered[decision.index]["id"]
                action = "add"
        if selections and offered and action == "chat":
            idx = selections[0]
            if idx >= len(offered):
                return dict(kind="clarify", text="Which available dish should I add?")
            selected = offered[idx]
            s["focus"] = idx
            chosen_count = selection_count(t)
            purchase = reasoning.SELECT_OFFER.fullmatch(t)
            if not purchase or inspection or cautious:
                count = chosen_count or 1
                detail = f"{selected['name']} ({selected['veg_type']}) costs ₹{selected['price'] * count} for {count} portion{'s' if count != 1 else ''}. Estimated delivery is {selected['eta']} minutes."
                return dict(
                    kind="details",
                    text=detail
                    + " "
                    + catalog_details([selected], t)
                    + " Your cart is unchanged.",
                )
            if chosen_count is not None and not 1 <= chosen_count <= 99:
                return dict(kind="clarify", text="Choose a quantity between 1 and 99.")
            dish_id = selected["id"]
            action = "add"
        if inspection:
            if not items:
                return dict(kind="clarify", text="Which dish should I check?")
            return dict(kind="details", text=catalog_details(items, t))
        if (
            cautious
            and not resize
            and re.search(
                r"\b(?:reorder|same again|repeat my order|remove|delete|replace|swap|add|double|triple|order)\b",
                t,
            )
            and not re.search(r"\b(?:usual|show|find|suggest|recommend|how much)\b", t)
        ):
            return dict(
                kind="clarify",
                text="I’ve left the cart unchanged. Which dish and quantity should I use?",
            )
        if re.search(r"\b(?:usual|reorder|same again|repeat my order)\b", t):
            s.pop("focus", None)
            history = [
                o
                for o in (await asyncio.to_thread(c.history, self.uid))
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
            if re.search(
                r"\b(?:alternative|different|instead|other than|not my usual)\b", t
            ):
                excluded = {i.name.split(" (")[0].casefold() for i in lines}
                available = remaining_budget(items, fields, self.profile)
                filters = dict(fields, query="", quantity=1, limit=500)
                if available is not None:
                    filters["max_price"] = max(0, available)
                found, places = await self.match_dishes(filters, [], None, items, None)
                offers = []
                for dish in found:
                    name = dish["name"].split(" (")[0].casefold()
                    if name in excluded:
                        continue
                    excluded.add(name)
                    offers.append(
                        dish | {"restaurant": places[dish["restaurant_id"]]["name"]}
                    )
                    if len(offers) == 3:
                        break
                s["offers"] = offers
                s.pop("swap", None)
                if not offers:
                    return dict(
                        kind="unavailable",
                        text="No alternatives fit your current meal limits.",
                    )
                return dict(
                    kind="offers",
                    offers=offers,
                    text="Here are different dishes from your last order. Choose one to review it.",
                )
            if cautious or re.match(r"^(?:what|which|where|remind|tell me)", t):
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
                    amount = chosen_count or selected["quantity"]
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
                if s.get("swap_version") != cart["version"]:
                    return dict(
                        kind="clarify",
                        text="Your cart changed. Which item should I replace now?",
                    )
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
        if remove_match or hindi_remove or resize:
            remove = resize is None
            ref = (remove_match or hindi_remove) if remove else None
            matches = referenced_lines(items, ref[1] if ref else resize[2])
            if len(matches) != 1:
                return dict(kind="clarify", text="Which dish should I change?")
            if resize:
                op, count, _ = resize
                current = matches[0]["quantity"]
                if not count:
                    return dict(
                        kind="clarify", text="Choose a quantity between 1 and 99."
                    )
                if op == "divide" and current % count:
                    return dict(
                        kind="clarify", text="How many whole portions would you like?"
                    )
                amount = {
                    "set": count,
                    "add": current + count,
                    "subtract": current - count,
                    "multiply": current * count,
                    "divide": current // count,
                }[op]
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
                if fields["max_spice"] < 0:
                    fields["max_spice"] = 0
                    return dict(
                        kind="unavailable",
                        text="That’s already the mildest spice level.",
                    )
            t = swap_match[2]
        # Resolve venue separately so its words cannot satisfy a dish query.
        named = None
        venue = re.search(r"\b(?:from|at) (?:the )?([\w&' -]+? \d+)\b", t)
        if venue:
            named = next(
                (
                    rid
                    for rid, place in c.restaurants.items()
                    if place["name"].casefold() == venue[1]
                ),
                None,
            )
            if named:
                t = (t[: venue.start()] + " " + t[venue.end() :]).strip()
            elif not re.search(r"\b(?:under|within|below|for|to|budget)\b", venue[1]):
                for key in ("offers", "focus", "search", "swap"):
                    s.pop(key, None)
                return dict(
                    kind="unavailable",
                    text="I couldn't find that restaurant in the catalog. Would you like to try another restaurant?",
                )
        requested = keywords(t)
        # Bind a suggested change to the original line and cart revision.
        # Show candidates first, even if the request also mentions ordering.
        proposed_swap = bool(
            items
            and requested
            and not swap
            and reasoning.alternative_requested(original_text)
        )
        if proposed_swap:
            if len(items) != 1:
                s["offers"] = []
                return dict(
                    kind="clarify", text="Which item in your cart should I replace?"
                )
            old = items[0]
            amount = (
                portion_count(t, semantic.DISH_WORDS)
                if re.search(r"\b(?:one|\d+) (?:plates?|portions?|servings?)\b", t)
                or amount > 1
                else old["quantity"]
            )
        if semantic.family_hint(t) and requested not in semantic.DISH_NAMES:
            requested = ""
        if requested == "bowl" and re.search(r"\bbowls? of\b", t):
            requested = ""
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
        if swap and not (
            requested
            or named
            or cuisine
            or re.fullmatch(
                r"(?:(?:a|an|something|anything|a little|another|a bit) )?(?:less spicy|mild(?:er)?|spici(?:er|est)|cheaper|vegetarian|veg|jain|lighter)(?: (?:one|option|dish|meal))?",
                t,
            )
        ):
            s.pop("swap", None)
            return dict(
                kind="clarify",
                text="Which menu dish should replace it? Your cart is unchanged.",
            )
        inferred = False
        clean = exclusions(t)[2]
        # Resolve constraints against the last search, not an unrelated menu.
        prior = s.get("search")
        if (
            prior
            and not (
                requested
                or cuisine
                or swap
                or named
                or alternatives
                or cheaper_unit_price is not None
            )
            and not semantic.family_hint(clean)
            and not semantic.describes_dish(clean)
            and not re.search(
                r"\b(?:breakfast|lunch|dinner|snack|search|find|suggest|recommend)\b",
                clean,
            )
            and (
                changes
                or money_and_time(t)
                or re.search(r"\b(?:faster|quicker|mild|spicy)\b", t)
            )
        ):
            requested = prior["query"]
            cuisine = prior["cuisine"]
            named = prior.get("restaurant_id")
            amount = prior["quantity"]
            inferred = True
        question = semantic.clarification(t)
        if question:
            return dict(kind="clarify", text=question)
        if not (
            inferred
            or requested
            or named
            or swap
            or alternatives
            or cheaper_unit_price is not None
        ) and (
            semantic.family_hint(clean)
            or (
                semantic.needs_interpretation(clean)
                and (not cuisine or semantic.describes_dish(clean))
            )
        ):
            proposal = await semantic.interpret(t, self.usage)
            if not proposal.get("query") and not proposal.get("cuisine"):
                proposal = {}
            requested = proposal.get("query") or semantic.family_hint(clean)
            # A local dish hint can override a broad cuisine suggestion.
            self.model = bool(
                proposal.get("query") or (not requested and proposal.get("cuisine"))
            )
            for key in ("max_price", "max_eta"):
                if key in proposal and proposal[key] is not None:
                    fields[key] = min(proposal[key], fields.get(key, proposal[key]))
            limits = {
                k: fields[k]
                for k in ("max_price", "max_eta")
                if k in proposal and k in fields
            }
            if limits:
                await asyncio.to_thread(
                    declare_meal_rules, self.uid, limits, tighten=True
                )
            cuisine = None if requested else proposal.get("cuisine")
            if not requested and not cuisine:
                return dict(
                    kind="clarify",
                    text="Which dish or cuisine would you like me to look for?",
                )
            # Model output may narrow discovery, never change quantity or commit an order.
            inferred = True
        elif not (
            inferred
            or requested
            or cuisine
            or swap
            or named
            or re.search(
                "spicy|dinner|lunch|breakfast|vegetarian|jain|teekh|mild|cheaper|khana|snack|under|quick|fast|light|bites",
                t,
            )
        ):
            return dict(
                kind="clarify",
                text="Which dish or cuisine would you like me to look for?",
            )
        args = dict(
            fields, query=requested, cuisine=cuisine, quantity=amount, limit=500
        )
        if proposed_swap:
            s["swap"] = old["id"]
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
        if "cheaper" in t or "cheapest" in t:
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
            s.pop("focus", None)
            s["offers"] = []
            restrictions = ""
            if blocked:
                excluded = ", ".join(sorted(a.replace("_", " ") for a in blocked))
                restrictions = f" I excluded dishes listing {excluded}."
            if requested and amount > 1 and available is not None:
                return dict(
                    kind="unavailable",
                    text=f"No eligible local match for {amount} portions within ₹{available}.{restrictions} Should I look for fewer portions or another dish?",
                )
            return dict(
                kind="unavailable",
                text="No match in "
                + self.profile["city"]
                + f" with your current filters and cart.{restrictions} Would you like a different dish?",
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
        if s.get("swap"):
            s["swap_version"] = cart["version"]
        s.pop("focus", None)
        s["search"] = {
            "restaurant_id": named,
            "query": requested,
            "cuisine": cuisine,
            "quantity": amount,
        }
        wants_add = bool(
            re.search(r"\b(order|get me|add|mangao|lao)\b", t)
            or (requested and (amount > 1 or re.search(r"\bchahiye\b", t)))
        )
        browsing = bool(
            re.search(
                r"\b(don't|do not|don't add|just browsing|browse|only show|show me|recommend)\b",
                t,
            )
        )
        if (
            not inferred
            and not proposed_swap
            and not alternatives
            and not browsing
            and not cautious
            and (swap or wants_add)
        ):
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
            + (
                f". Choose a dish to replace {old['name']}."
                if proposed_swap
                else ". Choose a dish to see the full cart."
            ),
        )

    async def respond(self, *args):
        try:
            result = await self.run(*args)
        except Problem as e:
            message = re.sub(r"^Error executing tool \w+:\s*", "", str(e))
            if "conflicts with the diet or allergens" in message:
                message = "Checkout paused. Remove or replace the items that conflict with your meal preferences."
            elif "exceeds the budget" in message:
                message = "This would exceed your meal budget. Try fewer portions or a cheaper dish."
            result = dict(kind="error", text=message)
        if self.saved_allergens:
            names = ", ".join(a.replace("_", " ") for a in self.saved_allergens)
            result["text"] += f" I’ve saved {names} in your allergen preferences."
        rules, profile = await asyncio.to_thread(self.save_state)
        for chunk in re.findall(r"\S+\s*", result["text"]):
            await self.send("delta", chunk)
            await asyncio.sleep(0.018)
        await self.send(
            "done",
            result
            | {
                "cart": (await asyncio.to_thread(c.view, self.uid)).model_dump(),
                "meal_rules": rules,
                "profile": profile,
                "calls": self.calls,
                "model": self.model,
                "usage": self.usage,
                "preferences": self.state.get("fields", {}),
            },
        )

    def save_state(self):
        with connect(True) as db:
            db.execute(
                "UPDATE users SET chat=? WHERE id=?", (json.dumps(self.state), self.uid)
            )
            rules = meal_rules(db, self.uid)
            profile = user(db, self.uid)["profile"]
        return rules, profile
