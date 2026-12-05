import numpy as np
import pytest
from cryptography.fernet import Fernet, InvalidToken
from face_research.storage import Store


def vector():
    value=np.zeros(128); value[0]=1; return value


def test_gallery_is_encrypted_reloadable_and_deletable(tmp_path):
    store=Store(tmp_path,"model-v1"); store.enroll("P001",vector(),True)
    assert b"P001" not in (tmp_path/"gallery.enc").read_bytes()
    assert b"P001" not in (tmp_path/"audit.enc.jsonl").read_bytes()
    loaded=Store(tmp_path,"model-v1")
    np.testing.assert_array_equal(loaded.gallery()["P001"],vector())
    loaded.delete("P001")
    assert Store(tmp_path,"model-v1").gallery()=={}


def test_consent_and_duplicate_enrollment(tmp_path):
    store=Store(tmp_path,"model-v1")
    with pytest.raises(ValueError): store.enroll("P001",vector(),False)
    with pytest.raises(ValueError): store.enroll("Real name",vector(),True)
    store.enroll("P001",vector(),True)
    with pytest.raises(ValueError): store.enroll("P001",vector(),True)


def test_wrong_key_missing_key_and_model_change_refused(tmp_path,monkeypatch):
    store=Store(tmp_path,"model-v1"); store.enroll("P001",vector(),True)
    with pytest.raises(ValueError,match="mismatch"): Store(tmp_path,"model-v2")
    monkeypatch.setenv("FACE_RESEARCH_KEY",Fernet.generate_key().decode())
    with pytest.raises(InvalidToken): Store(tmp_path,"model-v1")
    monkeypatch.delenv("FACE_RESEARCH_KEY")
    (tmp_path/"local.key").unlink()
    with pytest.raises(ValueError,match="key missing"): Store(tmp_path,"model-v1")

