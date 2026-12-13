import pytest

from dotpost.crypto import TokenCipher


def test_round_trip():
    c = TokenCipher(TokenCipher.generate_key())
    blob = c.encrypt({"refresh_token": "abc"})
    assert "abc" not in blob
    assert c.decrypt(blob) == {"refresh_token": "abc"}


def test_wrong_key():
    blob = TokenCipher(TokenCipher.generate_key()).encrypt({"a": 1})
    with pytest.raises(ValueError):
        TokenCipher(TokenCipher.generate_key()).decrypt(blob)
