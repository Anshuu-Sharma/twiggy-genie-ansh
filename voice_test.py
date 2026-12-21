"""Send synthetic speech through the deployed UI, review its transcript, and search."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def verify(url):
    with sync_playwright() as pw:
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        browser = pw.chromium.launch(
            headless=True, executable_path=str(chrome) if chrome.exists() else None
        )
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded")
        expect(page.locator("#address")).to_contain_text("Bengaluru", timeout=45000)
        page.locator("#account").click()
        page.get_by_role("button", name="Transcribe a voice recording").click()
        page.get_by_label("Voice recording").set_input_files(
            "tests/fixtures/food-request.wav"
        )
        with page.expect_response(
            lambda response: response.url.endswith("/api/voice/transcribe"),
            timeout=90000,
        ) as upload:
            page.get_by_role("button", name="Transcribe recording").click()
        if not upload.value.ok:
            status = page.locator("#dialogContent [role=status]")
            expect(status).not_to_be_empty(timeout=10000)
            raise AssertionError((upload.value.status, status.inner_text()))
        expect(page.locator("#modal")).not_to_be_visible(timeout=45000)
        transcript = page.locator("#message").input_value()
        assert "vegetarian" in transcript.lower() and (
            "300" in transcript or "hundred" in transcript
        ), transcript
        expect(page.locator("#bagCount")).to_have_text("0")
        page.locator("#message").press("Enter")
        expect(page.locator(".offers .card").first).to_be_visible(timeout=45000)
        print(
            "PASS synthetic WAV > live transcription > editable composer > catalog matches"
        )
        print("Transcript:", transcript)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    verify(parser.parse_args().url)
