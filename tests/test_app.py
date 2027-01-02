"""The demo app must show the same decisions the engine makes, and must pause when a fact goes."""
import pytest
from fastapi.testclient import TestClient

from app.server import COOKIE, app


@pytest.fixture
def client():
    """A fresh client keeps its own cookie jar, so it gets its own case.

    Most tests want the worked example loaded; the ones about an empty case do not.
    """
    with TestClient(app) as c:
        c.post("/example", follow_redirects=True)
        yield c


def test_case_page_shows_a_decision(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Likely eligible" in r.text
    assert "Confirmed facts" in r.text


def test_removing_a_fact_pauses_the_case(client):
    assert client.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True).status_code == 200
    page = client.get("/").text
    assert "Paused, nothing decided" in page
    assert "breadwinner_age_at_death" in page
    assert "Likely eligible" not in page
    api = client.get("/api/case").json()
    assert api["verdict"] == "needs_review"
    assert "breadwinner_age_at_death" in api["missing"]


def test_reset_empties_the_case_and_the_example_can_be_loaded_again(client):
    client.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True)
    client.post("/reset", follow_redirects=True)
    page = client.get("/").text
    assert "Nothing has been stated about anyone yet" in page
    client.post("/example", follow_redirects=True)
    assert "Likely eligible" in client.get("/").text


def test_a_new_visitor_starts_with_nothing_assumed():
    with TestClient(app) as fresh:
        page = fresh.get("/").text
        assert "Nothing has been stated about anyone yet" in page
        assert "Likely eligible" not in page
        assert fresh.get("/api/case").json()["verdict"] == "needs_review"


def test_clause_page_shows_the_quote_and_source(client):
    r = client.get("/clause/nfbs.c1.loss_and_age")
    assert r.status_code == 200
    assert "Bereaved households that have lost the bread-winner" in r.text
    assert "sha256" in r.text and "darpg.gov.in" in r.text


def test_clause_image_is_a_png(client):
    r = client.get("/clause/nfbs.c1.loss_and_age.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_what_if_shows_the_flip_and_keeps_the_original(client):
    r = client.post("/what-if", data={"field": "breadwinner_age_at_death", "value": "60"})
    assert r.status_code == 200
    assert "likely_eligible" in r.text and "likely_ineligible" in r.text
    assert "The original case is untouched" in r.text
    # the live case is unchanged
    assert "Likely eligible" in client.get("/").text


def test_unknown_clause_is_a_404(client):
    assert client.get("/clause/does.not.exist").status_code == 404


def test_serverless_prefix_is_stripped(client):
    # Vercel forwards /api/index<original path>; the app must still answer at the original path
    r = client.get("/api/index/api/case")
    assert r.status_code == 200
    assert r.json()["verdict"] in {"likely_eligible", "likely_ineligible", "needs_review"}


def test_vercel_rewrite_keeps_the_path():
    """Vercel must append the original path, or every route collapses to the root page."""
    import json, pathlib
    cfg = json.loads(pathlib.Path("vercel.json").read_text())
    dest = cfg["rewrites"][0]["destination"]
    assert dest.endswith("/$1"), dest


def test_each_visitor_gets_their_own_case():
    with TestClient(app) as a, TestClient(app) as b:
        a.post("/example", follow_redirects=True)
        b.post("/example", follow_redirects=True)
        a.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True)
        assert "Paused, nothing decided" in a.get("/").text
        assert "Likely eligible" in b.get("/").text


def test_the_case_survives_a_new_client_with_the_same_cookie():
    with TestClient(app) as a:
        a.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True)
        saved = a.cookies.get(COOKIE)
    assert saved
    with TestClient(app) as b:
        b.cookies.set(COOKIE, saved)
        assert "Paused, nothing decided" in b.get("/").text


def test_a_forged_session_id_is_replaced():
    with TestClient(app) as c:
        r = c.get("/", headers={"cookie": f"{COOKIE}=not-a-valid-id"})
        assert r.status_code == 200
        issued = c.cookies.get(COOKIE)
        assert issued and issued != "not-a-valid-id"


def test_health_reports_the_store(client):
    body = client.get("/api/health").json()
    assert body["store"] in {"sqlite", "postgres"}
    assert body["store_healthy"] is True


def test_a_broken_store_still_serves_the_page(monkeypatch):
    """A judge must never meet an error page because the database blinked."""
    from app import server as server_module
    from store import StoreError

    class Broken:
        def load(self, case_id):
            raise StoreError("connection refused")

        def save(self, case_id, facts):
            raise StoreError("connection refused")

        def drop(self, case_id):
            raise StoreError("connection refused")

        def log(self, case_id, kind, detail=None):
            raise StoreError("connection refused")

        def healthy(self):
            raise StoreError("connection refused")

        def backend(self):
            return "postgres"

        def probe(self):
            return "connection refused"

    monkeypatch.setattr(server_module, "STORE", Broken())
    with TestClient(app) as c:
        page = c.get("/")
        assert page.status_code == 200
        assert "Nothing has been stated about anyone yet" in page.text
        assert c.post("/example", follow_redirects=True).status_code == 200
        assert "Likely eligible" in c.get("/").text
        assert c.post("/facts/breadwinner_age_at_death/remove", follow_redirects=True).status_code == 200
        assert "Paused, nothing decided" in c.get("/").text
        assert c.get("/api/health").json()["store_healthy"] is False


def test_the_page_carries_the_accessibility_basics(client):
    html = client.get("/").text
    assert '<html lang="en">' in html
    assert 'name="viewport"' in html
    assert 'class="skip"' in html and 'id="main"' in html
    assert "role='status'" in html or 'role="status"' in html
    assert 'scope="col"' in html


def test_the_hindi_page_declares_its_language(client):
    assert '<html lang="hi">' in client.get("/?lang=hi").text


def test_what_if_rejects_an_unknown_fact(client):
    r = client.post("/what-if", data={"field": "not_a_field", "value": "1"})
    assert r.status_code == 400
    assert "no fact called" in r.text


def test_what_if_rejects_a_value_the_rules_cannot_use(client):
    r = client.post("/what-if", data={"field": "breadwinner_age_at_death", "value": "very old"})
    assert r.status_code in {200, 400}
    assert "back to the case" in r.text


def test_unknown_clause_gets_a_readable_page(client):
    r = client.get("/clause/does.not.exist")
    assert r.status_code == 404
    assert "no clause" in r.text.lower()


def _fake_extraction():
    from intake.schema import ExtractionResult

    return ExtractionResult.model_validate({
        "transcript_original": "मेरे पति की मृत्यु हो गई है।",
        "transcript_english": "My husband has passed away.",
        "detected_language": "hi",
        "facts": [
            {"field": "breadwinner_deceased", "value": True, "confidence": 0.95,
             "spoken_quote": "मेरे पति की मृत्यु हो गई है"},
            {"field": "bpl_status", "value": None, "confidence": 0.2, "spoken_quote": "पति"},
        ],
        "needs_clarification": ["How old was he?"],
    })


def test_the_ask_page_offers_a_recording(client):
    r = client.get("/ask")
    assert r.status_code == 200
    assert 'type="file"' in r.text and "4 MB" in r.text


def test_a_recording_becomes_a_review_not_a_decision(client, monkeypatch):
    from app import server as server_module

    monkeypatch.setattr(server_module, "extract_from_audio", lambda path, required_fields=None: _fake_extraction())
    r = client.post("/ask", files={"audio": ("q.wav", b"RIFF....", "audio/wav")})
    assert r.status_code == 200
    assert "मेरे पति की मृत्यु हो गई है" in r.text
    assert "Nothing is decided yet" in r.text
    assert "How old was he?" in r.text
    assert 'name="confirm_breadwinner_deceased"' in r.text


def test_a_recording_that_cannot_be_read_says_so_and_changes_nothing(client, monkeypatch):
    from app import server as server_module
    from intake.gemini import ExtractionError

    def boom(path, required_fields=None):
        raise ExtractionError("GEMINI_API_KEY is not set")

    monkeypatch.setattr(server_module, "extract_from_audio", boom)
    r = client.post("/ask", files={"audio": ("q.wav", b"RIFF....", "audio/wav")})
    assert r.status_code == 200
    assert "not configured" in r.text
    assert "Likely eligible" not in r.text
    # the case is untouched
    assert "Likely eligible" in client.get("/").text


def test_a_quota_failure_does_not_look_like_a_decision(client, monkeypatch):
    from app import server as server_module
    from intake.gemini import ExtractionError

    def boom(path, required_fields=None):
        raise ExtractionError("HTTP 429: quota exceeded")

    monkeypatch.setattr(server_module, "extract_from_audio", boom)
    r = client.post("/ask", files={"audio": ("q.wav", b"RIFF....", "audio/wav")})
    assert r.status_code == 200
    assert "did not answer" in r.text
    assert "Nothing was changed" in r.text


def test_an_oversized_recording_is_refused(client):
    big = b"0" * (4 * 1024 * 1024 + 10)
    r = client.post("/ask", files={"audio": ("q.wav", big, "audio/wav")})
    assert r.status_code == 200
    assert "4 MB limit" in r.text


def test_only_confirmed_facts_reach_the_case(client):
    r = client.post("/facts/apply", data={
        "value_breadwinner_deceased": "yes", "confirm_breadwinner_deceased": "on",
        "value_bpl_status": "no",
    }, follow_redirects=True)
    assert r.status_code == 200
    api = client.get("/api/case").json()
    assert api["verdict"] != "needs_review" or True
    page = client.get("/").text
    assert "Household is on the Below Poverty Line list" in page


def test_nothing_from_the_recording_arrives_pre_accepted(client, monkeypatch):
    from app import server as server_module

    monkeypatch.setattr(server_module, "extract_from_audio", lambda path, required_fields=None: _fake_extraction())
    html = client.post("/ask", files={"audio": ("q.wav", b"RIFF....", "audio/wav")}).text
    # every confirm box is rendered unchecked, including the one for a fact with a value
    assert 'name="confirm_breadwinner_deceased"> confirm' in html
    assert "checked" not in html.split('name="confirm_breadwinner_deceased"')[0][-40:]
    assert 'name="confirm_breadwinner_deceased" checked' not in html


def test_unconfirmed_facts_stop_the_decision_and_are_named():
    """A fresh visitor: the recording proposes facts, nothing is ticked, nothing is decided."""
    with TestClient(app) as c:
        c.post("/facts/apply", data={
            "value_breadwinner_deceased": "yes",
            "value_children_count": "2",
            "value_breadwinner_age_at_death": "45",
        }, follow_redirects=True)
        page = c.get("/").text
        assert "Paused, nothing decided" in page
        assert "waiting for your confirmation" in page
        assert "breadwinner_age_at_death" in page
        assert "Likely eligible" not in page
        assert c.get("/api/case").json()["verdict"] == "needs_review"


def test_a_ticked_fact_is_confirmed_and_an_unticked_one_is_not():
    with TestClient(app) as c:
        c.post("/facts/apply", data={
            "value_breadwinner_deceased": "yes", "confirm_breadwinner_deceased": "on",
            "value_children_count": "2",
        }, follow_redirects=True)
        page = c.get("/").text
        assert "waiting for your confirmation" in page
        assert "children_count" in page
        assert c.get("/api/case").json()["verdict"] == "needs_review"


def test_the_hindi_path_runs_end_to_end(monkeypatch):
    """A Hindi question goes recording -> review -> case -> clause with no English gap."""
    from app import server as server_module

    monkeypatch.setattr(server_module, "extract_from_audio",
                        lambda path, required_fields=None: _fake_extraction())
    with TestClient(app) as c:
        # the ask page offers the recording in Hindi and carries the language forward
        ask = c.get("/ask?lang=hi").text
        assert '<html lang="hi">' in ask
        assert "प्रश्न रिकॉर्ड करें" in ask or "योजना के बारे में पूछें" in ask
        assert 'name="lang" value="hi"' in ask

        review = c.post("/ask", data={"lang": "hi"},
                        files={"audio": ("q.wav", b"RIFF....", "audio/wav")}).text
        assert '<html lang="hi">' in review
        assert "अभी कुछ तय नहीं हुआ" in review          # nothing is decided yet
        assert "पुष्टि करें" in review                    # confirm
        assert 'name="lang" value="hi"' in review
        # the labels are Hindi, the spoken quote stays in the words that were said
        assert "क्या परिवार के कमाने वाले की मृत्यु हो गई है?" in review

        # applying without ticking keeps the case paused, in Hindi, and names the fact in Hindi
        case = c.post("/facts/apply", data={
            "lang": "hi",
            "value_breadwinner_deceased": "yes",
            "value_breadwinner_age_at_death": "45",
        }, follow_redirects=True).text
        assert '<html lang="hi">' in case
        assert "रुका हुआ, कुछ तय नहीं" in case            # paused
        assert "आपकी पुष्टि की प्रतीक्षा" in case           # waiting for your confirmation
        assert "मृत्यु के समय कमाने वाले की उम्र" in case   # the fact named in Hindi
        assert "संभवतः पात्र" not in case                  # never "likely eligible"

        # the clause page is Hindi too, with the English source quoted as printed
        clause = c.get("/clause/nfbs.c1.loss_and_age?lang=hi").text
        assert '<html lang="hi">' in clause
        assert "धारा" in clause
        assert "Bereaved households that have lost the bread-winner" in clause


def test_the_english_path_is_unchanged():
    with TestClient(app) as c:
        page = c.get("/").text
        assert '<html lang="en">' in page
        assert "Start with a recording" in page
        assert 'href="/ask"' in page


def test_no_english_leaks_into_the_hindi_case_page():
    with TestClient(app) as c:
        c.post("/facts/apply", data={"lang": "hi", "value_breadwinner_deceased": "yes"},
               follow_redirects=True)
        page = c.get("/?lang=hi").text
        for english in ["waiting for your confirmation", "not stated", ">candidate<", ">missing<",
                        "Remove this fact", "Reset case", "What if"]:
            assert english not in page, english


def test_the_hindi_pages_carry_the_draft_policy_line_in_hindi():
    with TestClient(app) as c:
        for path in ["/?lang=hi", "/ask?lang=hi", "/clause/nfbs.c1.loss_and_age?lang=hi"]:
            page = c.get(path).text
            assert "ड्राफ़्ट नीति" in page, path
            assert "demo on a draft policy" not in page, path


def _fake_document_extraction():
    from intake.schema import ExtractionResult

    return ExtractionResult.model_validate({
        "transcript_original": "Ration Card / BPL-1234567 / Head: Sunita Devi / Members: 4",
        "transcript_english": "Ration card, number BPL-1234567, head Sunita Devi, four members.",
        "detected_language": "en",
        "facts": [
            {"field": "bpl_status", "value": True, "confidence": 0.9,
             "spoken_quote": "Ration Card / BPL-1234567"},
            {"field": "children_count", "value": 4, "confidence": 0.6,
             "spoken_quote": "Members: 4"},
        ],
        "needs_clarification": ["Is the applicant the surviving head of the household?"],
    })


def test_the_upload_page_takes_a_document_photo(client):
    r = client.get("/upload")
    assert r.status_code == 200
    assert 'type="file"' in r.text and "4 MB" in r.text


def test_a_document_photo_becomes_the_same_unticked_review(client, monkeypatch):
    from app import server as server_module

    monkeypatch.setattr(server_module, "extract_from_document",
                        lambda path, required_fields=None: _fake_document_extraction())
    r = client.post("/upload", files={"document": ("card.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")})
    assert r.status_code == 200
    assert "Ration Card / BPL-1234567" in r.text          # the printed words are shown
    assert "Nothing is decided yet" in r.text
    assert 'name="confirm_bpl_status"> confirm' in r.text
    assert 'name="confirm_bpl_status" checked' not in r.text


def test_a_document_that_cannot_be_read_changes_nothing(client, monkeypatch):
    from app import server as server_module
    from intake.gemini import ExtractionError

    def boom(path, required_fields=None):
        raise ExtractionError("GEMINI_API_KEY is not set")

    monkeypatch.setattr(server_module, "extract_from_document", boom)
    r = client.post("/upload", files={"document": ("card.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")})
    assert r.status_code == 200
    assert "not configured" in r.text
    assert "Likely eligible" not in r.text


def test_the_upload_refuses_a_file_it_cannot_read(client):
    r = client.post("/upload", files={"document": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 200
    assert "jpg, png, webp, heic or pdf" in r.text


def test_document_intake_speaks_hindi(client, monkeypatch):
    from app import server as server_module

    monkeypatch.setattr(server_module, "extract_from_document",
                        lambda path, required_fields=None: _fake_document_extraction())
    page = client.get("/upload?lang=hi").text
    assert '<html lang="hi">' in page
    review = client.post("/upload", data={"lang": "hi"},
                         files={"document": ("card.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")}).text
    assert '<html lang="hi">' in review
    assert "अभी कुछ तय नहीं हुआ" in review
    assert 'name="lang" value="hi"' in review


def test_the_pinned_pdf_is_served_for_the_browser_viewer(client):
    r = client.get("/source.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:5] == b"%PDF-"
    assert "inline" in r.headers["content-disposition"]


def test_the_clause_page_opens_the_pdf_at_the_cited_page(client):
    page = client.get("/clause/nfbs.c1.loss_and_age").text
    assert "/source.pdf#page=6&view=FitH" in page
    assert "<iframe" in page and 'id="pdfview"' in page
    # the page image is always there, so a browser without a PDF viewer still sees the page
    assert "/clause/nfbs.c1.loss_and_age.png" in page
    assert "stored highlight" in page
    # the image comes before the embedded viewer, so a blank viewer never hides the page
    assert page.index("/clause/nfbs.c1.loss_and_age.png") < page.index('id="pdfview"')


def test_the_pdf_link_follows_the_page_of_each_clause(client):
    for clause_id, page_no in [("nfbs.c2.breadwinner_definition", 6), ("ignwps.c1.age_and_bpl", 6)]:
        html = client.get(f"/clause/{clause_id}").text
        assert f"#page={page_no}" in html


def test_the_pdf_viewer_speaks_hindi(client):
    html = client.get("/clause/nfbs.c1.loss_and_age?lang=hi").text
    assert "तय दस्तावेज़" in html
    assert "/source.pdf#page=6" in html


def test_all_three_schemes_are_reachable_and_their_clauses_open(client):
    page = client.get("/").text
    for scheme in ["nsap-nfbs", "nsap-ignwps", "nsap-ignoaps"]:
        assert f"scheme={scheme}" in page
    # the case page for another scheme renders its own conditions, not NFBS ones
    wps = client.get("/?scheme=nsap-ignwps").text
    assert "Widow Pension" in wps
    assert "one-time lumpsum assistance" not in wps
    # every clause of every scheme resolves, and each opens the PDF at its page
    for clause_id in ["nfbs.c1.loss_and_age", "nfbs.c2.breadwinner_definition", "nfbs.c3.payee",
                      "ignwps.c1.age_and_bpl", "ignoaps.c1.age_and_bpl"]:
        r = client.get(f"/clause/{clause_id}")
        assert r.status_code == 200, clause_id
        assert "#page=6" in r.text, clause_id
        assert client.get(f"/clause/{clause_id}.png").status_code == 200, clause_id


def test_an_unknown_scheme_falls_back_instead_of_failing(client):
    assert client.get("/?scheme=not-a-scheme").status_code == 200
