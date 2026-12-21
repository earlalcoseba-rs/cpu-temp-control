"""Portable temperature policy. All times in monotonic seconds."""
from dataclasses import dataclass


@dataclass
class Policy:
    target: int
    reduced: bool = False
    since: float | None = None
    last: float | None = None

    def __post_init__(self):
        if not 50 <= self.target <= 90:
            raise ValueError("Choose a target between 50 and 90 °C")

    def update(self, now, temp):
        if temp is None or not 0 < temp <= 125:
            self.since = self.last = None
            self.reduced = False
            return False
        if self.last is None or not 0 < now - self.last <= 8:
            self.since = None
        self.last = now
        trigger = temp <= self.target - 5 if self.reduced else temp >= self.target
        if not trigger:
            self.since = None
        elif self.since is None:
            self.since = now
        elif now - self.since >= (60 if self.reduced else 20):
            self.reduced = not self.reduced
            self.since = None
        return self.reduced
