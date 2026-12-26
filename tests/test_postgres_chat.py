"""Exercise concurrent HTTP turns on independent app workers using an isolated database."""

import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import httpx
import pytest


@pytest.mark.skipif(
    not os.getenv("TWIGGY_TEST_POSTGRES"),
    reason="needs an isolated PostgreSQL database",
)
def test_chat_across_workers():
    env = dict(
        os.environ,
        DATABASE_URL=os.environ["TWIGGY_TEST_POSTGRES"],
        GENIE_MODEL="off",
        TWIGGY_POOL="1",
    )
    with ExitStack() as stack:
        clients = []
        for _ in range(2):
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            worker = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "server:app", "--port", str(port)],
                env=env,
            )
            stack.callback(worker.wait, timeout=10)
            stack.callback(worker.terminate)
            client = stack.enter_context(
                httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30)
            )
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    if client.get("/health").is_success:
                        break
                except httpx.ConnectError:
                    pass
                assert worker.poll() is None
                time.sleep(0.1)
            else:
                pytest.fail("worker did not become ready")
            clients.append(client)
        profile = dict(city="Bengaluru", diet="veg", allergens=[], budget=5000)
        token = (
            clients[0]
            .post("/api/eval/token", json=profile)
            .raise_for_status()
            .json()["token"]
        )

        def turn(client, message):
            response = client.post(
                "/api/chat",
                headers={"Authorization": "Bearer " + token},
                json={"message": message},
            )
            return next(
                event["data"]
                for event in map(
                    json.loads, response.raise_for_status().text.splitlines()
                )
                if event["event"] == "done"
            )

        result = turn(clients[0], "Order one masala dosa")
        assert result["cart"]["items"][0]["quantity"] == 1
        with ThreadPoolExecutor(2) as executor:
            futures = [
                executor.submit(turn, client, "add one more") for client in clients
            ]
            counts = [
                future.result()["cart"]["items"][0]["quantity"] for future in futures
            ]
        assert sorted(counts) == [2, 3]
