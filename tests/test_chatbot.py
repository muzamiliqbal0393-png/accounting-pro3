"""Tests for the Pro Bot assistant (local engine + stored transcripts)."""
import chatbot
from extensions import db
from models import ChatMessage


def _ask(client, message, session="testsession1234567", page="/"):
    response = client.post("/api/chat",
                           json={"message": message, "session": session, "page": page})
    assert response.status_code == 200, response.data[:300]
    return response.get_json()


def test_assistant_returns_a_reply(client):
    data = _ask(client, "hello")
    assert data["intent"] == "greeting"
    assert "Pro Bot" in data["reply"]
    assert data["session"]


def test_assistant_answers_roman_urdu(client):
    data = _ask(client, "voucher kaise post karun?")
    assert data["intent"] == "voucher"
    assert "Post" in data["reply"] or "post" in data["reply"]


def test_assistant_knows_the_modules(client):
    data = _ask(client, "what modules are included?")
    assert data["intent"] == "modules"
    for module in ("Trial balance", "General ledger", "Adjusting entries"):
        assert module.lower() in data["reply"].lower()


def test_transcript_is_stored_and_readable(client):
    session = "storeme1234567890"
    _ask(client, "is my data secure?", session=session)
    rows = ChatMessage.query.filter_by(session_id=session).all()
    assert [r.role for r in rows] == ["user", "bot"]
    assert rows[0].content == "is my data secure?"

    history = client.get(f"/api/chat/history?session={session}").get_json()
    assert len(history["messages"]) == 2
    assert history["messages"][1]["role"] == "bot"


def test_empty_message_is_rejected(client):
    response = client.post("/api/chat", json={"message": "   "})
    assert response.status_code == 400


def test_unknown_question_gets_guided_fallback(client):
    data = _ask(client, "zxqv wplk")
    assert data["intent"] == "unknown"
    assert data["quick"]            # quick replies are offered


def test_signed_in_user_gets_own_figures(client):
    """The assistant can only see the caller's own books."""
    client.post("/register", data={
        "name": "Bot Tester", "email": "bot@example.com",
        "password": "Secret12345", "confirm": "Secret12345",
        "business_name": "Bot Traders"}, follow_redirects=True)
    data = _ask(client, "mera profit kitna hai")
    assert data["intent"] == "who_am_i"
    assert "Bot Traders" in data["reply"] or "signed in" in data["reply"].lower()


def test_engine_has_no_external_dependency():
    """The assistant is a pure local module: no network client in the file."""
    source = open(chatbot.__file__).read()
    for forbidden in ("requests", "openai", "anthropic", "http://", "https://"):
        assert forbidden not in source


# ---------------------------------------------------------------------------
# language handling and business knowledge (v2 engine)
# ---------------------------------------------------------------------------
def test_urdu_question_gets_an_urdu_answer(client):
    data = _ask(client, "ٹرائل بیلنس کیا ہے؟")
    assert data["lang"] == "ur"
    assert data["intent"] == "trial_balance"
    assert any("\u0600" <= ch <= "\u06ff" for ch in data["reply"])


def test_roman_urdu_gets_a_roman_answer(client):
    data = _ask(client, "depreciation kaise lagate hain?")
    assert data["lang"] == "roman"
    assert data["intent"] == "depreciation"
    assert "Depreciation" in data["reply"]


def test_english_stays_english(client):
    data = _ask(client, "How do I post a voucher?")
    assert data["lang"] == "en"
    assert data["intent"] == "voucher"


def test_language_question_is_answered(client):
    data = _ask(client, "aap kis language me baat karte hain?")
    assert data["intent"] == "language"
    assert "English" in data["reply"] and "اردو" in data["reply"]


def test_knows_business_concepts(client):
    for question, intent in (("what is debit and credit", "debit_credit"),
                             ("accrual basis kya hota hai", "accrual"),
                             ("capital aur drawings me farq", "capital"),
                             ("sales tax kaise record karun", "tax"),
                             ("salary ka voucher kaise banao", "payroll")):
        assert _ask(client, question)["intent"] == intent


def test_live_business_snapshot_uses_own_books(client, seeded):
    data = _ask(client, "my business figures")
    assert data["intent"] == "who_am_i"
    assert "Test Traders" in data["reply"]
    assert "Revenue" in data["reply"]


def test_live_urdu_snapshot(client, seeded):
    data = _ask(client, "میرے کاروبار کے اعداد بتائیں")
    assert data["intent"] == "who_am_i"
    assert "Test Traders" in data["reply"]
    assert "آمدنی" in data["reply"] or "نقدی" in data["reply"]


def test_live_profit_figures(client, seeded):
    data = _ask(client, "mera profit kitna hai")
    assert data["intent"] == "who_am_i"
    assert "Net profit" in data["reply"]
    data = _ask(client, "show my top products")
    assert "Top products" in data["reply"] or "No products" in data["reply"]
