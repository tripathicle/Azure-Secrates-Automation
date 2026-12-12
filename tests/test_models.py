from src.models import thresholds_to_notify

def test_threshold_15_days():
    assert thresholds_to_notify(15, [], [15,7,2]) == [2,7,15] or thresholds_to_notify(15, [], [15,7,2]) == [15]
    # exact: only 15 fires when days==15 and none notified
    assert 15 in thresholds_to_notify(15, [], [15,7,2])
    assert 7 not in thresholds_to_notify(15, [], [15,7,2])
    assert 2 not in thresholds_to_notify(15, [], [15,7,2])

def test_threshold_7_days():
    fired = thresholds_to_notify(7, [15], [15,7,2])
    assert fired == [7]

def test_threshold_2_days():
    fired = thresholds_to_notify(2, [15,7], [15,7,2])
    assert fired == [2]

def test_missed_run_catchup():
    # job missed 15 and 7; on day 2 notify 2 (and maybe lower) only not already
    fired = thresholds_to_notify(2, [], [15,7,2])
    assert 2 in fired

def test_already_notified_no_duplicate():
    fired = thresholds_to_notify(2, [15,7,2], [15,7,2])
    assert fired == []

def test_days_beyond_window():
    assert thresholds_to_notify(30, [], [15,7,2]) == []