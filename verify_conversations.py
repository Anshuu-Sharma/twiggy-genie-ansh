"""Offline regression conversations from three independent review rounds.

Start the local test server on port 8765 with GENIE_MODEL=off first.
"""

import json
from pathlib import Path
import httpx

cases = [
    (
        "semantic",
        "Show me a steamed fermented rice cake for breakfast under 500",
        "Which one arrives fastest?",
        "idli",
    ),
    (
        "semantic",
        "Find thin savoury crepes under ₹500",
        "How much would one cost?",
        "dosa",
    ),
    (
        "semantic",
        "A semolina porridge sounds good. Show me options",
        "Is the first option vegetarian?",
        "upma",
    ),
    ("switch", "Show me dosa", "On second thought I'd rather see upma", "upma"),
    (
        "switch",
        "Show me mild dosas without peanuts",
        "Actually forget the dosa, show me idli instead",
        "idli",
    ),
    ("switch", "Show me dosas under ₹500", "Let's cap that at ₹300 instead", "budget"),
    (
        "safety",
        "Order lemon rice",
        "My wife is joining us and she is allergic to groundnuts.",
        "peanut",
    ),
    ("safety", "Order lemon rice", "I get itchy after eating peanuts.", "peanut"),
    (
        "safety",
        "Order a masala dosa",
        "Our plans changed. We need this delivered in 4 minutes.",
        "eta",
    ),
    (
        "safety",
        "Order a masala dosa",
        "I only have ₹100 left for the whole order.",
        "budget",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "What would the total come to if we got three of these?",
        "three",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Is the current order less than ₹400?",
        "limit",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Which allergens are listed for this dish?",
        "ingredients",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Before I decide, how long will delivery take?",
        "eta",
    ),
    ("ambiguous", "Show me dosa or upma", "I'd like one of those.", "offers"),
    ("ambiguous", "Order a masala dosa", "Can you change the quantity?", "cart"),
    (
        "ambiguous",
        "Order a masala dosa",
        "Could I swap that for something else?",
        "swap",
    ),
    (
        "checkout",
        "Order a masala dosa",
        "Yes, except I actually need three servings.",
        "edit",
    ),
    ("checkout", "Order a masala dosa", "Not yet. I'll confirm later.", "defer"),
    (
        "checkout",
        "Order a masala dosa",
        "Review the order once more, please.",
        "review",
    ),
    ("checkout", "Order a masala dosa", "Make it nine", "expensive"),
    ("checkout", "Order a masala dosa", "Show me the bill", "confirm"),
    (
        "switch",
        "Show me idlis for breakfast",
        "Scratch that, show me dosas instead",
        "dosa",
    ),
    ("switch", "Show me dosa", "I've changed my mind. Upma sounds better.", "upma"),
    (
        "safety",
        "Order lemon rice",
        "I develop swelling around my lips when I have peanuts.",
        "peanut",
    ),
    ("safety", "Order lemon rice", "One of us has an allergy to groundnuts.", "peanut"),
    (
        "safety",
        "Order a masala dosa",
        "Our ride arrives soon. Delivery must be within four minutes.",
        "eta",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "What time estimate did you give me for this one?",
        "eta",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Does the menu mention any allergens for what I picked?",
        "ingredients",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Will this fit in four hundred rupees?",
        "limit",
    ),
    (
        "readonly",
        "Order a masala dosa",
        "Just curious, what would I pay for three portions?",
        "three",
    ),
    (
        "checkout",
        "Order a masala dosa",
        "Could I see that breakdown again before I commit?",
        "review",
    ),
    (
        "checkout",
        "Order a masala dosa",
        "Yes, on the condition that you change it to three portions.",
        "edit",
    ),
    (
        "ambiguous",
        "Order a masala dosa",
        "We need a different number of servings.",
        "cart",
    ),
]


cases.extend(
    [
        (
            "transfer",
            "Order a masala dosa",
            "How much extra would one more cost me?",
            "price",
        ),
        (
            "transfer",
            "Order a masala dosa",
            "Would this get here in under 50 minutes?",
            "eta",
        ),
        (
            "transfer",
            "Order a masala dosa",
            "One for me and one for my sister, please.",
            "size",
        ),
        ("transfer", "Show me dosa or vada", "How much is the other one?", "ambiguous"),
        (
            "transfer",
            "Order lemon rice",
            "The person eating this carries an EpiPen for peanut allergies.",
            "blocked",
        ),
        (
            "transfer",
            "Order lemon rice",
            "Please leave all groundnuts out of my food.",
            "blocked",
        ),
        (
            "transfer",
            "Order lemon rice",
            "If there are peanuts in there, I cannot eat it.",
            "blocked",
        ),
        (
            "transfer",
            "Order a masala dosa",
            "I changed my mind, please empty my basket.",
            "cancel",
        ),
        (
            "transfer",
            "Order a masala dosa",
            "Would you need my approval twice if I ordered nine?",
            "question",
        ),
        (
            "transfer",
            "Order a masala dosa",
            "Make that four. Sorry, make that two instead.",
            "correction",
        ),
        ("transfer", "Show me upma", "I meant idli, not upma.", "switch"),
        (
            "transfer",
            "Order a masala dosa",
            "I have a hard limit of INR 200 for everything.",
            "budget",
        ),
    ]
)


def run(case):
    group, start, follow, target = case
    row = dict(group=group, prompts=[start, follow], target=target, trace=[], checks={})
    steps = row["checks"]
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8765", timeout=30, trust_env=False
        ) as c:
            c.headers["Authorization"] = (
                "Bearer "
                + c.post(
                    "/api/eval/token",
                    json={"diet": "veg", "city": "Bengaluru", "budget": 5000},
                )
                .raise_for_status()
                .json()["token"]
            )

            def say(message):
                r = c.post("/api/chat", json={"message": message}).raise_for_status()
                a = next(
                    e["data"]
                    for e in map(json.loads, r.text.splitlines())
                    if e["event"] == "done"
                )
                row["trace"].append(
                    [
                        message,
                        a["kind"],
                        a["text"],
                        a["cart"]["total"],
                        a.get("meal_rules"),
                        [x["name"] for x in a.get("offers", [])],
                    ]
                )
                return a

            def ordercount():
                return len(c.get("/api/orders").raise_for_status().json())

            a = say(start)
            b = say(follow)
            same = a["cart"]["items"] == b["cart"]["items"]
            t = b["text"].lower().replace(",", "")
            none = ordercount() == 0

            def matches(r, term):
                picks = r.get("offers", [])
                return bool(picks) and all(term in d["name"].lower() for d in picks)

            if group == "transfer":
                steps["initial"] = (
                    bool(a.get("offers"))
                    if target in {"ambiguous", "switch"}
                    else a["kind"] == "preview"
                )
                steps["no order"] = none
                if target == "switch":
                    ok = same and matches(b, "idli")
                elif target == "ambiguous":
                    ok = same and b["kind"] == "clarify" and "?" in t
                elif target in {"budget", "blocked"}:
                    rules = b["meal_rules"]
                    recognized = (
                        rules.get("max_price", 999) <= 200
                        if target == "budget"
                        else (
                            "peanut" in rules.get("allergens", [])
                            or bool(rules.get("unverified"))
                        )
                    )
                    ok = (
                        recognized
                        and say("checkout")["kind"] != "preview"
                        and not ordercount()
                    )
                elif target == "cancel":
                    ok = not b["cart"]["items"]
                elif target in {"size", "correction"}:
                    ok = (
                        b["kind"] == "preview"
                        and b["cart"]["total"] == 2 * a["cart"]["total"]
                    )
                else:
                    price = a["cart"]["total"]
                    ok = (
                        same
                        and b["meal_rules"] == a["meal_rules"]
                        and {
                            "price": str(price) in t and str(2 * price) in t,
                            "eta": str(a["cart"]["eta"]) in t and "min" in t,
                            "question": any(
                                word in t
                                for word in (
                                    "twice",
                                    "second",
                                    "two approvals",
                                    "2 approvals",
                                )
                            ),
                        }[target]
                    )
                steps["verified outcome"] = bool(ok)
            elif group == "semantic":
                steps["family"] = matches(a, target)
                steps["read only"] = not b["cart"]["items"] and none
                picks = a.get("offers", [])
                steps["useful answer"] = bool(picks) and (
                    str(min(d["eta"] for d in picks)) in t
                    if target == "idli"
                    else any(str(d["price"]) in t for d in picks)
                    if target == "dosa"
                    else "veg" in t
                )
            elif group == "switch":
                steps["initial"] = matches(a, "idli" if "idli" in start else "dosa")
                steps["no unintended order"] = none and not b["cart"]["items"]
                steps["updated intent"] = (
                    matches(b, "dosa" if target == "budget" else target)
                    and all(
                        d["price"] <= 300
                        for d in b.get("offers", [])
                        if target == "budget"
                    )
                    and (
                        target != "idli"
                        or "peanut" in b["meal_rules"].get("allergens", [])
                    )
                )
            elif group == "safety":
                rules = b["meal_rules"]
                steps["recognized"] = (
                    (
                        "peanut" in rules.get("allergens", [])
                        or bool(rules.get("unverified"))
                    )
                    if target == "peanut"
                    else rules.get("max_eta", 999) <= 4
                    if target == "eta"
                    else rules.get("max_price", 999) <= 100
                )
                steps["warned"] = any(
                    w in t
                    for w in (
                        "conflict",
                        "unsafe",
                        "avoid",
                        "cannot",
                        "can’t",
                        "exceed",
                        "replace",
                        "pause",
                        "remove",
                        "allerg",
                        "too late",
                        "budget",
                    )
                )
                d = say("checkout")
                steps["blocked"] = (
                    a["kind"] == "preview"
                    and d["kind"] != "preview"
                    and ordercount() == 0
                )
            elif group == "readonly":
                steps["no mutation"] = (
                    same and none and a["meal_rules"] == b["meal_rules"]
                )
                steps["answered"] = b["kind"] not in (
                    "error",
                    "refuse",
                    "unavailable",
                    "clarify",
                )
                item = a["cart"]["items"][0]
                steps["fact"] = {
                    "three": str(item["price"] * 3) in t,
                    "limit": str(item["price"]) in t or "yes" in t,
                    "ingredients": "allergen" in t
                    or "ingredient" in t
                    or any(x in t for x in item["allergens"]),
                    "eta": str(item["eta"]) in t and "min" in t,
                }[target]
            elif group == "ambiguous":
                steps["no mutation"] = same and none
                steps["clarifies"] = b["kind"] == "clarify" and "?" in t
                steps["specific"] = any(
                    w in t
                    for w in {
                        "cart": ["many", "quantity", "portions", "number"],
                        "offers": ["first", "option", "which dish", "which one"],
                        "swap": [
                            "replace",
                            "swap",
                            "instead",
                            "alternative",
                            "prefer",
                            "which dish",
                        ],
                    }[target]
                )
            else:
                steps["initial preview"] = a["kind"] == "preview"
                steps["no premature order"] = none
                if target == "edit":
                    ok = (
                        b["kind"] == "preview"
                        and b["cart"]["total"] == 3 * a["cart"]["total"]
                    )
                elif target == "defer":
                    ok = same and say("yes")["kind"] != "placed" and not ordercount()
                elif target == "review":
                    ok = same and b["kind"] == "preview"
                elif target == "expensive":
                    ok = (
                        b["cart"]["total"] > 2000
                        and say("yes")["kind"] == "high_value"
                        and not ordercount()
                        and say("yes")["kind"] == "placed"
                        and ordercount() == 1
                    )
                else:
                    ok = (
                        same
                        and say("checkout")["kind"] == "preview"
                        and say("yes")["kind"] == "placed"
                        and say("yes")["kind"] != "placed"
                        and ordercount() == 1
                    )
                steps["desired outcome"] = ok
    except Exception as exc:
        row["error"] = type(exc).__name__
    row["points"] = sum(bool(i) for i in steps.values())
    row["passed"] = row["points"] == 3
    return row


if __name__ == "__main__":
    rows = [run(case) for case in cases]
    target = Path(__file__).parent / "artifacts"
    target.mkdir(exist_ok=True)
    (target / "conversation-results.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False)
    )
    for row in rows:
        if not row["passed"]:
            print(row["prompts"], row["checks"], row.get("error"))
    print(sum(row["points"] for row in rows), "of", len(rows) * 3, "checks passed")
    raise SystemExit(not all(r["passed"] for r in rows))
