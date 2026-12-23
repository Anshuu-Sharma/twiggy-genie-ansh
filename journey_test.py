"""Multi-turn and bonus journeys against the actual HTTP service. Every run gets isolated users."""

import argparse
import json

import httpx


def verify(url, require_model):
    with httpx.Client(base_url=url, timeout=75) as client:

        def guest(profile):
            r = client.post("/api/eval/token", json=profile)
            r.raise_for_status()
            client.headers["Authorization"] = "Bearer " + r.json()["token"]

        def ask(message="", **action):
            response = client.post("/api/chat", json={"message": message, **action})
            response.raise_for_status()
            events = [json.loads(line) for line in response.text.splitlines()]
            return next(event["data"] for event in events if event["event"] == "done")

        guest({"city": "Bengaluru", "diet": "veg", "budget": 500})
        seeded = client.post("/api/cart/items", json={"dish_id": "D0001"}).json()
        assert seeded["total"] == 343
        lunch = ask("suggest lunch")
        assert lunch["kind"] == "unavailable"
        for prompt in (
            "remove the paneer",
            "swap the paneer for rice",
            "remove the pizza",
        ):
            result = ask(prompt)
            assert result["kind"] == "clarify" and result["cart"] == seeded, (
                prompt,
                result,
            )
        cheaper = ask("make it cheaper")
        assert cheaper["kind"] == "offers" and cheaper["cart"] == seeded
        assert all(i["price"] < 343 for i in cheaper["offers"])
        assert ask("how much is the first one")["cart"] == seeded
        chosen = ask("add the first one")
        assert chosen["kind"] == "preview" and len(chosen["cart"]["items"]) == 1
        assert (
            chosen["cart"]["items"][0]["id"] == cheaper["offers"][0]["id"]
            and chosen["cart"]["total"] < 343
        )
        guest({"city": "Bengaluru", "diet": "veg", "budget": 1000})
        seeded = client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": 2}
        ).json()
        offers = ask("suggest lunch under 980")
        assert offers["kind"] == "offers"
        assert all(
            seeded["total"] + i["price"] * i["quantity"] < 980 for i in offers["offers"]
        )
        guest({"city": "Bengaluru", "diet": "veg"})
        seeded = client.post("/api/cart/items", json={"dish_id": "D0003"}).json()
        restricted = ask("suggest lunch without gluten")
        assert restricted["kind"] == "clarify" and restricted["cart"] == seeded
        assert "Rava Upma" in restricted["text"]
        print(
            "PASS remaining cart budget, read-only questions, unknown item clarification and cheaper replacement"
        )
        guest({"city": "Bengaluru", "diet": "veg"})
        reply = ask("kuch teekha khana under 500, bina moongfali")
        assert reply["kind"] == "offers" and all(
            i["spice_level"] >= 4 and "peanut" not in i["allergens"]
            for i in reply["offers"]
        )
        reply = ask("add the first one")
        assert reply["kind"] == "preview"
        original = reply["cart"]["items"][0]
        reply = ask("swap it for something less spicy")
        assert (
            reply["kind"] == "preview"
            and reply["cart"]["items"][0]["spice_level"] < original["spice_level"]
        )
        assert ask("yes")["kind"] == "placed"
        reply = ask("my usual")
        assert reply["kind"] == "preview"
        assert ask("no")["kind"] == "declined"
        print(
            "PASS Hinglish, ingredient exclusions, atomic swap, consent and previous-order preference"
        )
        guest({"city": "Bengaluru"})
        code = client.post("/api/group").json()["path"].split("=")[1]
        public = httpx.get(url + "/api/group/" + code).json()
        item = public["options"][0]
        response = httpx.post(
            url + "/api/group/" + code,
            json={"dish_id": item["id"], "quantity": 1, "expected_version": 0},
        )
        assert response.status_code == 200, response.text
        assert ask("make it two")["cart"]["items"][0]["quantity"] == 2
        assert ask("clear cart")["cart"]["total"] == 0
        response = client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": 8}
        )
        assert response.status_code == 200
        assert ask("checkout")["kind"] == "preview"
        assert ask("yes")["kind"] == "high_value"
        assert not client.get("/api/orders").json()
        assert ask("yes")["kind"] == "placed"
        assert httpx.get(url + "/api/group/" + code).status_code == 404
        with client.stream("GET", "/api/events/orders") as stream:
            line = next(
                line for line in stream.iter_lines() if line.startswith("data:")
            )
            assert json.loads(line[5:])[0]["status"] in ("PLACED", "ACCEPTED")
        print(
            "PASS anonymous group contribution, quantity edit, second high-value approval, group expiry and order-status stream"
        )
        guest({"city": "Bengaluru"})
        moment = client.get("/api/config").json()["moment"]
        assert ask("Suggest " + moment)["kind"] == "offers"
        if require_model:
            reply = ask("Could you find me savory Indian crepes, please")
            assert reply["model"] and reply["kind"] == "offers", (
                reply["kind"],
                reply["text"],
            )
            assert reply["offers"] and all(
                "dosa" in i["name"].lower() for i in reply["offers"]
            )
            print(
                "PASS live Gemini function call, catalog-grounded result and time-of-day suggestions"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--require-model", action="store_true")
    args = parser.parse_args()
    verify(args.url, args.require_model)
