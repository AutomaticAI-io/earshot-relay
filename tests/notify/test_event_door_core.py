"""Bounded unit checks for the unfinished event-door core, not HTTP proof."""
import json
import unittest

from earshot_notify.admission import AdmissionError
from earshot_notify.event_door import MEDIA_TYPE, admit_event, check_media


class Store:
    def __init__(self, result=None, error=None):
        self.result = result if result is not None else {"status": "admitted"}
        self.error = error
        self.calls = []

    def admit(self, body, **kwargs):
        self.calls.append((body, kwargs))
        if self.error:
            raise AdmissionError(self.error)
        return self.result


def event():
    return json.dumps({
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "source": "urn:example:source",
        "type": "example.test",
        "time": "2026-12-23T12:00:00Z",
        "subject": "fixture",
        "correlationid": "550e8400-e29b-41d4-a716-446655440001",
        "data": {"message": "private fixture content"},
    }, indent=2).encode()


class EventDoorTests(unittest.TestCase):
    def test_media_is_exact_and_unparameterized(self):
        self.assertIsNone(check_media([MEDIA_TYPE]))
        for values in ([], [MEDIA_TYPE, MEDIA_TYPE], [MEDIA_TYPE + ";version=2"], ["application/json"]):
            self.assertEqual(check_media(values).code, "unsupported")

    def test_authorization_fails_closed_before_mutation(self):
        store = Store()
        self.assertEqual(admit_event(event(), None, lambda *_: True, store).status, 401)
        self.assertEqual(admit_event(event(), object(), lambda *_: False, store).status, 403)
        def unavailable(*_):
            raise RuntimeError("private fixture content")
        self.assertEqual(admit_event(event(), object(), unavailable, store).status, 503)
        self.assertEqual(store.calls, [])

    def test_original_bytes_reach_admission_after_source_check(self):
        raw = event()
        store = Store()
        observed = []
        result = admit_event(raw, "principal", lambda p, s: observed.append((p, s)) or True, store)
        self.assertEqual((result.status, result.code), (202, "admitted"))
        self.assertEqual(observed, [("principal", "urn:example:source")])
        self.assertIs(store.calls[0][0], raw)
        self.assertEqual(store.calls[0][1], {"kind": "raw", "provenance": "http"})

    def test_invalid_and_failed_admissions_do_not_echo_content(self):
        store = Store()
        for raw in (b"\xff", b'{"a":1,"a":2}', event() + b" " * 65537):
            result = admit_event(raw, "principal", lambda *_: True, store)
            self.assertIn(result.code, ("invalid", "too_large"))
            self.assertNotIn("private fixture content", repr(result))
        self.assertEqual(store.calls, [])
        for error, expected in (("conflict", "conflict"), ("backpressure", "backpressure"),
                                ("store_corrupt", "temporarily_unavailable")):
            result = admit_event(event(), "principal", lambda *_: True, Store(error=error))
            self.assertEqual(result.code, expected)
            self.assertNotIn("private fixture content", repr(result))

    def test_retry_is_admission_not_delivery(self):
        result = admit_event(event(), "principal", lambda *_: True, Store({"status": "retry"}))
        self.assertEqual((result.status, result.code), (202, "retry"))


if __name__ == "__main__":
    unittest.main()
