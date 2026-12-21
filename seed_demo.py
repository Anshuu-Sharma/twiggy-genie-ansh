"""Provision the two documented shared demo accounts through the public signup endpoint."""

import argparse

import httpx


def seed(url):
    with httpx.Client(base_url=url, timeout=45) as client:
        for name, city, diet in [
            ("Mira", "Bengaluru", "veg"),
            ("Kabir", "Mumbai", "eggetarian"),
        ]:
            credentials = {
                "email": name.lower() + "@twiggy.example",
                "password": "TwiggyDemo26!",
                "profile": {"name": name, "city": city, "diet": diet},
            }
            response = client.post("/api/auth/signup", json=credentials)
            if response.status_code == 409:
                response = client.post("/api/auth/login", json=credentials)
            response.raise_for_status()
            try:
                assert (
                    client.get(
                        "/api/me",
                        headers={"Authorization": "Bearer " + response.json()["token"]},
                    ).json()["profile"]["name"]
                    == name
                )
            finally:
                client.post(
                    "/api/auth/logout",
                    headers={"Authorization": "Bearer " + response.json()["token"]},
                )
            print("Verified demo login", credentials["email"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    seed(parser.parse_args().url)
