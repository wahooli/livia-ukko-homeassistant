"""Tests of the alarm."""

from custom_components.livia_ukko.alarm import AlarmEvent, CookAlarm

MINUTE = 60.0


def _alarm(target: float | None = 50.0, repeat: float = 5 * MINUTE) -> CookAlarm:
    alarm = CookAlarm()
    alarm.configure(target, repeat)
    return alarm


def test_disabled() -> None:
    """Test that nothing happens without a target."""
    alarm = _alarm(None)
    assert alarm.on_temperature(300, 0) is None
    assert not alarm.enabled
    assert not alarm.armed
    assert not alarm.active
    assert not alarm.silence(0)


def test_raised_once() -> None:
    """Test that the alarm stays active until it is silenced."""
    alarm = _alarm()
    assert alarm.on_temperature(49.9, 0) is None
    assert alarm.on_temperature(None, 1) is None
    assert alarm.armed
    assert alarm.on_temperature(50, 2) is AlarmEvent.TARGET_REACHED
    assert alarm.active
    assert alarm.on_temperature(51, 3) is None
    assert alarm.on_temperature(20, 4) is None
    assert alarm.active


def test_jitter_does_not_raise_a_silenced_alarm() -> None:
    """Test readings that vary around the target."""
    alarm = _alarm()
    alarm.on_temperature(50, 0)
    assert alarm.silence(1)
    assert not alarm.silence(1)
    for temperature in (49.9, 50.1, 49.0, 50.0):
        assert alarm.on_temperature(temperature, 2) is None
    assert not alarm.armed
    assert not alarm.active


def test_armed_again_after_cooling() -> None:
    """Test that a silenced alarm is raised again after cooling down."""
    alarm = _alarm()
    alarm.on_temperature(50, 0)
    alarm.silence(1)
    assert alarm.on_temperature(48.9, 2) is AlarmEvent.REARMED
    assert alarm.armed
    assert alarm.on_temperature(50, 3) is AlarmEvent.TARGET_REACHED


def test_repeats_while_at_the_target() -> None:
    """Test the repeat interval, which starts when the alarm is silenced."""
    alarm = _alarm()
    alarm.on_temperature(50, 0)
    alarm.silence(MINUTE)
    assert alarm.on_temperature(51, 5.9 * MINUTE) is None
    # Not while below the target
    assert alarm.on_temperature(49.5, 6 * MINUTE) is None
    assert alarm.on_temperature(50, 7 * MINUTE) is AlarmEvent.REPEATED
    assert alarm.active
    alarm.silence(8 * MINUTE)
    assert alarm.on_temperature(50, 12.9 * MINUTE) is None
    assert alarm.on_temperature(50, 13 * MINUTE) is AlarmEvent.REPEATED


def test_does_not_repeat_without_interval() -> None:
    """Test an interval of 0."""
    alarm = _alarm(repeat=0)
    alarm.on_temperature(50, 0)
    alarm.silence(0)
    assert alarm.on_temperature(50, 1000 * MINUTE) is None


def test_only_a_changed_target_arms_again() -> None:
    """Test changes of the settings while silenced."""
    alarm = _alarm()
    alarm.on_temperature(50, 0)
    alarm.silence(0)
    assert not alarm.configure(50, MINUTE)
    assert not alarm.armed
    assert alarm.on_temperature(50, MINUTE) is AlarmEvent.REPEATED
    assert alarm.configure(60, MINUTE)
    assert alarm.armed
