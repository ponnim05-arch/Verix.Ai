import base64
import os
import stat

import pytest

from app.crypto import DecryptionError, KeyConfigError, Vault, load_vault


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode()


@pytest.fixture
def vault():
    return Vault(os.urandom(32))


def test_round_trip(vault):
    blob = vault.encrypt(b"hello invoice", b"aad")
    assert vault.decrypt(blob, b"aad") == b"hello invoice"


def test_blob_layout_and_fresh_nonce(vault):
    a = vault.encrypt(b"same", b"aad")
    b = vault.encrypt(b"same", b"aad")
    assert a[0] == 1 and len(a) == 1 + 12 + len(b"same") + 16
    assert a != b and a[1:13] != b[1:13]
    assert b"same" not in a


def test_key_must_be_32_bytes():
    for bad in (b"", b"x" * 16, b"x" * 33):
        with pytest.raises(KeyConfigError):
            Vault(bad)


def test_wrong_key_fails(vault):
    blob = vault.encrypt(b"x", b"aad")
    with pytest.raises(DecryptionError):
        Vault(os.urandom(32)).decrypt(blob, b"aad")


def test_wrong_aad_fails(vault):
    blob = vault.encrypt(b"x", b"documents:result:1")
    with pytest.raises(DecryptionError):
        vault.decrypt(blob, b"documents:result:2")


@pytest.mark.parametrize("cut", [0, 1, 5, 13, 20])
def test_truncated_blob_fails(vault, cut):
    blob = vault.encrypt(b"payload", b"aad")
    with pytest.raises(DecryptionError):
        vault.decrypt(blob[:cut], b"aad")


def test_wrong_version_byte_fails(vault):
    blob = bytearray(vault.encrypt(b"x", b"aad"))
    blob[0] = 2
    with pytest.raises(DecryptionError):
        vault.decrypt(bytes(blob), b"aad")


def test_tampered_ciphertext_fails(vault):
    blob = bytearray(vault.encrypt(b"payload", b"aad"))
    blob[-1] ^= 1
    with pytest.raises(DecryptionError):
        vault.decrypt(bytes(blob), b"aad")


def test_decryption_error_never_contains_key_or_plaintext():
    key = os.urandom(32)
    v = Vault(key)
    blob = v.encrypt(b"TOP-SECRET-PLAINTEXT", b"aad")
    with pytest.raises(DecryptionError) as exc:
        v.decrypt(blob, b"other")
    text = str(exc.value) + repr(exc.value)
    assert "TOP-SECRET" not in text and b64(key) not in text and key.hex() not in text


def test_load_vault_from_env_key(tmp_path):
    key = os.urandom(32)
    v = load_vault({"VERIX_ENCRYPTION_KEY": b64(key)}, tmp_path)
    assert Vault(key).decrypt(v.encrypt(b"x", b"a"), b"a") == b"x"
    assert not (tmp_path / "verix.key").exists()


@pytest.mark.parametrize("bad", ["not base64 !!!", b64(b"short"), b64(os.urandom(33)), "A" * 5])
def test_invalid_env_key_raises_without_echoing_it(tmp_path, bad):
    with pytest.raises(KeyConfigError) as exc:
        load_vault({"VERIX_ENCRYPTION_KEY": bad}, tmp_path)
    assert "VERIX_ENCRYPTION_KEY" in str(exc.value)
    assert bad not in str(exc.value)


def test_key_file_is_created_0600_and_reused(tmp_path):
    v1 = load_vault({}, tmp_path)
    path = tmp_path / "verix.key"
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    blob = v1.encrypt(b"x", b"a")
    v2 = load_vault({}, tmp_path)
    assert v2.decrypt(blob, b"a") == b"x"


def test_key_file_is_created_inside_a_missing_data_dir(tmp_path):
    load_vault({}, tmp_path / "nested" / "data")
    assert (tmp_path / "nested" / "data" / "verix.key").exists()


def test_require_key_without_key_raises_and_creates_no_file(tmp_path):
    with pytest.raises(KeyConfigError, match="VERIX_ENCRYPTION_KEY"):
        load_vault({"VERIX_REQUIRE_KEY": "1"}, tmp_path)
    assert not (tmp_path / "verix.key").exists()


def test_empty_env_key_counts_as_unset(tmp_path):
    load_vault({"VERIX_ENCRYPTION_KEY": ""}, tmp_path)
    assert (tmp_path / "verix.key").exists()


def test_corrupt_key_file_raises_without_echoing_content(tmp_path):
    (tmp_path / "verix.key").write_text("garbage-content-xyz")
    with pytest.raises(KeyConfigError) as exc:
        load_vault({}, tmp_path)
    assert "garbage-content-xyz" not in str(exc.value)


# --- M4: a startup log line says where the key came from, never the key ---


def test_startup_log_says_the_key_came_from_the_environment(tmp_path, caplog):
    import logging

    key = b64(os.urandom(32))
    with caplog.at_level(logging.INFO, logger="verix.crypto"):
        load_vault({"VERIX_ENCRYPTION_KEY": key}, tmp_path)
    assert "VERIX_ENCRYPTION_KEY" in caplog.text and "environment" in caplog.text
    assert key not in caplog.text


def test_startup_log_warns_about_a_generated_key_file(tmp_path, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="verix.crypto"):
        load_vault({}, tmp_path)
        load_vault({}, tmp_path)
    assert "generated" in caplog.text and "key file" in caplog.text
    assert "ephemeral" in caplog.text and "lost" in caplog.text
    assert "read from the key file" in caplog.text
    assert (tmp_path / "verix.key").read_text() not in caplog.text


def test_the_dockerfile_trusts_the_platform_proxy():
    from pathlib import Path

    text = (Path(__file__).parent.parent / "Dockerfile").read_text()
    assert "VERIX_TRUST_PROXY=1" in text
