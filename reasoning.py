"""Resolve references over actual catalog results. No database or mutation access."""

import re
from dataclasses import dataclass
from commerce import EXTRA_APPROVAL_LIMIT
from ordering_language import catalog_details, money_and_time, selection_count

# Subject, measurement and direction are separate from the action being requested.
ORDINAL = {
    "first": 0,
    "1st": 0,
    "second": 1,
    "2nd": 1,
    "third": 2,
    "3rd": 2,
    "last": -1,
}
METRICS = {
    "price": (
        r"cheap\w*|least expensive|lowest (?:price|cost)|most affordable|budget friendly",
        r"most expensive|priciest|highest price",
    ),
    "eta": (
        r"fast\w*|quick\w*|soon\w*|earli\w*|shortest (?:wait|eta)|least time",
        r"slow\w*|longest wait",
    ),
    "spice_level": (
        r"mild\w*|least spicy|less spicy|least heat",
        r"spiciest|most spicy|hottest",
    ),
}
QUESTION = re.compile(
    r"\b(?:what|which|how|why|when|whether|compare|difference|suppose|imagine|hypothetical\w*|would it|would that|would this|would i|could i afford|can i afford|is there|is it|does it)\b"
)
CONDITION = re.compile(
    r"\b(?:if|unless|provided|providing|assuming|as long as|only when|only after|until|maybe|might|wait|hold on|not yet|don't|do not|never|instead of)\b"
)
CHOICE = re.compile(
    r"^(?:please )?(?:choose|pick|select|add|take|order|go with|get me|give me|i want|(?:i|we)(?:'ll| will) (?:take|have|go with))\b"
)


def read_only(text):
    return bool(QUESTION.search(text) or CONDITION.search(text))


def ordinal_indices(text, size):
    keys = re.findall(r"\b(?:" + "|".join(ORDINAL) + r")\b", text)
    return list(dict.fromkeys(size - 1 if ORDINAL[k] < 0 else ORDINAL[k] for k in keys))


# Parse the whole selection. Extra clauses, negation, and conditions cannot
# be stripped away to turn a question into a cart write.
SELECT_OFFER = re.compile(
    r"(?:(?:can|could|would|will) you )?(?:please |kindly )?"
    r"(?:(?:add|choose|pick|select|take|order|get me|give me|go with|i want|"
    r"(?:i|we)(?:'ll| will) (?:take|go with|have)|(?:put|place|pop|drop|throw|stick)(?= .+ (?:in|into|to) (?:my |the |our )?(?:cart|basket|bag))) )?"
    r"(?:(?:\d+|one)(?: (?:portions?|plates?|servings?))?(?: of)? )?"
    r"(?:the )?(?:" + "|".join(ORDINAL) + r")(?: one| option| item| dish)?"
    r"(?: (?:in|into|to) (?:my |the |our )?(?:cart|basket|bag))?(?:,? please)?"
)


def alternative_requested(text):
    """A conversational change of dish should offer replacements for review."""
    if read_only(text) or re.search(
        r"\b(?:also|as well|another|extra|keep|alongside|not|plus)\b", text
    ):
        return False
    return bool(
        re.search(
            r"\b(?:instead(?: please)?$|(?:switch|change|swap) (?:it |that |this )?(?:to|for)|"
            r"(?:changed (?:my|our) mind|(?:i|we)(?:'d| would) rather)\b)",
            text,
        )
    )


def describe(item):
    return f"{item['name']} (₹{item['price']} each, {item['eta']} min, spice {item['spice_level']}/5)"


def metric(text):
    for key, patterns in METRICS.items():
        for highest, pattern in enumerate(patterns):
            if re.search(r"\b(?:" + pattern + r")\b", text):
                return key, max if highest else min


@dataclass(frozen=True)
class Decision:
    text: str = ""
    index: int | None = None
    quantity: int | None = None
    clarify: bool = False


def compare(text, offers, focus=None):
    """Return a read-only answer, a scoped selection or no applicable intent."""
    if not offers:
        return None
    indices = ordinal_indices(text, len(offers))
    if any(i >= len(offers) for i in indices):
        return Decision(
            "That option isn't in the current list. Which displayed item do you mean?",
            clarify=True,
        )
    if (
        re.search(
            r"\b(?:search|suggest|find|show|recommend|alternative|alternatives)\b", text
        )
        and not indices
        and not re.search(r"\b(?:these|those|among|listed)\b", text)
    ):
        return None
    measure = metric(text)
    comparing = bool(
        re.search(
            r"\b(?:compare|difference|versus|vs|between|together|combined|both|which|of (?:these|those|them))\b",
            text,
        )
    )
    relative = bool(re.search(r"\b(?:it|that|this|same one|that one|this one)\b", text))
    choose = None if read_only(text) else CHOICE.match(text)
    if len(indices) > 1 and not comparing and not QUESTION.search(text):
        return Decision("Which single option should I use first?", clarify=True)
    if measure and (
        comparing
        or indices
        or re.search(r"\b(?:one|option|dish|item)\b", text)
        or (choose and not re.search(r"\b(?:me|something|anything)\b", text))
    ):
        key, extreme = measure
        pool = indices or list(range(len(offers)))
        value = extreme(offers[i][key] for i in pool)
        winners = [i for i in pool if offers[i][key] == value]
        if len(winners) > 1:
            return Decision(
                "It's a tie. "
                + "; ".join(describe(offers[i]) for i in winners)
                + ". Which option do you prefer?",
                clarify=True,
            )
        i = winners[0]
        if choose and not indices:
            # Permit writes only when every word belongs to one complete selection.
            measure_words = "|".join(
                pattern for pair in METRICS.values() for pattern in pair
            )
            if re.fullmatch(
                r"(?:(?:\d+|one)(?: of)? )?(?:the )?(?:"
                + measure_words
                + r")(?: one| option| item| dish)?(?: please)?",
                text[choose.end() :].strip(),
            ):
                return Decision(index=i, quantity=selection_count(text))
        return Decision(
            f"Option {i + 1} leads on {key.replace('_', ' ')}: {describe(offers[i])}.",
            i,
        )
    if comparing and (
        len(indices) >= 2
        or not indices
        and re.search(r"\b(?:compare|difference|together|combined|both)\b", text)
    ):
        if (
            not indices
            and len(offers) > 2
            and not re.search(r"\b(?:all|compare)\b", text)
        ):
            return Decision("Which two options should I compare?", clarify=True)
        group = [offers[i] for i in indices] if indices else offers
        prices = [i["quantity"] * i["price"] for i in group]
        note = (
            " They require separate orders."
            if len({i["restaurant_id"] for i in group}) > 1
            else ""
        )
        return Decision(
            "; ".join(describe(i) for i in group)
            + f". Combined ₹{sum(prices)}, price difference ₹{max(prices) - min(prices)}."
            + note
        )
    if relative and not indices and focus is not None and 0 <= focus < len(offers):
        if choose and re.fullmatch(
            r"(?:the )?(?:that|this|it|same)(?: one| option| dish)?(?: please)?",
            text[choose.end() :].strip(),
        ):
            return Decision(index=focus)
        if QUESTION.search(text) and re.search(
            r"\b(?:cost|price|long|spicy|much|allergens?)\b", text
        ):
            return Decision(
                describe(offers[focus]) + ". " + catalog_details([offers[focus]], text),
                focus,
            )
    return None


def estimate(text, cart, remaining):
    """Use the cart snapshot for counterfactual totals, never an inferred write."""
    approval = bool(
        re.search(
            r"\b(?:approvals?|consent|confirmation|permission|confirmations)\b", text
        )
        and re.search(r"\b(?:is|do|would|will|need|require|how|when)\b", text)
    )
    if not cart["items"] or not (QUESTION.search(text) or approval):
        return None
    if (
        re.search(r"\b(?:budget|left|remaining|spend)\b", text)
        and remaining is not None
        and not re.search(r"\d", text)
    ):
        return f"Your bag is ₹{cart['total']}. " + (
            f"₹{remaining} remains."
            if remaining >= 0
            else f"You're ₹{-remaining} over budget."
        )
    if not re.search(
        r"\b(?:cost|total|bill|afford|how much|what if|suppose|imagine|would|price)\b",
        text,
    ):
        return None
    count = selection_count(text)
    number = re.search(
        r"\b(?:it|that|to|were|had|for|ordered|made|need(?:ed)?|want(?:ed)?|took|chose|got|bought|requested|selected) (\d{1,3}|one)\b",
        text,
    )
    if number and not money_and_time(text):
        count = 1 if number[1] == "one" else int(number[1])
    change = re.search(r"\b(\d{1,3}|one) (?:extra|more|additional|fewer|less)\b", text)
    if change:
        count = 1 if change[1] == "one" else int(change[1])
    if re.search(r"\b(?:double|triple)\b", text):
        factor = 3 if "triple" in text else 2
    else:
        factor = None
    if not factor and not count:
        if approval:
            return f"Orders above ₹{EXTRA_APPROVAL_LIMIT:,} require two approvals. Your current total is ₹{cart['total']}."
        return None
    if len(cart["items"]) != 1:
        return "Which dish should I use for that calculation? Your bag is unchanged."
    item = cart["items"][0]
    if factor:
        count = item["quantity"] * factor
    elif change and re.search(r"\b(?:less|fewer)\b", text):
        count = item["quantity"] - count
    elif re.search(r"\b(?:add|extra|more|additional)\b", text):
        count += item["quantity"]
    if not 1 <= count <= 99:
        return "Choose a quantity between 1 and 99. Your cart is unchanged."
    total = count * item["price"]
    note = ""
    if remaining is not None:
        delta = remaining + cart["total"] - total
        note = (
            f" That is ₹{-delta} over budget."
            if delta < 0
            else f" You would have ₹{delta} left."
        )
    if change:
        difference = total - cart["total"]
        note += f" That’s ₹{abs(difference)} {'extra' if difference > 0 else 'less'}."
    if approval or total > EXTRA_APPROVAL_LIMIT:
        note += (
            " That requires two approvals."
            if total > EXTRA_APPROVAL_LIMIT
            else " One approval is required."
        )
    return f"{count} × {item['name']} would cost ₹{total}.{note} Your bag is unchanged."


# Interpret the subject of a turn before extracting numbers and restrictions.
# Prices in a question are comparison operands, not new spending instructions.
@dataclass(frozen=True)
class Frame:
    subject: str
    fact: str | None
    review: bool
    revision: bool


def frame(text):
    words = set(re.findall(r"[a-z]+", text))
    question = bool(
        QUESTION.search(text)
        or re.search(
            r"\b(?:is|are|does|do|will|can|could) (?:this|my|our|the|it|that|these|those|any)\b",
            text,
        )
    )
    fact = None
    if question and not re.search(
        r"\b(?:find|show me options|suggest|recommend|looking for|can you order)\b",
        text,
    ):
        if words & {
            "allergens",
            "allergen",
            "ingredients",
            "ingredient",
            "contain",
            "contains",
            "include",
            "includes",
            "free",
            "vegetarian",
            "vegan",
            "veg",
            "jain",
            "gluten",
            "peanuts",
            "dairy",
            "nuts",
        }:
            fact = "contents"
        elif words & {
            "arrival",
            "arrive",
            "arrives",
            "eta",
            "long",
            "time",
            "minutes",
            "delivery",
            "delivered",
            "late",
        }:
            fact = "eta"
        elif words & {
            "total",
            "price",
            "prices",
            "much",
            "bill",
            "cost",
            "costs",
            "amount",
            "afford",
            "budget",
            "left",
            "pay",
            "spend",
        } or money_and_time(text):
            fact = "price"
        elif words & {"hot", "spicy", "spice", "mild"}:
            fact = "spice"
    review = bool(
        re.fullmatch(
            r"(?:please )?(?:review|preview|check out|checkout)(?: (?:my|our|the|this))?(?: (?:order|bag|cart|bill))?(?: again| once more)?(?:,? please)?",
            text,
        )
    )
    # Asking to inspect the pending quote is a read action, even when
    # the user mentions committing to it later. Only explicit assent places.
    if not CONDITION.search(text) and not re.search(
        r"\b(?:change|edit|remove|add|replace|cancel|swap)\b", text
    ):
        review |= bool(
            words & {"breakdown", "summary", "preview", "review", "receipt", "bill"}
            and words
            & {
                "review",
                "again",
                "repeat",
                "reopen",
                "redisplay",
                "itemized",
                "itemised",
            }
        )
    # Discourse ordinals do not name a dish. Preserve the full utterance for
    # safety extraction, but bind dish names to the latest requested subject.
    subject = re.sub(
        r"^(?:on (?:second|further) (?:thoughts?|consideration)|actually|instead|rather)[, ]+",
        "",
        text,
    )
    clauses = re.split(
        r"(?:[,;.!]\s*|\b(?:rather|instead|but)\b)\s*(?=(?:please )?(?:show|find|suggest|recommend|i(?:'d| would)? (?:like|want)|let's see|see)\b)",
        subject,
    )
    if re.search(
        r"\b(?:forget|ignore|skip|rather|instead|not|never mind|changed|switch)\b", text
    ):
        subject = clauses[-1]
    # Separate the preferred alternative from a rejected one. The full
    # message has already been retained for dietary and safety processing.
    choice = re.split(
        r"(?:,\s*|\s+)(?:not|rather than|instead of)\s+(?!too|more|less|over|under|spicy|hot)",
        subject,
        maxsplit=1,
    )
    if (
        len(choice) > 1
        and choice[0]
        and not re.search(
            r"\b(?:do|should|must|would|could|will|can|may|is|are|was|were|did)$",
            choice[0],
        )
    ):
        subject = choice[0]
    return Frame(subject, fact, review, subject != text)


def answer_fact(fact, text, cart, offers, focus, remaining):
    """Resolve a question against a bag or visible offers. Never write state."""
    if (
        not fact
        or ordinal_indices(text, len(offers))
        or re.search(
            r"\b(?:together|combined|both|compare|difference|usual|reorder|history)\b",
            text,
        )
    ):
        return
    if (
        offers
        and metric(text)
        and re.search(r"\b(?:which|option|one|these|those)\b", text)
    ):
        return
    current = cart["items"]
    if current and fact == "price":
        estimate_text = estimate(text, cart, remaining)
        if estimate_text:
            return estimate_text
    group = current or offers
    if not group:
        return
    if (
        not current
        and focus is not None
        and 0 <= focus < len(offers)
        and not re.search(r"\b(?:all|options|these|those)\b", text)
    ):
        group = [offers[focus]]
    if fact == "contents":
        return "; ".join(
            f"{i['name']} ({i['veg_type']}{', Jain-friendly' if i['jain_friendly'] else ''}). "
            + catalog_details([i], text)
            for i in group
        )
    limits = money_and_time(text)
    if fact == "eta" and current:
        eta = cart["eta"]
        return f"Estimated delivery is {eta} minutes." + (
            " That exceeds your time limit." if eta > limits.get("max_eta", eta) else ""
        )
    if fact == "price" and current:
        total = cart["total"]
        answer = ""
        if "max_price" in limits:
            answer = "Yes. " if total <= limits["max_price"] else "No. "
        return answer + f"Your current total is ₹{total}."
    return "; ".join(describe(i) for i in group) + "."


def clear_request(text):
    """Destructive intent requires an explicit command and one unambiguous target."""
    if read_only(text) or re.search(
        r"\b(?:not|no|never|stop|cancel|except|keep|without)\b", text
    ):
        return False
    parts = re.split(r"[,.;!]\s*", text)
    if len(parts) > 1 and re.search(
        r"\b(?:order|buy|add|remove|clear|change|approve|confirm|swap|replace)\b",
        " ".join(parts[:-1]),
    ):
        return False
    return bool(
        re.fullmatch(
            r"(?:please )?(?:clear|empty|reset|discard|wipe)(?: out)? (?:(?:the|my|our|this|entire|whole|current) )*(?:bag|basket|cart)(?: please)?",
            parts[-1],
        )
    )
