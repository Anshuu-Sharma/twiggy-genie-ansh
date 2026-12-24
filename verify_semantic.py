"""Optional provider benchmark. Uses fresh test users, never confirms an order."""

import argparse
import json
import time
from pathlib import Path

import httpx

from evaluate import DISHES, PLACES

# Choose a city with a matching open restaurant. No answer is sent to the agent.
CASES = [
    ("Could you find me savory Indian crepes, please", "dosa"),
    ("Fermented lentil crêpes please", "dosa"),
    ("I fancy thin crisp pancakes made with fermented batter", "dosa"),
    ("Steamed fermented lentil cakes please", "idli"),
    ("Where can I get steamed savoury cakes from the south?", "idli"),
    ("I'd like fluffy steamed fermented batter cakes", "idli"),
    ("Find me a savoury semolina porridge", "upma"),
    ("Anything made with roasted semolina and vegetables?", "upma"),
    ("Can you suggest savoury semolina cooked with mustard seeds?", "upma"),
    ("Lentil doughnuts please", "vada"),
    ("Can I get crunchy savoury lentil rings?", "vada"),
    ("I'd like crisp doughnuts made of black gram", "vada"),
    ("Can you suggest an aromatic layered basmati preparation?", "biryani"),
    ("Find me the classic layered basmati preparation with saffron", "biryani"),
    ("A fragrant basmati feast cooked in a sealed pot please", "biryani"),
]


PROVIDER_ONLY = [
    ("I'd like a potato stuffed Punjabi griddle bread please", "paratha"),
    ("Find me milk solids soaked in rose sugar syrup", "gulab jamun"),
    ("Can I have spiced chickpeas with puffed bread", "chole bhature"),
    ("I want mashed spiced vegetables with toasted buns", "pav bhaji"),
    ("Find me a tangy mix of puffed grains and chutneys", "bhel puri"),
]


def run(base, prompt, term, offline=False):
    city = next(
        PLACES[d["restaurant_id"]]["city"]
        for d in DISHES.values()
        if term in d["name"].lower() and PLACES[d["restaurant_id"]]["is_open"]
    )
    start = time.perf_counter()
    with httpx.Client(base_url=base, timeout=60) as client:
        token = (
            client.post("/api/eval/token", json={"city": city})
            .raise_for_status()
            .json()["token"]
        )
        client.headers["Authorization"] = "Bearer " + token
        stream = client.post("/api/chat", json={"message": prompt}).raise_for_status()
        r = next(
            e["data"]
            for e in map(json.loads, stream.text.splitlines())
            if e["event"] == "done"
        )
        picks = r.get("offers", [])
        matched = bool(picks) and all(
            term in DISHES[i["id"]]["name"].lower() for i in picks
        )
        return dict(
            prompt=prompt,
            target=term,
            city=city,
            seconds=round(time.perf_counter() - start, 3),
            usage=r["usage"],
            interpreted=r["model"],
            outcome=r["kind"],
            passed=bool(
                (r["model"] if not offline else not r["usage"]["attempts"])
                and r["kind"] == "offers"
                and not r["cart"]["items"]
                and (offline or r["usage"]["attempts"] > 0)
                and matched
                and not client.get("/api/orders").raise_for_status().json()
            ),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", default="semantic-results.json")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Require deterministic fallback with no provider calls",
    )
    parser.add_argument(
        "--extra",
        action="store_true",
        help="Include five additional provider-only descriptions",
    )
    args = parser.parse_args()
    if args.extra and args.offline:
        parser.error("--extra needs a live provider")
    cases = CASES + PROVIDER_ONLY if args.extra else CASES
    rows = []
    for prompt, term in cases:
        rows.append(run(args.url, prompt, term, args.offline))
        if (
            not args.offline
            and not rows[-1]["usage"]["attempts"]
            and rows[-1]["outcome"] == "clarify"
        ):
            print("Provider unavailable or quota exhausted. Stopping early.")
            break
    stats = dict(
        mode="offline" if args.offline else "provider",
        tested=len(rows),
        passed=sum(r["passed"] for r in rows),
        attempts=sum(r["usage"]["attempts"] for r in rows),
        reported_tokens=sum(r["usage"]["tokens"] for r in rows),
        cost_usd=None,
    )
    print(stats)
    Path(args.output).write_text(
        json.dumps(dict(summary=stats, results=rows), indent=2)
    )
    raise SystemExit(stats["passed"] != len(cases))
