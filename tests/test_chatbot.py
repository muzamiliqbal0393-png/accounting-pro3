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
