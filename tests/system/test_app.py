"""System tests: the app started by `make app`, called from outside over HTTP, as a browser would.

Run: `make app`, then in a second terminal `make test-system`.
They save a profile for the development user, replacing the one typed in the app.
"""

import httpx
import pytest

API = "http://localhost:9000"
FRONTEND = "http://localhost:3000"
TIMEOUT = 120  # s: in live mode, the first digest waits ~45 s for the embed service to wake up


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
    assert response.json() == {"status": "ok"}


def test_home_page_answers_and_reaches_the_api():
    response = httpx.get(FRONTEND, timeout=TIMEOUT)
    assert response.status_code == 200
    assert "What are you working on?" in response.text
    assert "status-ok" in response.text  # the footer's "API connected"


def test_digest_page_shows_the_papers_of_a_saved_profile():
    profile = {"interests": "I study retrieval-augmented generation over long documents."}
    assert httpx.post(f"{API}/profile", json=profile).status_code == 200
    response = httpx.get(f"{API}/digest", timeout=TIMEOUT)
    assert response.status_code == 200, response.text
    digest = response.json()

    page = httpx.get(f"{FRONTEND}/digest", timeout=TIMEOUT)
    assert page.status_code == 200
    # Both headings are shown only when the page got the digest from the API.
    assert "Must see" in page.text and "Relevant to you" in page.text
    # The page shows the API's digest, whichever papers it has today.
    assert digest["date"] in page.text
    for item in digest["must_see"] + digest["relevant"]:
        assert item["id"] in page.text
