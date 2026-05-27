from __future__ import annotations

from typing import Dict

import httpx

BASE_URL = "http://localhost:8000"
USERS: dict[str, str] = {
    "alice": "alice-secret",
    "bob": "bob-secret",
    "charlie": "charlie-secret",
}

SEED_MESSAGES = [
    ("alice", "bob", "Hey everyone"),
    ("bob", "alice", "Nice, I can see this"),
    ("charlie", "alice", "Encryption is working"),
    ("alice", "charlie", "Great, real-time is up too"),
    ("bob", "charlie", "Looks solid from my side"),
]


def register_user(client: httpx.Client, username: str, password: str) -> bool:
    response = client.post(
        f"{BASE_URL}/register",
        json={"username": username, "password": password},
    )

    if response.status_code in (200, 201):
        print(f"[OK] Registered user: {username}")
        return True

    if response.status_code == 400:
        detail = ""
        try:
            detail = response.json().get("detail", "")
        except Exception:
            detail = response.text
        if "already" in detail.lower() or "registered" in detail.lower():
            print(f"[SKIP] User already exists: {username}")
            return True

    print(f"[FAIL] Register {username}: {response.status_code} {response.text}")
    return False


def login_user(client: httpx.Client, username: str, password: str) -> str | None:
    response = client.post(
        f"{BASE_URL}/login",
        json={"username": username, "password": password},
    )

    if not response.is_success:
        print(f"[FAIL] Login {username}: {response.status_code} {response.text}")
        return None

    token = response.json().get("access_token")
    if not token:
        print(f"[FAIL] Login {username}: missing access_token in response")
        return None

    print(f"[OK] Logged in user: {username}")
    return token


def send_message(
    client: httpx.Client,
    sender: str,
    recipient: str,
    content: str,
    token: str,
) -> bool:
    response = client.post(
        f"{BASE_URL}/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"recipient": recipient, "content": content},
    )

    if response.is_success:
        print(f"[OK] {sender} -> {recipient}: {content}")
        return True

    print(f"[FAIL] {sender} -> {recipient}: {response.status_code} {response.text}")
    return False


def main() -> None:
    print("== Secure Messenger Seed ==")
    print(f"Target API: {BASE_URL}")

    try:
        with httpx.Client(timeout=10.0) as client:
            print("\n[STEP 1/4] Ensuring test users exist...")
            for username, password in USERS.items():
                ok = register_user(client, username, password)
                if not ok:
                    print("Seeding aborted due to registration failure.")
                    return

            print("\n[STEP 2/4] Logging in users...")
            tokens: Dict[str, str] = {}
            for username, password in USERS.items():
                token = login_user(client, username, password)
                if not token:
                    print("Seeding aborted due to login failure.")
                    return
                tokens[username] = token

            print("\n[STEP 3/4] Sending seed messages...")
            success_count = 0
            for sender, recipient, content in SEED_MESSAGES:
                sent = send_message(client, sender, recipient, content, tokens[sender])
                if sent:
                    success_count += 1

            print("\n[STEP 4/4] Done")
            print(f"Messages sent successfully: {success_count}/{len(SEED_MESSAGES)}")
            if success_count == len(SEED_MESSAGES):
                print("Seed completed successfully.")
            else:
                print("Seed completed with some message delivery failures.")

    except httpx.RequestError as exc:
        print(f"[ERROR] Could not reach API at {BASE_URL}: {exc}")


if __name__ == "__main__":
    main()
