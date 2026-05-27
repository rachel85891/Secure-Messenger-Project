import json
import threading
import time
from getpass import getpass
from typing import Any

import httpx

BASE_URL = "http://localhost:8000"


def prompt_auth() -> tuple[str, str]:
    """Prompt user to register/login and return (token, username)."""
    while True:
        print("\nWelcome to Secure Messenger")
        print("1) Register")
        print("2) Login")
        choice = input("Choose an option (1/2): ").strip()

        if choice not in {"1", "2"}:
            print("Invalid choice. Please enter 1 or 2.")
            continue

        username = input("Username: ").strip()
        password = getpass("Password: ")

        if not username or not password:
            print("Username and password are required.")
            continue

        try:
            with httpx.Client(timeout=10.0) as client:
                if choice == "1":
                    reg_resp = client.post(
                        f"{BASE_URL}/register",
                        json={"username": username, "password": password},
                    )
                    if reg_resp.is_success:
                        print("Registration successful. Logging in...")
                    elif reg_resp.status_code == 400:
                        print(reg_resp.json().get("detail", "Username already exists."))
                    else:
                        print(f"Registration failed ({reg_resp.status_code}): {reg_resp.text}")
                        continue

                login_resp = client.post(
                    f"{BASE_URL}/login",
                    json={"username": username, "password": password},
                )

            if login_resp.is_success:
                token = login_resp.json().get("access_token")
                if token:
                    print(f"Authenticated as '{username}'.")
                    return token, username
                print("Login response did not include an access token.")
            else:
                detail = ""
                try:
                    detail = login_resp.json().get("detail", "")
                except Exception:
                    detail = login_resp.text
                print(f"Login failed ({login_resp.status_code}): {detail}")

        except httpx.RequestError as exc:
            print(f"Could not reach server: {exc}")


def _print_incoming(message: dict[str, Any], my_username: str) -> None:
    sender = message.get("sender")
    content = message.get("content")
    if not sender or content is None:
        return
    if sender == my_username:
        return
    print(f"\n[{sender}]: {content}")
    print("> ", end="", flush=True)


def listen_for_messages(token: str, my_username: str, stop_event: threading.Event) -> None:
    """Background SSE listener with reconnect on disconnect/errors."""
    headers = {"Authorization": f"Bearer {token}"}

    while not stop_event.is_set():
        try:
            with httpx.Client(timeout=None) as client:
                with client.stream("GET", f"{BASE_URL}/stream", headers=headers) as response:
                    if response.status_code != 200:
                        print(f"\nStream connection failed ({response.status_code}). Retrying...")
                        time.sleep(2)
                        continue

                    for line in response.iter_lines():
                        if stop_event.is_set():
                            return
                        if not line:
                            continue

                        text = line.decode("utf-8") if isinstance(line, bytes) else line
                        if not text.startswith("data:"):
                            continue

                        payload = text[len("data:") :].strip()
                        if not payload:
                            continue

                        try:
                            message = json.loads(payload)
                        except json.JSONDecodeError:
                            continue

                        _print_incoming(message, my_username)

        except httpx.RequestError as exc:
            if stop_event.is_set():
                return
            print(f"\nStream disconnected: {exc}. Reconnecting...")
            time.sleep(2)
        except Exception as exc:
            if stop_event.is_set():
                return
            print(f"\nUnexpected stream error: {exc}. Reconnecting...")
            time.sleep(2)


def main_loop() -> None:
    token, username = prompt_auth()
    headers = {"Authorization": f"Bearer {token}"}

    recipient = input("Send messages to (username): ").strip()
    while not recipient:
        recipient = input("Send messages to (username): ").strip()

    try:
        with httpx.Client(timeout=10.0) as client:
            history_resp = client.get(f"{BASE_URL}/messages", headers=headers)
        if history_resp.is_success:
            print("\n--- Message History ---")
            for msg in history_resp.json():
                sender = msg.get("sender", "?")
                content = msg.get("content", "")
                print(f"[{sender}]: {content}")
            print("--- End History ---\n")
        else:
            print(f"Could not fetch history ({history_resp.status_code}).")
    except httpx.RequestError as exc:
        print(f"Could not fetch history: {exc}")

    stop_event = threading.Event()
    listener = threading.Thread(
        target=listen_for_messages,
        args=(token, username, stop_event),
        daemon=True,
    )
    listener.start()

    print("Type your message and press Enter. Type 'quit' to exit.")
    while True:
        try:
            content = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            content = "quit"

        if not content:
            continue

        if content.lower() == "quit":
            stop_event.set()
            print("Goodbye.")
            break

        payload = {"recipient": recipient, "content": content}
        try:
            with httpx.Client(timeout=10.0) as client:
                send_resp = client.post(f"{BASE_URL}/messages", headers=headers, json=payload)
            if not send_resp.is_success:
                detail = send_resp.text
                try:
                    detail = send_resp.json().get("detail", detail)
                except Exception:
                    pass
                print(f"Send failed ({send_resp.status_code}): {detail}")
        except httpx.RequestError as exc:
            print(f"Send failed: {exc}")


if __name__ == "__main__":
    main_loop()
