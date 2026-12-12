import os, tempfile
from src.state_store import StateStore

def test_ticket_dedup():
    d = tempfile.mkdtemp()
    db = os.path.join(d, "state.db")
    s = StateStore(db)
    assert not s.ticket_raised("uid1")
    s.record_ticket("uid1", "T-1")
    assert s.ticket_raised("uid1")
    assert s.get_ticket_id("uid1") == "T-1"
    # second record must not overwrite
    s.record_ticket("uid1", "T-2")
    assert s.get_ticket_id("uid1") == "T-1"

def test_notification_tracking():
    d = tempfile.mkdtemp()
    db = os.path.join(d, "state.db")
    s = StateStore(db)
    assert s.get_notified("uid1") == []
    s.record_notification("uid1", [15])
    assert s.get_notified("uid1") == [15]
    s.record_notification("uid1", [7])
    assert s.get_notified("uid1") == [7, 15]