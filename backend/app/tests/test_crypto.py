from fastapi.testclient import TestClient
from app.core.crypto import decrypt_secret, encrypt_secret, is_encrypted_secret
from app.models.entities import AISettings


def test_api_key_encrypted_at_rest_and_roundtrips(client: TestClient, auth_headers, db):
    sample_key = "test-secret-key-value-1234567890-abcdef"
    put_res = client.put(
        "/api/v1/ai/settings",
        json={"provider": "gemini", "api_key": sample_key},
        headers=auth_headers,
    )
    assert put_res.status_code == 200
    assert put_res.json()["has_api_key"] is True
    assert put_res.json()["api_key_hint"] == "...cdef"

    row = db.query(AISettings).first()
    assert row is not None
    assert row.api_key != sample_key
    assert is_encrypted_secret(row.api_key)
    assert decrypt_secret(row.api_key) == sample_key

    # Idempotent re-encryption & legacy plaintext compatibility
    assert encrypt_secret(row.api_key) == row.api_key
    assert decrypt_secret("legacy-plain") == "legacy-plain"
