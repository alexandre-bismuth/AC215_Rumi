"""System tests: the app started by `make app`, called from outside over HTTP, as a browser would.

Run: `make app`, then in a second terminal `make test-system`.
They save a profile for the development user, replacing the one typed in the app.
"""

import os
import re

import httpx
import pytest

# make app's addresses; the same variables as the browser tests, for a stack on other ports.
API = os.environ.get("E2E_API_URL", "http://localhost:9000")
FRONTEND = os.environ.get("E2E_BASE_URL", "http://localhost:3000")
TIMEOUT = 120  # s: in live mode, the first digest waits ~45 s for the embed service to wake up
PROFILE = {"interests": "I study retrieval-augmented generation over long documents."}


@pytest.fixture(scope="session", autouse=True)
def app_is_running():
    """Stop with one clear message, rather than a failure per test, when the app isn't running."""
    for url in (API, FRONTEND):
        try:
            httpx.get(url, timeout=5)
        except httpx.TransportError:
            pytest.exit(f"Nothing answers at {url}: start the app with `make app` first.", 1)


def test_api_is_healthy():
    response = httpx.get(f"{API}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "sign_in": "optional"}  # make app needs no sign-in


def test_home_page_answers_and_reaches_the_api():
    # Onboarding for a new user, else their front page: / redirects (src/frontend/app/page.js).
    response = httpx.get(FRONTEND, timeout=TIMEOUT, follow_redirects=True)
    assert response.status_code == 200
    assert "status-down" not in response.text  # the footer's "Rumi's server isn't answering"


def test_onboarding_page_asks_what_the_user_works_on():
    response = httpx.get(f"{FRONTEND}/welcome", timeout=TIMEOUT)
    assert response.status_code == 200
    assert "Show Rumi what you work on" in response.text


def test_front_page_shows_the_papers_of_a_saved_profile():
    assert httpx.post(f"{API}/profile", json=PROFILE).status_code == 200
    response = httpx.get(f"{API}/digest", timeout=TIMEOUT)
    assert response.status_code == 200, response.text
    picks = response.json()["relevant"]

    page = httpx.get(FRONTEND, timeout=TIMEOUT)  # signed in with a profile: the front page
    assert page.status_code == 200
    assert "For you" in page.text
    # The page shows the API's picks, whichever papers it has today, each linking to its page.
    for item in picks:
        assert f"/items/{item['id']}" in page.text


def test_old_digest_address_opens_the_front_page():
    response = httpx.get(f"{FRONTEND}/digest", timeout=TIMEOUT)
    assert response.status_code == 307 and response.headers["location"] == "/"


def test_paper_page_shows_the_paper_picked_for_the_profile():
    httpx.post(f"{API}/profile", json=PROFILE)
    item = httpx.get(f"{API}/digest", timeout=TIMEOUT).json()["relevant"][0]
    page = httpx.get(f"{FRONTEND}/items/{item['id']}", timeout=TIMEOUT)
    assert page.status_code == 200
    # Its arXiv link rather than its title, which the page may render as math (KaTeX).
    assert f"https://arxiv.org/abs/{item['id'].removeprefix('arxiv:')}" in page.text


def test_unknown_paper_shows_the_not_found_page():
    page = httpx.get(f"{FRONTEND}/items/arxiv:0000.00000", timeout=TIMEOUT)
    assert page.status_code == 404
    assert "Page not found" in page.text


def test_email_preview_page_shows_both_sections():
    httpx.post(f"{API}/profile", json=PROFILE)
    page = httpx.get(f"{FRONTEND}/email", timeout=TIMEOUT)
    assert page.status_code == 200
    # The email's headings, which the digest page doesn't have ("Must see" there).
    assert "Must see this week" in page.text and "Relevant to you" in page.text


def test_feedback_is_saved_and_shown_again_on_the_paper_page():
    vote = {"item_id": "arxiv:2501.12948", "vote": "up"}  # a "Must see" paper, in both modes
    response = httpx.post(f"{API}/feedback", json=vote)
    assert response.status_code == 200
    assert response.json() == {"saved": True}
    page = httpx.get(f"{FRONTEND}/items/arxiv:2501.12948", timeout=TIMEOUT)
    # "More like this" comes pressed, as after a reload.
    assert re.search(r'<button[^>]*aria-pressed="true"[^>]*>More like this</button>', page.text)


def test_blank_profile_is_refused():
    assert httpx.post(f"{API}/profile", json={"interests": "   "}).status_code == 422


def test_the_local_user_has_gemini_and_is_an_admin():
    # Invite-only on Cloud Run; make app counts its user as approved, and makes them the admin.
    access = httpx.get(f"{API}/gemini").json()
    assert access["state"] in ("on", "used_up") and access["credit"] > 0
    assert access["admin"] is True
    assert httpx.get(f"{API}/admin/gemini").status_code == 200
    page = httpx.get(f"{FRONTEND}/admin", timeout=TIMEOUT)
    assert page.status_code == 200 and "Gemini requests" in page.text
