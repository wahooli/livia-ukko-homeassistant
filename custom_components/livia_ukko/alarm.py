"""Decides when to raise the target temperature alarm."""

from enum import Enum, auto

MIN_TARGET = 0
MAX_TARGET = 300

# How far below the target a silenced alarm is armed again. Readings jitter by some
# tenths of a degree, and the dock rounds the target to whole degrees Fahrenheit.
REARM_MARGIN = 1.0


class AlarmEvent(Enum):
    """What a reading changed."""

    # The target was reached
    TARGET_REACHED = auto()
    # Silenced for the repeat interval, and the temperature is still at the target
    REPEATED = auto()
    # The temperature dropped below the target after the alarm was silenced
    REARMED = auto()


class _State(Enum):
    ARMED = auto()
    ACTIVE = auto()
    SILENCED = auto()


class CookAlarm:
    """The state of the alarm.

    An alarm stays active until it is silenced, even if the temperature drops again.
    A silenced alarm is armed again once the temperature drops clearly below the
    target.

    Temperatures are in degrees Celsius, and times in seconds of any monotonic clock.
    """

    def __init__(self) -> None:
        """Create a disabled alarm."""
        self.target: float | None = None
        self._repeat_interval = 0.0
        self._state = _State.ARMED
        self._silenced_at = 0.0

    @property
    def enabled(self) -> bool:
        """Whether there is a target."""
        return self.target is not None

    @property
    def armed(self) -> bool:
        """Whether the alarm is waiting for the target to be reached."""
        return self.enabled and self._state is _State.ARMED

    @property
    def active(self) -> bool:
        """Whether the alarm was raised, and not silenced yet."""
        return self.enabled and self._state is _State.ACTIVE

    @property
    def silenced(self) -> bool:
        """Whether the alarm was silenced, and is not armed again yet."""
        return self.enabled and self._state is _State.SILENCED

    def configure(self, target: float | None, repeat_interval: float) -> bool:
        """Set the target, or None to disable the alarm.

        The repeat interval is how long a silenced alarm stays silent at the target,
        0 for no limit. Returns whether the target changed, which arms it again.
        """
        self._repeat_interval = repeat_interval
        if target == self.target:
            return False
        self.target = target
        self._state = _State.ARMED
        return True

    def silence(self, now: float) -> bool:
        """Silence the alarm. Returns False if it was not active."""
        if not self.active:
            return False
        self._state = _State.SILENCED
        self._silenced_at = now
        return True

    def on_temperature(
        self, temperature: float | None, now: float
    ) -> AlarmEvent | None:
        """Handle a reading of the internal temperature."""
        if self.target is None or temperature is None:
            return None
        if self._state is _State.ARMED and temperature >= self.target:
            self._state = _State.ACTIVE
            return AlarmEvent.TARGET_REACHED
        if self._state is _State.SILENCED:
            if temperature < self.target - REARM_MARGIN:
                self._state = _State.ARMED
                return AlarmEvent.REARMED
            if (
                temperature >= self.target
                and self._repeat_interval > 0
                and now - self._silenced_at >= self._repeat_interval
            ):
                self._state = _State.ACTIVE
                return AlarmEvent.REPEATED
        return None
