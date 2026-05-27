"""Business logic for authentication and messaging routes."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .auth import create_token, hash_password, verify_password
from .crypto import decrypt, encrypt
from .models import Message, User
from .schemas import MessageResponse, SendMessageRequest, TokenResponse

GLOBAL_RECIPIENT = "global"


def register_user(db: Session, username: str, password: str) -> None:
    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user:
        raise ValueError("Username is already registered.")

    new_user = User(username=username, password_hash=hash_password(password))
    db.add(new_user)
    db.commit()
    db.refresh(new_user)


def login_user(db: Session, username: str, password: str) -> TokenResponse | None:
    user = db.query(User).filter(User.username == username).first()
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return TokenResponse(access_token=create_token(username=user.username), token_type="bearer")


def send_encrypted_message(db: Session, username: str, body: SendMessageRequest) -> MessageResponse:
    # Stage 2 global-room behavior: every message is addressed to the shared room.
    new_msg = Message(sender=username, recipient=GLOBAL_RECIPIENT, ciphertext=encrypt(body.content))
    db.add(new_msg)
    db.commit()
    db.refresh(new_msg)

    return MessageResponse(
        id=new_msg.id,
        sender=new_msg.sender,
        recipient=new_msg.recipient,
        content=body.content,
        created_at=new_msg.created_at,
    )


def get_user_messages(db: Session, username: str) -> list[MessageResponse]:
    db_messages = (
        db.query(Message)
        .order_by(Message.created_at.asc())
        .all()
    )

    response_list: list[MessageResponse] = []
    for msg in db_messages:
        try:
            content = decrypt(msg.ciphertext)
        except Exception:
            content = "[Error: Could not decrypt message content]"

        response_list.append(
            MessageResponse(
                id=msg.id,
                sender=msg.sender,
                recipient=msg.recipient,
                content=content,
                created_at=msg.created_at,
            )
        )
    return response_list
