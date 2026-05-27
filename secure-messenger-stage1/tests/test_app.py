"""
test_app.py — Stage 1 test suite.

╔══════════════════════════════════════════════════════════════════════╗
║  YOUR TASK: the test structure is given. Some tests are complete,   ║
║  others have a TODO for you to finish.                              ║
╚══════════════════════════════════════════════════════════════════════╝

HOW TO RUN:
  pytest tests/ -v

HOW TESTS WORK HERE:
  We use FastAPI's TestClient — it sends real HTTP requests to your app
  without needing to start a server. Each test gets a fresh, empty
  database so tests never interfere with each other.

  The test database is a separate file (test_messenger.db) and is
  wiped clean before every single test.
"""

import json
import queue
import threading
import time
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("JWT_SECRET", "test-jwt-secret-not-for-production")
os.environ.setdefault(
    "AES_KEY_HEX",
    "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
)

from server.main import app
from server.models import Base, get_db
from server.crypto import encrypt, decrypt


# ---------------------------------------------------------------------------
# Test database setup — uses a separate file, wiped before each test
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite:///./test_messenger.db"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def register_and_login(client, username="alice", password="secret123") -> str:
    """Register a user and return their JWT token."""
    client.post("/register", json={"username": username, "password": password})
    response = client.post("/login", json={"username": username, "password": password})
    return response.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ===========================================================================
# 1. Authentication tests
# ===========================================================================

class TestAuthentication:

    def test_register_success(self, client):
        response = client.post("/register", json={"username": "alice", "password": "secret123"})
        assert response.status_code == 201

    def test_register_duplicate_username(self, client):
        client.post("/register", json={"username": "alice", "password": "secret123"})
        response = client.post("/register", json={"username": "alice", "password": "other-password"})
        assert response.status_code == 400

    def test_register_password_too_short(self, client):
        response = client.post("/register", json={"username": "alice", "password": "abc"})
        assert response.status_code == 422   # Pydantic rejects it before your code runs

    def test_login_success(self, client):
        client.post("/register", json={"username": "alice", "password": "secret123"})
        response = client.post("/login", json={"username": "alice", "password": "secret123"})
        assert response.status_code == 200
        assert "access_token" in response.json()

    def test_login_wrong_password(self, client):
        client.post("/register", json={"username": "alice", "password": "secret123"})
        response = client.post("/login", json={"username": "alice", "password": "wrongpassword"})
        assert response.status_code == 401

    def test_login_unknown_user(self, client):
        response = client.post("/login", json={"username": "ghost", "password": "secret123"})
        assert response.status_code == 401

    def test_messages_require_token(self, client):
        response = client.get("/messages")
        assert response.status_code in (401, 403)

    def test_messages_reject_bad_token(self, client):
        response = client.get("/messages", headers={"Authorization": "Bearer fake-token"})
        assert response.status_code == 401

    def test_messages_accept_valid_token(self, client):
        token = register_and_login(client)
        response = client.get("/messages", headers=auth(token))
        assert response.status_code == 200


# ===========================================================================
# 2. Encryption tests
# ===========================================================================

class TestEncryption:

    def test_encrypt_is_not_plain_text(self):
        assert encrypt("hello world") != "hello world"

    def test_decrypt_round_trip(self):
        original = "this is a secret message"
        assert decrypt(encrypt(original)) == original

    def test_same_message_encrypts_differently_each_time(self):
        # fresh nonce every call → different ciphertext
        assert encrypt("hello") != encrypt("hello")

    def test_tampered_ciphertext_raises(self):
        blob = encrypt("original")
        tampered = blob[:-4] + "XXXX"
        with pytest.raises(Exception):
            decrypt(tampered)

    # TODO — complete this test:
    # After sending a message via POST /messages, query the database directly
    # and verify that the stored ciphertext is NOT the plain text,
    # but that decrypt(ciphertext) DOES return the original plain text.
    def test_messages_are_stored_encrypted(self, client):
        from server.models import Message
        # 1. Register and log in a user, and ensure a second user exists as a recipient
        token: str = register_and_login(client, username="alice", password="secret123")
        client.post("/register", json={"username": "bob", "password": "secret456"})
        
        # 2. Transmit an explicit plain text message via the API route
        plain_text_message: str = "super-secret-payload-123"
        response = client.post(
            "/messages",
            json={"content": plain_text_message, "recipient": "bob"},
            headers=auth(token)
        )
        assert response.status_code == 201
        
        # 3. Intercept the database storage tier to extract raw state records
        db = TestingSession()
        row: Message = db.query(Message).first()
        db.close()
        
        # 4. Assertions: Ensure cryptographic privacy inside the persistence architecture
        assert row is not None, "Message was not committed to the database."
        assert row.ciphertext != plain_text_message, "Security flaw: Plaintext stored in the database!"
        assert decrypt(row.ciphertext) == plain_text_message, "Decryption failure: Decrypted database value mismatch."


# ===========================================================================
# 3. Messaging tests
# ===========================================================================

class TestMessaging:

    def test_send_message_success(self, client):
        alice_token = register_and_login(client, "alice", "secret123")
        register_and_login(client, "bob", "secret456")

        response = client.post(
            "/messages",
            json={"content": "hello bob", "recipient": "bob"},
            headers=auth(alice_token),
        )
        assert response.status_code == 201
        data = response.json()
        assert data["content"] == "hello bob"   # returned decrypted
        assert data["sender"] == "alice"
        assert data["recipient"] == "bob"

    def test_get_messages_returns_decrypted(self, client):
        alice_token = register_and_login(client, "alice", "secret123")
        register_and_login(client, "bob", "secret456")

        client.post("/messages", json={"content": "hi bob", "recipient": "bob"}, headers=auth(alice_token))

        response = client.get("/messages", headers=auth(alice_token))
        assert response.status_code == 200
        messages = response.json()
        assert len(messages) >= 1
        assert messages[0]["content"] == "hi bob"   # must be decrypted, not ciphertext

    # TODO — complete this test:
    # Alice sends a message to Bob. Bob sends a message to Alice.
    # Verify that GET /messages returns ONLY the messages
    # where the requesting user is sender OR recipient.
    def test_user_sees_only_their_messages(self, client):
        # 1. Instantiate three distinct isolated entities in the database instance
        alice_token: str = register_and_login(client, "alice", "secret123")
        bob_token: str = register_and_login(client, "bob", "secret456")
        charlie_token: str = register_and_login(client, "charlie", "secret789")

        # 2. Context creation: Alice and Bob converse, while Charlie sends an un-associated message to Bob
        client.post("/messages", json={"content": "Alice to Bob", "recipient": "bob"}, headers=auth(alice_token))
        client.post("/messages", json={"content": "Bob to Alice", "recipient": "alice"}, headers=auth(bob_token))
        client.post("/messages", json={"content": "Charlie to Bob", "recipient": "bob"}, headers=auth(charlie_token))

        # 3. Test View Isolation for Alice: Must see only messages where she is either sender or recipient
        alice_response = client.get("/messages", headers=auth(alice_token))
        assert alice_response.status_code == 200
        alice_messages = alice_response.json()
        
        # Alice should see exactly 2 messages (Alice to Bob, and Bob to Alice), but NOT Charlie's message
        assert len(alice_messages) == 2
        for msg in alice_messages:
            assert "alice" in [msg["sender"], msg["recipient"]]
            assert msg["content"] != "Charlie to Bob"

        # 4. Test View Isolation for Charlie: Must see only his exclusive outgoing messages
        charlie_response = client.get("/messages", headers=auth(charlie_token))
        assert charlie_response.status_code == 200
        charlie_messages = charlie_response.json()
        
        # Charlie should see exactly 1 message (Charlie to Bob)
        assert len(charlie_messages) == 1
        assert charlie_messages[0]["content"] == "Charlie to Bob"
        assert charlie_messages[0]["sender"] == "charlie"


# ===========================================================================
# 4. SSE / Real-time broadcast tests
# ===========================================================================

def _wait_for_sse_message(stream_response, timeout_seconds: float = 5.0):
    deadline = time.time() + timeout_seconds
    for line in stream_response.iter_lines():
        if time.time() > deadline:
            break
        if not line:
            continue
        text = line.decode("utf-8") if isinstance(line, bytes) else line
        if not text.startswith("data:"):
            continue
        payload = text[len("data:"):].strip()
        if not payload:
            continue
        return json.loads(payload)
    return None


class TestSSE:

    def test_sse_stream_receives_broadcast(self, client):
        alice_token = register_and_login(client, "alice", "secret123")
        bob_token = register_and_login(client, "bob", "secret456")

        with client.stream("GET", "/stream", headers=auth(alice_token)) as stream_response:
            assert stream_response.status_code == 200

            send_response = client.post(
                "/messages",
                json={"content": "hello from bob", "recipient": "alice"},
                headers=auth(bob_token),
            )
            assert send_response.status_code == 201

            message = _wait_for_sse_message(stream_response, timeout_seconds=5.0)
            assert message is not None, "Did not receive an SSE message in time."
            assert message["sender"] == "bob"
            assert message["recipient"] == "alice"
            assert message["content"] == "hello from bob"

    def test_stream_requires_authentication(self, client):
        no_token_response = client.get("/stream")
        assert no_token_response.status_code in (401, 403)

        bad_token_response = client.get(
            "/stream",
            headers={"Authorization": "Bearer definitely-not-valid"},
        )
        assert bad_token_response.status_code in (401, 403)

    def test_concurrent_clients_receive_messages(self):
        sender_client = TestClient(app)
        alice_client = TestClient(app)
        bob_client = TestClient(app)

        alice_token = register_and_login(sender_client, "alice", "secret123")
        bob_token = register_and_login(sender_client, "bob", "secret456")
        charlie_token = register_and_login(sender_client, "charlie", "secret789")

        received: "queue.Queue[tuple[str, dict | None]]" = queue.Queue()
        ready = threading.Event()
        ready_count = {"count": 0}
        ready_lock = threading.Lock()

        def listener(name: str, stream_client: TestClient, token: str):
            with stream_client.stream("GET", "/stream", headers=auth(token)) as response:
                assert response.status_code == 200
                with ready_lock:
                    ready_count["count"] += 1
                    if ready_count["count"] == 2:
                        ready.set()
                msg = _wait_for_sse_message(response, timeout_seconds=8.0)
                received.put((name, msg))

        t1 = threading.Thread(target=listener, args=("alice", alice_client, alice_token), daemon=True)
        t2 = threading.Thread(target=listener, args=("bob", bob_client, bob_token), daemon=True)
        t1.start()
        t2.start()

        assert ready.wait(timeout=5.0), "SSE listeners did not become ready in time."

        send_response = sender_client.post(
            "/messages",
            json={"content": "broadcast-check", "recipient": "alice"},
            headers=auth(charlie_token),
        )
        assert send_response.status_code == 201

        first_name, first_msg = received.get(timeout=8.0)
        second_name, second_msg = received.get(timeout=8.0)

        assert first_msg is not None, f"{first_name} did not receive SSE payload."
        assert second_msg is not None, f"{second_name} did not receive SSE payload."
        assert first_msg == second_msg
        assert first_msg["sender"] == "charlie"
        assert first_msg["content"] == "broadcast-check"
