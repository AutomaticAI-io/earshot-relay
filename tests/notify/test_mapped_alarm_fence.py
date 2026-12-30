"""No-effect regression: an alarm-safe flag is not an authority fence."""
from earshot_notify.dispatch import Dispatcher, Target
from test_admission_store import setup


class FlagOnlySeat:
    def __init__(self):
        self.calls = 0

    def prepare(self, action):
        return Target(exclusive=True, public=False, alarm_safe=True)

    def send(self, *args):
        self.calls += 1
        return 'accepted'


class NoCatalogReads:
    def preview(self, sound_id):
        raise AssertionError('refused alarm must not consult the catalog')


def test_alarm_safe_flag_alone_refuses_before_send(tmp_path):
    _, store = setup(tmp_path)
    seat = FlagOnlySeat()
    action = {'sound_id': 'example', 'speech': 'none', 'urgency': 'alarm'}
    assert Dispatcher(store, NoCatalogReads(), seat_adapter=seat).preview(action) == ('failed', 'target_refused')
    assert seat.calls == 0
