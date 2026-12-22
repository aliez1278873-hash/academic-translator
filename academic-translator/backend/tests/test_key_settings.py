"""Regression coverage for saved-key deletion and storage locations."""

import json
from pathlib import Path

import pytest

from app.services.key_store import ApiKeyStore, api_key_store


@pytest.mark.parametrize("operation", ["clear", "toggle", "replace"])
def test_failed_key_deletion_reports_disk_residue_and_can_be_retried(
    client, monkeypatch, caplog, operation
):
    saved_key = "sk-test-saved-0123456789012345"
    replacement = "sk-test-runtime-0123456789012345"
    store_file = api_key_store.store_file_path()
    settings_url = "/api/settings/api-key"
    assert client.put(settings_url, json={"api_key": saved_key}).json()["persisted"]

    def remove():
        if operation == "clear":
            return client.delete(settings_url)
        if operation == "toggle":
            return client.post(f"{settings_url}/persist?persist=false")
        return client.put(settings_url, json={"api_key": replacement, "persist": False})

    real_unlink = Path.unlink

    def deny_key_unlink(path, *args, **kwargs):
        if path == store_file:
            raise PermissionError("test store is read-only")
        return real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(Path, "unlink", deny_key_unlink)
        response = remove()
        assert response.status_code == 200
        status = response.json()
        assert status["source"] == ("none" if operation == "clear" else "runtime")
        assert not status["persisted"]
        assert status["delete_pending"]
        assert client.get(settings_url).json()["delete_pending"]
        assert ApiKeyStore(store_file).get_effective_key() == saved_key
        assert saved_key not in response.text + caplog.text
        assert replacement not in response.text + caplog.text

    # For a replacement, retry removal without entering the session key again.
    retry = client.post(f"{settings_url}/persist?persist=false") if operation == "replace" else remove()
    assert retry.status_code == 200
    assert not retry.json()["delete_pending"]
    assert not client.get(settings_url).json()["delete_pending"]
    assert not store_file.exists()
    assert not ApiKeyStore(store_file).is_configured()


def test_key_storage_default_paths_and_generated_note(monkeypatch):
    temp_home = api_key_store.store_file_path().parent
    monkeypatch.setattr(Path, "home", lambda: temp_home)
    for variable in ("KEY_STORE_FILE", "MASTER_KEY_FILE", "DEEPSEEK_KEY_FILE_SECRET"):
        monkeypatch.delenv(variable, raising=False)

    key = "sk-test-documentation-0123456789012345"
    store = ApiKeyStore()
    assert store.set_key(key)
    private_dir = temp_home / ".academic-translator"
    assert store.store_file_path() == private_dir / "key_store.json"
    assert (private_dir / "master.key").is_file()
    saved = json.loads(store.store_file_path().read_text(encoding="utf-8"))
    assert key not in str(saved)
    assert "KEY_STORE_FILE" in saved["_comment"]
    assert "MASTER_KEY_FILE" in saved["_comment"]
    assert "DEEPSEEK_KEY_FILE_SECRET" in saved["_comment"]
    assert "一起分享" in saved["_comment"]


def test_key_storage_custom_paths_and_secret_precedence(monkeypatch):
    temp_home = api_key_store.store_file_path().parent
    cipher_location = temp_home / "ciphertext" / "key.json"
    master_location = temp_home / "separate" / "master.key"
    monkeypatch.setenv("KEY_STORE_FILE", str(cipher_location))
    monkeypatch.setenv("MASTER_KEY_FILE", str(master_location))
    monkeypatch.setenv("DEEPSEEK_KEY_FILE_SECRET", "test-priority-secret")

    key = "sk-test-custom-location-0123456789"
    assert ApiKeyStore().set_key(key)
    assert cipher_location.is_file()
    assert not master_location.exists()
    assert ApiKeyStore().get_effective_key() == key

    monkeypatch.delenv("DEEPSEEK_KEY_FILE_SECRET")
    assert ApiKeyStore().set_key(key)
    assert master_location.is_file()
    assert ApiKeyStore().get_effective_key() == key
