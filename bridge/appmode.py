"""Getting a Domyos Challenge Bike into its app-controlled mode by itself.

Its console has a mode for being driven by an app ("virtual gear": the app
sets the hill, the knob picks one of 32 gears). It takes our commands without
it, but only goes into it when someone presses play, and says nothing about
it over Bluetooth. The resistance level gives it away, though. Pedalling at
0%, it's 1-2 in the bike's own mode, and 6-12 in this one (by the gear).

So as soon as someone starts pedalling, the bridge puts the road at 0% for a
moment and looks at the level. In the bike's own mode it tries the start-up
sequences in SEQUENCES one at a time, looking again after each. The one that
works is remembered and goes first next time. It has to be this quick: the
first version looked after 7 s on a flat road, by when the rider had pressed
play themselves, so it never tried anything.
"""

import json
import logging
from pathlib import Path

import ftms

BIKES = "domyos-biking"  # what these bikes' Bluetooth names start with
RIDING = 40  # rpm: slower than this says nothing about the mode
OWN_LEVEL = 3  # up to this at 0%, the bike is in its own mode
SETTLE = 1.5  # seconds for the level to follow a command
SAME = 2  # readings in a row (about one a second) that settle it
LOOK = 6.0  # seconds to wait for those before giving up looking
GIVE_UP = 3  # times each sequence may fail before it's not tried again

# Commands, and seconds to wait. Not here, because recordings of someone
# pedalling show they don't do it: control and start (again), and connecting
# again while pedalling.
SEQUENCES = {
    "stop, then start": [ftms.request_control(), ftms.stop(), 1.0,
                         ftms.request_control(), ftms.start_or_resume()],
    "reset, then start": [ftms.reset(), 1.0,
                          ftms.request_control(), ftms.start_or_resume()],
    "pause, then start": [ftms.pause(), 1.0, ftms.start_or_resume()],
    "a wattage first": [ftms.set_target_power(60), 1.0],
    "a level first": [ftms.set_resistance_level(5), 1.0],
}

log = logging.getLogger("bikebridge")


class Look:
    """Watches the readings after a command for which mode the bike is in."""

    def __init__(self, now: float, settle: float):
        self.start = now + settle
        self.end = self.start + LOOK
        self.app_controlled: bool | None = None  # None: can't tell (yet)
        self.row = 0
        self.last: bool | None = None

    def reading(self, now: float, level: int | None, cadence: float | None):
        if level is None or now < self.start or self.app_controlled is not None:
            return
        if (cadence or 0) < RIDING:
            self.row = 0
            return
        app = level > OWN_LEVEL
        self.row = self.row + 1 if app == self.last else 1
        self.last = app
        if self.row >= SAME:
            self.app_controlled = app


class AppMode:
    """Which sequences to try on this bike, and what came of them before."""

    def __init__(self, file: Path):
        self.file = file
        self.on = False
        self.works: str | None = None
        self.failed: dict[str, int] = {}
        try:
            saved = json.loads(file.read_text())
            if saved.get("works") in SEQUENCES:
                self.works = saved["works"]
            self.failed = {name: int(n) for name, n in saved["failed"].items()
                           if name in SEQUENCES}
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass

    def connected(self, bike: str | None):
        self.on = bool(bike) and bike.lower().startswith(BIKES)

    def to_try(self) -> list[str]:
        """The one that worked last time, then those that failed least."""
        if not self.on:
            return []
        left = [s for s in SEQUENCES
                if s == self.works or self.failed.get(s, 0) < GIVE_UP]
        return sorted(left, key=lambda s: (s != self.works, self.failed.get(s, 0)))

    def result(self, name: str, worked: bool):
        if worked:
            self.works = name
            self.failed.pop(name, None)
        else:
            self.failed[name] = self.failed.get(name, 0) + 1
            if self.works == name:
                self.works = None
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(
                {"works": self.works, "failed": self.failed}) + "\n")
        except OSError as exc:
            log.warning("can't remember how the bike's app mode went: %s", exc)
