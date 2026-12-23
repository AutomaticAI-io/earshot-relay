import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from earshot_notify.map_consent import issue, verifier
from earshot_notify.map_service import AccessDenied, MapService
from earshot_notify.store import RevisionStore


def test_service_consent_scope_and_reconciliation(tmp_path):
    key = Ed25519PrivateKey.generate()
    store = RevisionStore.create(tmp_path / "a.db", "install-a", "bootstrap", "operator", "initial",
                                 verify_consent=verifier(key.public_key(), "main"),
                                 sound_available=lambda installation, sound: True)
    service = MapService("install-a", "main", store,
                         lambda credential, installation, name, op: credential == "fixture-agent")
    change = {"id": "c1", "operation": "put_rule", "target": "build", "value": {
        "id": "build", "match": {"type": "example.event"},
        "action": {"sound_id": "tone", "speech": "none", "urgency": "normal"}}}
    proposal = {"base_revision": 1, "changes_json": json.dumps([change]),
                "author": "agent", "reason": "draft"}
    out = service.submit("fixture-agent", "install-a", "main", "proposal", "propose", proposal)
    assert out["status"] == "applied" and out["revision"] == 2
    assert service.active("fixture-agent", "install-a", "main")["revision"]["revision"] == 1
    approve = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["c1"],
               "author": "agent", "reason": "approved"}
    binding = {"operation": "approve", "submission_id": "approve", "base_revision": 1,
               "proposal_revision": 2, "approved_change_ids": ["c1"]}
    proof = issue(key, "install-a", "main", binding)
    altered = service.submit("fixture-agent", "install-a", "main", "different", "approve", approve, proof)
    assert altered["status"] == "not-applied"
    assert service.active("fixture-agent", "install-a", "main")["revision"]["revision"] == 1
    applied = service.submit("fixture-agent", "install-a", "main", "approve", "approve", approve, proof)
    assert applied["status"] == "applied" and applied["revision"] == 3
    assert service.reconcile("fixture-agent", "install-a", "main", "approve")["revision"] == 3
    assert service.reconcile("fixture-agent", "install-a", "main", "absent")["status"] == "unknown"
    with pytest.raises(AccessDenied):
        service.history("fixture-agent", "install-b", "main")
    with pytest.raises(AccessDenied):
        service.history("bad", "install-a", "main")


def test_store_denies_activation_without_provider(tmp_path):
    key = Ed25519PrivateKey.generate()
    store = RevisionStore.create(tmp_path / "b.db", "install-b", "bootstrap", "operator", "initial",
                                 verify_consent=verifier(key.public_key(), "main"))
    service = MapService("install-b", "main", store, lambda *_: True)
    change = {"id": "c1", "operation": "put_default", "target": "urn:example", "value": {
        "source": "urn:example", "action": {"sound_id": "tone", "speech": "none", "urgency": "normal"}}}
    service.submit("test", "install-b", "main", "p", "propose", {
        "base_revision": 1, "changes_json": json.dumps([change]), "author": "agent", "reason": "draft"})
    binding = {"operation": "approve", "submission_id": "a", "base_revision": 1,
               "proposal_revision": 2, "approved_change_ids": ["c1"]}
    result = service.submit("test", "install-b", "main", "a", "approve", {
        "base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["c1"],
        "author": "agent", "reason": "approved"}, issue(key, "install-b", "main", binding))
    assert result["status"] == "not-applied" and "sound_unavailable" in result["detail"]
    assert json.loads(store.active())["revision"] == 1
