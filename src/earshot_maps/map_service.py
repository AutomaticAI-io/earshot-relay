"""Transport-independent sound-map control over one installation's revision store.

A caller must supply a fail-closed access policy. No transport should bypass it.
This module does not start a service or enable any delivery path.
"""
from __future__ import annotations

import json

from earshot_notify.errors import ContractError
from earshot_notify.store import Corrupt, Refused, UnknownOutcome


class AccessDenied(Exception):
    """The credential cannot perform the requested operation in this scope."""


_OPERATIONS = {
    "propose": {"base_revision", "changes_json", "author", "reason"},
    "approve": {"base_revision", "proposal_revision", "approved_change_ids", "author", "reason"},
    "reject": {"proposal_revision", "author", "reason"},
    "undo": {"base_revision", "restores_revision", "author", "reason"},
}


class MapService:
    def __init__(self, installation, map_name, store, authorize):
        if not isinstance(installation, str) or not installation or store.installation != installation:
            raise ValueError("installation mismatch")
        if not isinstance(map_name, str) or not map_name or not callable(authorize):
            raise ValueError("map identity and access policy required")
        self.installation = installation
        self.map_name = map_name
        self.store = store
        self.authorize = authorize

    def _scope(self, credential, installation, map_name, operation):
        # Never expose whether another scope exists or attempt to open its store.
        if (installation != self.installation or map_name != self.map_name
                or self.authorize(credential, installation, map_name, operation) is not True):
            raise AccessDenied("request not permitted")
        return {"installation": installation, "map": map_name}

    def active(self, credential, installation, map_name):
        result = self._scope(credential, installation, map_name, "active")
        result["revision"] = json.loads(self.store.active())
        return result

    def history(self, credential, installation, map_name):
        result = self._scope(credential, installation, map_name, "history")
        revisions, active = self.store.history()
        result.update(revisions=[json.loads(r) for r in revisions], active_revision=active)
        return result

    def reconcile(self, credential, installation, map_name, submission_id):
        result = self._scope(credential, installation, map_name, "reconcile")
        result.update(submission_id=submission_id)
        try:
            result.update(self.store.reconcile(submission_id))
        except Corrupt:
            raise
        except (UnknownOutcome, OSError):
            result["status"] = "unknown"
        return result

    def _not_executed(self, credential, result, submission_id, detail):
        """This request was not executed; report the ID's own evidence, never contradict it.

        `refused` is returned only when no receipt holds the ID. A reused ID
        reports its durable receipt, or `unknown` while pending/unavailable.
        Receipt evidence needs the separate reconcile permission; without it the
        answer is `unknown`, which neither contradicts nor discloses a receipt.
        The receipt belongs to the original submission, so this request's
        operation is reported separately as `request_operation`.
        """
        operation = result.pop("operation", None)
        result["request_operation"] = operation
        if self.authorize(credential, self.installation, self.map_name, "reconcile") is not True:
            return {**result, "status": "unknown", "request_error": detail}
        try:
            if not self.store.known(submission_id):
                return {**result, "status": "refused", "detail": detail}
            receipt = self.store.reconcile(submission_id)
        except Corrupt:
            raise
        except (ContractError, ValueError, TypeError):
            return {**result, "status": "refused", "detail": detail}
        except (UnknownOutcome, OSError):
            return {**result, "status": "unknown", "request_error": detail}
        return {**result, **receipt, "request_error": detail}

    def submit(self, credential, installation, map_name, submission_id, operation, intent, proof=None):
        result = self._scope(credential, installation, map_name, operation)
        result.update(submission_id=submission_id, operation=operation)
        if (operation not in _OPERATIONS or not isinstance(intent, dict)
                or set(intent) != _OPERATIONS[operation]):
            return self._not_executed(credential, result, submission_id, "invalid_intent")
        try:
            encoded = json.dumps({"operation": operation, **intent}, ensure_ascii=False,
                                 separators=(",", ":"), allow_nan=False)
            self.store.reserve(submission_id, encoded)
        except (Refused, ContractError, ValueError, TypeError) as exc:
            # Nothing was reserved by this request; a reused ID may already
            # have committed or still have a writer.
            return self._not_executed(credential, result, submission_id, str(exc) or "invalid_intent")
        except (UnknownOutcome, OSError):
            return {**result, "status": "unknown"}
        try:
            if operation == "propose":
                revision = self.store.propose(submission_id, intent["base_revision"], intent["changes_json"],
                                              intent["author"], intent["reason"])
            elif operation == "approve":
                revision = self.store.approve(submission_id, intent["base_revision"], intent["proposal_revision"],
                                              intent["approved_change_ids"], intent["author"], intent["reason"], proof)
            elif operation == "reject":
                revision = self.store.reject(submission_id, intent["proposal_revision"], intent["author"], intent["reason"])
            else:
                revision = self.store.undo(submission_id, intent["base_revision"], intent["restores_revision"],
                                           intent["author"], intent["reason"], proof)
            return {**result, "status": "applied", "revision": revision}
        except Refused:
            # Only the durable receipt can prove a refusal belongs to this ID.
            try:
                return {**result, **self.store.reconcile(submission_id)}
            except Corrupt:
                raise
            except (UnknownOutcome, OSError):
                return {**result, "status": "unknown"}
        except (UnknownOutcome, OSError):
            return {**result, "status": "unknown"}
        except Corrupt:
            raise
