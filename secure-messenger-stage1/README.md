# Secure Messenger (Stage 1)

FastAPI secure messaging backend with:
- JWT authentication
- bcrypt password hashing
- AES-256-GCM encryption at rest
- SSE real-time stream
- async publish flow

## Setup

1. Create a `.env` file (do not commit it), based on `.env.example`:
- `JWT_SECRET`: long random string
- `AES_KEY_HEX`: exactly 64 hex chars (32 bytes)

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Run:
```bash
uvicorn server.main:app --reload
```

## Why These Choices

- `bcrypt` instead of SHA-256 for passwords:
bcrypt is intentionally slow and salted, so brute-force attacks on leaked hashes are much harder.

- `AES-256-GCM` for messages:
GCM provides confidentiality and integrity. Tampered ciphertext fails decryption instead of returning corrupted plaintext.

- `SSE` instead of WebSockets (for this stage):
SSE is simple and reliable for server-to-client push, fits one-way real-time updates, and requires less protocol complexity.

- FastAPI dependency injection (`Depends(require_auth)`):
Centralized auth logic avoids duplicated token checks and keeps protected routes consistent and testable.

- Service layer (`services.py`) + routes:
Routes stay focused on HTTP concerns, while business logic is isolated for easier testing and maintenance.

## Security and Trade-offs

- SSE browser compatibility:
Native browser `EventSource` cannot send custom headers, so the app supports `?token=` for stream auth.
Trade-off: query tokens may appear in logs/history.

- Key lifecycle:
AES and JWT secrets are loaded from environment variables so encrypted data remains decryptable after server restart.
If keys rotate without migration strategy, old data/tokens are affected.

## Production Improvements

- Use a secret manager (not plain `.env`) for key storage.
- Add token revocation/rotation strategy.
- Add login rate limiting and abuse protection.
- Terminate TLS at ingress/proxy.
- Use PostgreSQL + migrations (Alembic).
- Use Redis pub/sub for multi-instance SSE broadcast.

## Testing

```bash
pytest tests/ -v
```
