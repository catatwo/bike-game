import asyncio
import json
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import appmode
import bikebridge
import ftms


class FakeClient:
    """Stands in for bleak's BleakClient, answering like an FTMS bike.

    refuse: opcode -> how many times to refuse it, and with what result
    (like a bike that refuses control until it's started). silent: never
    answers at all, like some bikes. echo_start: reports "started" before
    answering a start, as the Domyos does."""

    def __init__(self, target_features, refuse=None, silent=False, echo_start=False):
        self.feature = struct.pack("<II", 0x4000, target_features)
        self.is_connected = True
        self.handlers = {}
        self.writes = []
        self.refuse = dict(refuse or {})
        self.silent = silent
        self.echo_start = echo_start

    async def read_gatt_char(self, uuid):
        assert uuid == ftms.FEATURE
        return bytearray(self.feature)

    async def start_notify(self, uuid, callback):
        self.handlers[uuid] = callback

    async def write_gatt_char(self, uuid, data, response=False):
        assert uuid == ftms.CONTROL_POINT
        assert ftms.CONTROL_POINT in self.handlers, "indications not on yet"
        self.writes.append(bytes(data))
        if self.silent:
            return
        result = 0x01
        times, code = self.refuse.get(data[0], (0, 0x01))
        if times > 0:
            self.refuse[data[0]] = (times - 1, code)
            result = code
        if self.echo_start and data[0] == ftms.OP_START_OR_RESUME and result == 0x01:
            self.status(ftms.STATUS_STARTED_BY_USER)
        self.handlers[uuid](None, bytearray([0x80, data[0], result]))

    def notify(self, hexdata):
        self.handlers[ftms.INDOOR_BIKE_DATA](None, bytearray.fromhex(hexdata))

    def status(self, code):
        self.handlers[ftms.STATUS](None, bytearray([code]))


async def until(check, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not check():
        if loop.time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.01)


class Ride(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._saved = (bikebridge.MIN_WRITE_GAP, bikebridge.CONTROL_RETRY,
                       bikebridge.ANSWER_WAIT, bikebridge.PEDAL_AGAIN)
        bikebridge.MIN_WRITE_GAP = 0
        bikebridge.CONTROL_RETRY = 0.05
        bikebridge.ANSWER_WAIT = 0.1

    def tearDown(self):
        (bikebridge.MIN_WRITE_GAP, bikebridge.CONTROL_RETRY,
         bikebridge.ANSWER_WAIT, bikebridge.PEDAL_AGAIN) = self._saved

    async def start(self, target_features, **fake):
        self.link = bikebridge.Link()
        self.sent = []
        self.link.send = lambda **msg: self.sent.append(msg)
        self.state = {}
        self.client = FakeClient(target_features, **fake)
        self.task = asyncio.create_task(
            bikebridge.ride(self.client, self.link, self.state))
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        self.client.is_connected = False
        await asyncio.wait_for(self.task, 3)

    async def test_takes_control_then_starts_then_rides_the_hill(self):
        await self.start(1 << 13)
        self.link.datagram_received(b'{"grade": 5.5}', None)
        await until(lambda: len(self.client.writes) >= 3)
        self.assertEqual(self.client.writes[0], ftms.request_control())
        self.assertEqual(self.client.writes[1], ftms.start_or_resume())
        self.assertEqual(self.client.writes[-1], ftms.set_simulation(5.5))
        self.assertTrue(self.state["simulation"])
        self.assertFalse(self.state["erg"])

    async def test_readings_are_merged_across_split_notifications(self):
        await self.start(1 << 13)
        await until(lambda: len(self.client.writes) >= 2)
        self.client.notify("4400f609aa00c800")   # speed, cadence, power
        self.client.notify("41002c01")           # power only, "more data"
        self.assertEqual(self.sent[-1], {"type": "ride", "power": 300,
                                         "cadence": 85, "speed": 25.5})

    async def test_grade_is_not_sent_to_a_bike_that_cannot_ride_hills(self):
        await self.start(1 << 3)
        self.link.datagram_received(b'{"grade": 4}', None)
        await asyncio.sleep(0.1)
        self.assertEqual(len(self.client.writes), 2)
        self.link.datagram_received(b'{"power": 220}', None)
        await until(lambda: len(self.client.writes) == 3)
        self.assertEqual(self.client.writes[-1], ftms.set_target_power(220))
        self.assertTrue(self.state["erg"])

    async def test_keeps_asking_until_a_just_switched_on_bike_agrees(self):
        # Straight after power-on the bike refuses control, then refuses to
        # start: the bridge asks again until it agrees, then sends the hill.
        await self.start(1 << 13, refuse={
            ftms.OP_REQUEST_CONTROL: (2, 0x05),   # control not permitted
            ftms.OP_START_OR_RESUME: (1, 0x04),   # operation failed
        })
        self.link.datagram_received(b'{"grade": 3}', None)
        await until(lambda: self.client.writes[-1:] == [ftms.set_simulation(3)])
        control = ftms.request_control()
        go = ftms.start_or_resume()
        self.assertEqual(self.client.writes[:6], [control, control, control, go,
                                                  control, go])
        self.assertTrue(self.state["controlled"])

    async def test_no_commands_until_the_bike_agrees(self):
        await self.start(1 << 13, refuse={ftms.OP_REQUEST_CONTROL: (1000, 0x05)})
        self.link.datagram_received(b'{"grade": 3}', None)
        await asyncio.sleep(0.3)
        self.assertGreater(len(self.client.writes), 2)
        self.assertEqual(set(self.client.writes), {ftms.request_control()})
        self.assertFalse(self.state["controlled"])

    async def test_takes_control_again_when_the_bike_loses_it(self):
        await self.start(1 << 13)
        self.link.datagram_received(b'{"grade": 2}', None)
        await until(lambda: self.client.writes[-1:] == [ftms.set_simulation(2)])
        before = len(self.client.writes)
        for code in (ftms.STATUS_CONTROL_LOST, ftms.STATUS_RESET,
                     ftms.STATUS_STOPPED_BY_USER):
            self.client.status(code)
            await until(lambda: len(self.client.writes) >= before + 3)
            self.assertEqual(self.client.writes[before:before + 3], [
                ftms.request_control(), ftms.start_or_resume(), ftms.set_simulation(2)])
            self.assertTrue(self.state["controlled"])
            self.assertGreater(len(self.client.writes), before)
            before = len(self.client.writes)

    async def test_play_on_the_bike_is_answered_at_once(self):
        await self.start(1 << 13, refuse={ftms.OP_REQUEST_CONTROL: (1, 0x05)})
        bikebridge.CONTROL_RETRY = 60  # would wait a minute, but play is pressed
        await until(lambda: len(self.client.writes) == 1)
        self.client.status(ftms.STATUS_STARTED_BY_USER)
        await until(lambda: self.state.get("controlled"), timeout=1.0)

    async def test_the_bikes_report_of_our_own_start_is_not_play_pressed(self):
        # The Domyos reports "started" before it answers our start: that's
        # our start, not play pressed, so control isn't asked for twice.
        await self.start(1 << 13, echo_start=True)
        self.link.datagram_received(b'{"grade": 2}', None)
        await until(lambda: self.client.writes[-1:] == [ftms.set_simulation(2)])
        await asyncio.sleep(0.1)
        self.assertEqual(self.client.writes, [ftms.request_control(),
                                              ftms.start_or_resume(), ftms.set_simulation(2)])

    async def test_starting_to_pedal_asks_the_bike_to_start_again(self):
        bikebridge.PEDAL_AGAIN = 0.05
        await self.start(1 << 13)
        await until(lambda: self.state.get("controlled"))
        await asyncio.sleep(0.1)
        control, go = ftms.request_control(), ftms.start_or_resume()
        asks = lambda: [w for w in self.client.writes if w in (control, go)]  # noqa: E731
        self.client.notify("4400f609aa00c800")  # pedalling, after standing still
        await until(lambda: len(asks()) >= 4)
        self.assertEqual(asks(), [control, go, control, go])
        for _ in range(3):  # pedalling on, and a pause shorter than PEDAL_AGAIN
            self.client.notify("4400f609aa00c800")
        self.client.notify("4400f6090000c800")
        self.client.notify("4400f609aa00c800")
        await asyncio.sleep(0.1)
        self.assertEqual(self.client.writes.count(go), 2, "asked once")

    async def test_pedalling_straight_away_is_asked_once(self):
        await self.start(1 << 13)
        await until(lambda: self.state.get("controlled"))
        self.client.notify("4400f609aa00c800")
        await asyncio.sleep(0.1)
        self.assertEqual(self.client.writes.count(ftms.start_or_resume()), 1)

    async def test_the_bikes_resistance_level_is_logged_when_it_changes(self):
        await self.start(1 << 13)
        await until(lambda: self.state.get("controlled"))
        with self.assertLogs("bikebridge", "INFO") as logs:
            for level in (7, 7, 9):  # speed, cadence, resistance, power
                self.client.notify("6400f609aa00" + struct.pack("<h", level).hex() + "c800")
        self.assertEqual([r.getMessage() for r in logs.records],
                         ["bike's resistance level: 7", "bike's resistance level: 9"])

    async def test_a_refused_command_retakes_control(self):
        await self.start(1 << 3)
        await until(lambda: self.state.get("controlled"))
        self.client.refuse[ftms.OP_SET_TARGET_POWER] = (1, 0x05)
        before = len(self.client.writes)
        self.link.datagram_received(b'{"power": 180}', None)
        await until(lambda: len(self.client.writes) >= before + 4)
        self.assertEqual(self.client.writes[before:before + 4], [
            ftms.set_target_power(180), ftms.request_control(),
            ftms.start_or_resume(), ftms.set_target_power(180)])

    async def test_a_bike_that_never_answers_still_gets_commands(self):
        await self.start(1 << 13, silent=True)
        self.link.datagram_received(b'{"grade": 4}', None)
        await until(lambda: self.client.writes[-1:] == [ftms.set_simulation(4)])
        self.assertEqual(self.client.writes[:2], [ftms.request_control(),
                                                  ftms.start_or_resume()])

    async def test_returns_when_the_bike_disconnects(self):
        await self.start(1 << 13)
        await until(lambda: len(self.client.writes) >= 2)
        self.client.is_connected = False
        await asyncio.wait_for(self.task, 2)


def reading(level, rpm=85):
    """Speed, cadence, resistance level and power, as the Domyos sends them."""
    return "6400f609" + struct.pack("<HhH", rpm * 2, level, 20).hex()


class WhichMode(unittest.TestCase):
    """appmode's judgement, on what a real Challenge Bike reported."""

    def look(self, *readings, settle=0.0):
        look = appmode.Look(0.0, settle)
        for i, (level, rpm) in enumerate(readings):
            look.reading(i + 0.5, level, rpm)
        return look.app_controlled

    def test_starting_to_pedal_in_its_own_mode(self):  # 2026-12-23, before play
        self.assertIs(self.look((5, 18), (1, 48), (2, 75), (2, 79)), False)

    def test_starting_to_pedal_after_play(self):  # 2026-11-22
        self.assertIs(self.look((11, 30), (6, 60), (7, 80)), True)

    def test_barely_turning_says_nothing(self):
        self.assertIsNone(self.look((1, 20), (1, 30), (1, 0)))

    def test_one_reading_is_not_enough(self):
        self.assertIsNone(self.look((1, 80), (11, 80)))

    def test_the_level_gets_time_to_follow(self):
        self.assertIs(self.look((1, 80), (1, 80), (10, 80), (11, 80), settle=2.0), True)


class WhatToTry(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state/app-mode.json"

    def app(self, bike="Domyos-Biking-1234"):
        app = appmode.AppMode(self.file)
        app.connected(bike)
        return app

    def test_only_these_bikes(self):
        self.assertEqual(self.app().to_try(), list(appmode.SEQUENCES))
        for name in ("KICKR 1234", "Domyos-Bike-1234", None):
            self.assertEqual(self.app(name).to_try(), [], name)

    def test_the_one_that_worked_comes_first_next_time(self):
        self.app().result("pause, then start", True)
        self.assertEqual(self.app().to_try()[0], "pause, then start")

    def test_until_it_fails(self):
        self.app().result("pause, then start", True)
        self.app().result("pause, then start", False)
        self.assertEqual(self.app().to_try()[-1], "pause, then start")

    def test_it_gives_up_on_those_that_keep_failing(self):
        for _ in range(appmode.GIVE_UP):
            for name in appmode.SEQUENCES:
                self.assertIn(name, self.app().to_try())
                self.app().result(name, False)
        self.assertEqual(self.app().to_try(), [])

    def test_a_broken_state_file_is_no_trouble(self):
        self.file.parent.mkdir()
        for text in ("", "[]", '{"works": "magic", "failed": null}', '{"failed": 2}'):
            self.file.write_text(text)
            self.assertEqual(self.app().to_try(), list(appmode.SEQUENCES), text)


class IntoAppMode(unittest.IsolatedAsyncioTestCase):
    """The whole way, with a bike that only one sequence switches."""

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        steps = {name: [0.01 if isinstance(s, float) else s for s in seq]
                 for name, seq in appmode.SEQUENCES.items()}
        for where, what, value in (
                (appmode, "SETTLE", 0.02), (appmode, "LOOK", 1.0), (appmode, "SEQUENCES", steps),
                (bikebridge, "MIN_WRITE_GAP", 0), (bikebridge, "PEDAL_AGAIN", 0.05)):
            self.enterContext(mock.patch.object(where, what, value))
        self.app = appmode.AppMode(folder / "app-mode.json")
        self.app.connected("Domyos-Biking-1234")

    async def stop(self):
        self.client.is_connected = False
        for task in (self.task, self.rider):
            await asyncio.wait_for(task, 3)

    async def ride(self, switched, target=b'{"grade": 4.0}'):
        """Connects, stands still, then pedals. switched: what of the
        commands so far puts the bike in its app-controlled mode."""
        self.link = bikebridge.Link()
        self.link.send = lambda **msg: None
        self.state = {}
        self.switching = []
        self.rpm = 0
        self.client = client = FakeClient(1 << 13 | 1 << 3, echo_start=True)
        write = client.write_gatt_char

        async def as_the_domyos(uuid, data, response=False):
            if data[0] == ftms.OP_RESET:  # it reports our own reset and stop
                client.status(ftms.STATUS_RESET)
            elif data[0] == ftms.OP_STOP_OR_PAUSE:
                client.status(ftms.STATUS_STOPPED_BY_USER)
            await write(uuid, data, response)

        async def pedal():
            while client.is_connected:
                if ftms.INDOOR_BIKE_DATA in client.handlers:
                    level = (11 if switched(client.writes) else 1) if self.rpm else 0
                    client.notify(reading(level, self.rpm))
                    self.switching.append(self.state.get("switching", False))
                await asyncio.sleep(0.005)
        client.write_gatt_char = as_the_domyos
        self.task = asyncio.create_task(bikebridge.ride(client, self.link, self.state, self.app))
        self.rider = asyncio.create_task(pedal())
        self.addAsyncCleanup(self.stop)
        self.link.datagram_received(target, None)
        await until(lambda: len(client.writes) == 3)
        await asyncio.sleep(0.1)
        self.assertEqual(len(client.writes), 3, "nothing is tried while nobody pedals")
        self.assertFalse(any(self.switching))
        self.rpm = 80
        await until(lambda: any(self.switching) and not self.switching[-1])
        await asyncio.sleep(0.1)
        return client.writes[3:]

    control, go = ftms.request_control(), ftms.start_or_resume()
    flat, hill = ftms.set_simulation(0), ftms.set_simulation(4)

    async def test_it_tries_until_the_bike_is_in_it_then_rides_the_hill(self):
        writes = await self.ride(lambda w: ftms.reset() in w and w[-1] != ftms.reset())
        self.assertEqual(writes, [
            self.flat, self.control, ftms.stop(), self.control, self.go,
            self.flat, ftms.reset(), self.control, self.go,
            self.flat, self.hill])
        self.assertEqual(self.app.works, "reset, then start")
        self.assertTrue(self.state["controlled"])

    async def test_a_bike_already_in_it_is_left_alone(self):
        # They pressed play before they started pedalling.
        self.assertEqual(await self.ride(lambda w: True), [self.flat, self.hill])
        self.assertIsNone(self.app.works)

    async def test_when_nothing_works_the_ride_goes_on(self):
        writes = await self.ride(lambda w: False, b'{"power": 150}')
        self.assertEqual(writes[-3:], [self.control, self.go, ftms.set_target_power(150)])
        self.assertEqual(self.app.failed, dict.fromkeys(appmode.SEQUENCES, 1))
        self.assertTrue(self.state["controlled"])

    async def test_stopping_halfway_counts_against_nothing(self):
        def stops(writes):
            if ftms.stop() in writes:
                self.rpm = 0
            return False
        writes = await self.ride(stops)
        self.assertNotIn(ftms.reset(), writes)
        self.assertEqual(self.app.failed, {})
        self.assertEqual(writes[-1], self.hill)


class LongerTimeout(unittest.IsolatedAsyncioTestCase):
    def test_the_command_the_bike_accepted(self):  # captured 2026-12-23
        self.assertEqual(bikebridge.connection_update(3585, 3.0).hex(),
                         "0113200e010e0c00260000002c0100000000")

    def test_finds_the_bike_among_the_connections(self):
        def one(handle, address):
            return struct.pack("<H6sBBHI", handle, bytes.fromhex(address)[::-1], 0x80, 1, 1, 0)
        found = (struct.pack("<HH", 0, 2) + one(7, "112233445566")
                 + one(3585, "AABBCCDDEEFF") + bytes(16 * 8))
        self.assertEqual(bikebridge.handle_of(found, "aa:bb:cc:dd:ee:ff"), 3585)
        self.assertIsNone(bikebridge.handle_of(found, "AA:BB:CC:DD:EE:00"))

    async def test_it_is_set_again_in_case_the_bike_asks_for_its_own(self):
        asked = []
        with mock.patch.object(bikebridge, "LINK_TIMEOUT_AT", (0, 0.01, 0.02)), \
                mock.patch.object(bikebridge, "longer_timeout",
                                  lambda address: asked.append(address) or True):
            await bikebridge.keep_timeout_long("AA:BB")
        self.assertEqual(asked, ["AA:BB"] * 3)

    async def test_not_being_allowed_is_no_trouble(self):
        for problem in (PermissionError("no"), AttributeError("AF_BLUETOOTH")):
            with mock.patch.object(bikebridge, "longer_timeout", side_effect=problem) as asked:
                await bikebridge.keep_timeout_long("AA:BB")
            self.assertEqual(asked.call_count, 1)


class LinkInput(unittest.TestCase):
    def test_ignores_junk_and_only_flags_real_changes(self):
        link = bikebridge.Link()
        for junk in (b"nope", b"[1]", b'{"grade": true}', b'{"grade": "3"}'):
            link.datagram_received(junk, None)
        self.assertEqual(link.target, {"grade": 0.0})
        self.assertFalse(link.changed.is_set())
        link.datagram_received(b'{"grade": 0}', None)
        self.assertFalse(link.changed.is_set())
        link.datagram_received(b'{"grade": 2}', None)
        self.assertTrue(link.changed.is_set())


class NoAdapter(unittest.IsolatedAsyncioTestCase):
    async def test_waits_instead_of_crashing_without_an_adapter(self):
        # With no adapter, BlueZ never starts and every scan fails. The bridge
        # used to crash on the first one and be restarted in a loop.
        scans = []

        class Scanner:
            @staticmethod
            async def find_device_by_filter(filterfunc, timeout):
                scans.append(timeout)
                raise RuntimeError("Failed to activate service 'org.bluez'")

        fake = types.ModuleType("bleak")
        fake.BleakScanner = Scanner
        fake.BleakClient = object
        state = {}
        with mock.patch.dict(sys.modules, {"bleak": fake}), \
                mock.patch.object(bikebridge, "ADAPTER_RETRY", 0.01):
            task = asyncio.create_task(bikebridge.run_bike(bikebridge.Link(), state, None))
            await until(lambda: len(scans) >= 3)
            self.assertFalse(task.done(), "still running")
            task.cancel()
        self.assertEqual(state["state"], "no_adapter")


class Reconnecting(unittest.IsolatedAsyncioTestCase):
    """A bike left connected to the computer's Bluetooth by a bridge that
    ended without disconnecting doesn't advertise, so a search can't find it:
    the bridge lets go of it, and then finds it."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(bikebridge, "STATE_FILE", self.tmp / "bike"))
        self.events = []
        self.stale = False  # BlueZ holds a connection to the bike
        events = self.events
        test = self

        class Device:
            address = "AA:BB"
            name = "Domyos-Biking-1"

        class Client:
            def __init__(self, device, **kwargs):
                self.device = device

            async def __aenter__(self):
                events.append("connect")
                return self

            async def __aexit__(self, *exc):
                events.append("disconnect")

        class Scanner:
            @staticmethod
            async def find_device_by_filter(filterfunc, timeout):
                events.append("scan")
                await asyncio.sleep(0.01)
                return None if test.stale else Device()

        async def let_go_of(address):
            events.append("let go of " + address)
            was, test.stale = test.stale, False
            return was

        self.fake = types.ModuleType("bleak")
        self.fake.BleakClient = Client
        self.fake.BleakScanner = Scanner
        self.let_go_of = let_go_of

    async def run_until(self, check):
        async def ride(client, link, state, app):
            self.events.append("ride")
            await asyncio.sleep(3600)

        with mock.patch.dict(sys.modules, {"bleak": self.fake}), \
                mock.patch.object(bikebridge, "ride", ride), \
                mock.patch.object(bikebridge, "let_go_of", self.let_go_of):
            task = asyncio.create_task(bikebridge.run_bike(bikebridge.Link(), {}, None))
            await until(check)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_a_bike_left_connected_is_let_go_of_and_found(self):
        bikebridge.remember("AA:BB")
        self.stale = True
        await self.run_until(lambda: "ride" in self.events)
        self.assertEqual(self.events[:4], ["scan", "let go of AA:BB", "scan", "connect"])

    async def test_nothing_is_disconnected_for_a_bike_never_seen(self):
        self.stale = True
        await self.run_until(lambda: self.events.count("scan") >= 3)
        self.assertEqual(set(self.events), {"scan"})

    async def test_trouble_with_bluez_doesnt_stop_the_search(self):
        bikebridge.remember("AA:BB")
        self.stale = True

        async def broken(address):
            raise RuntimeError("no system bus")

        self.let_go_of = broken
        await self.run_until(lambda: self.events.count("scan") >= 3)

    async def test_stopping_mid_ride_disconnects_the_bike(self):
        await self.run_until(lambda: "ride" in self.events)
        self.assertEqual(self.events[-1], "disconnect")


class DroppedLinks(unittest.IsolatedAsyncioTestCase):
    """A Bluetooth controller that drops every link within seconds gets
    restarted, once in a while, never while links last."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(bikebridge, "STATE_FILE", self.tmp / "bike"))
        self.enterContext(mock.patch.object(bikebridge, "RECONNECT_GAP", 0.0))
        self.connects = 0
        self.restarts = []
        test = self

        class Device:
            address = "AA:BB"
            name = "Domyos-Biking-1"

        class Client:
            def __init__(self, device, **kwargs):
                pass

            async def __aenter__(self):
                test.connects += 1
                return self

            async def __aexit__(self, *exc):
                pass

        class Scanner:
            @staticmethod
            async def find_device_by_filter(filterfunc, timeout):
                await asyncio.sleep(0.001)
                return Device()

        async def ride(client, link, state, app):
            await asyncio.sleep(0.001)  # the bike drops the link at once

        async def restart(bike):
            test.restarts.append((test.connects, bike))
            return ""

        self.fake = types.ModuleType("bleak")
        self.fake.BleakClient = Client
        self.fake.BleakScanner = Scanner
        self.enterContext(mock.patch.dict(sys.modules, {"bleak": self.fake}))
        self.enterContext(mock.patch.object(bikebridge, "ride", ride))
        self.enterContext(mock.patch.object(bikebridge, "restart_bluetooth", restart))

    async def run_until(self, connects):
        task = asyncio.create_task(bikebridge.run_bike(bikebridge.Link(), {}, None))
        await until(lambda: self.connects >= connects)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_three_quick_drops_restart_bluetooth(self):
        await self.run_until(4)
        self.assertEqual(self.restarts, [(3, "AA:BB")])

    async def test_not_more_often_than_every_few_minutes(self):
        await self.run_until(10)
        self.assertEqual(len(self.restarts), 1)

    async def test_again_once_the_gap_has_passed(self):
        with mock.patch.object(bikebridge, "RESTART_GAP", 0.0):
            await self.run_until(10)
        # (It may connect a few more times before the test sees the tenth.)
        self.assertEqual([n for n, _ in self.restarts][:3], [3, 6, 9])

    async def test_links_that_last_restart_nothing(self):
        with mock.patch.object(bikebridge, "SHORT_LINK", 0.0):
            await self.run_until(10)
        self.assertEqual(self.restarts, [])


class RestartBluetooth(unittest.IsolatedAsyncioTestCase):
    """restart_bluetooth() against a made-up BlueZ on D-Bus."""

    def setUp(self):
        self.calls = []
        self.devices = {
            "/org/bluez/hci0/dev_AA_BB": {"Address": "AA:BB", "Name": "Domyos-Biking-1",
                                          "Connected": False},
            "/org/bluez/hci0/dev_11_22": {"Address": "11:22", "Name": "Headphones",
                                          "Connected": False},
        }
        calls = self.calls
        test = self

        class Variant:
            def __init__(self, signature, value=None):
                self.value = signature if value is None else value

        class Message:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        class Reply:
            def __init__(self, body):
                self.body = body
                self.message_type = "return"

        class Bus:
            def __init__(self, bus_type):
                pass

            async def connect(self):
                return self

            async def call(self, msg):
                if msg.member == "GetManagedObjects":
                    objects = {"/org/bluez/hci0": {"org.bluez.Adapter1": {}}}
                    for path, d in test.devices.items():
                        objects[path] = {"org.bluez.Device1": {
                            k: Variant(v) for k, v in dict(d, Adapter="/org/bluez/hci0").items()}}
                    return Reply([objects])
                calls.append((msg.path, msg.member, msg.body[1], msg.body[2].value))
                return Reply([])

            def disconnect(self):
                pass

        dbus = types.ModuleType("dbus_fast")
        dbus.BusType = types.SimpleNamespace(SYSTEM="system")
        dbus.Message = Message
        dbus.MessageType = types.SimpleNamespace(ERROR="error")
        dbus.Variant = Variant
        aio = types.ModuleType("dbus_fast.aio")
        aio.MessageBus = Bus
        self.enterContext(mock.patch.dict(sys.modules, {"dbus_fast": dbus, "dbus_fast.aio": aio}))
        self.enterContext(mock.patch.object(bikebridge.asyncio, "sleep", mock.AsyncMock()))

    async def test_switches_the_bikes_adapter_off_and_on(self):
        self.assertEqual(await bikebridge.restart_bluetooth("aa:bb"), "")
        self.assertEqual(self.calls, [("/org/bluez/hci0", "Set", "Powered", False),
                                      ("/org/bluez/hci0", "Set", "Powered", True)])

    async def test_never_while_something_else_is_connected(self):
        self.devices["/org/bluez/hci0/dev_11_22"]["Connected"] = True
        why = await bikebridge.restart_bluetooth("AA:BB")
        self.assertIn("Headphones", why)
        self.assertEqual(self.calls, [])

    async def test_nothing_for_a_bike_bluez_doesnt_know(self):
        self.assertIn("isn't known", await bikebridge.restart_bluetooth("CC:DD"))
        self.assertEqual(self.calls, [])


class LetGoOf(unittest.IsolatedAsyncioTestCase):
    """let_go_of() against a made-up BlueZ on D-Bus."""

    def setUp(self):
        self.calls = []
        calls = self.calls
        test = self
        self.connected = True

        class Variant:
            def __init__(self, value):
                self.value = value

        class Message:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        class Reply:
            def __init__(self, body, error=False):
                self.body = body
                self.message_type = "error" if error else "return"

        class Bus:
            def __init__(self, bus_type):
                pass

            async def connect(self):
                return self

            async def call(self, msg):
                calls.append((msg.path, msg.member))
                if msg.member == "GetManagedObjects":
                    return Reply([{
                        "/org/bluez/hci0": {"org.bluez.Adapter1": {}},
                        "/org/bluez/hci0/dev_11_22": {"org.bluez.Device1": {
                            "Address": Variant("11:22"), "Connected": Variant(True)}},
                        "/org/bluez/hci0/dev_AA_BB": {"org.bluez.Device1": {
                            "Address": Variant("AA:BB"),
                            "Connected": Variant(test.connected)}},
                    }])
                return Reply([])

            def disconnect(self):
                calls.append("closed")

        dbus = types.ModuleType("dbus_fast")
        dbus.BusType = types.SimpleNamespace(SYSTEM="system")
        dbus.Message = Message
        dbus.MessageType = types.SimpleNamespace(ERROR="error")
        aio = types.ModuleType("dbus_fast.aio")
        aio.MessageBus = Bus
        self.enterContext(mock.patch.dict(sys.modules, {"dbus_fast": dbus, "dbus_fast.aio": aio}))

    async def test_disconnects_that_bike_only(self):
        self.assertTrue(await bikebridge.let_go_of("aa:bb"))
        self.assertEqual(self.calls, [("/", "GetManagedObjects"),
                                      ("/org/bluez/hci0/dev_AA_BB", "Disconnect"), "closed"])

    async def test_leaves_a_bike_that_isnt_connected(self):
        self.connected = False
        self.assertFalse(await bikebridge.let_go_of("AA:BB"))
        self.assertEqual(self.calls, [("/", "GetManagedObjects"), "closed"])


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeModeOverUdp(unittest.IsolatedAsyncioTestCase):
    async def test_game_sees_a_rider_who_works_harder_uphill(self):
        game = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        game.bind(("127.0.0.1", 0))
        game.setblocking(False)
        self.addCleanup(game.close)
        bridge_port = free_port()
        args = bikebridge.parse_args([
            "--fake", "--fake-watts", "200",
            "--game-port", str(game.getsockname()[1]),
            "--bridge-port", str(bridge_port)])
        task = asyncio.create_task(bikebridge.main(args))
        await asyncio.sleep(0.1)
        game.sendto(b'{"grade": 10}', ("127.0.0.1", bridge_port))

        loop = asyncio.get_running_loop()
        messages = []
        end = loop.time() + 2.2
        while loop.time() < end:
            try:
                messages.append(json.loads(await asyncio.wait_for(
                    loop.sock_recv(game, 4096), end - loop.time())))
            except TimeoutError:
                break
        task.cancel()

        status = [m for m in messages if m["type"] == "status"]
        rides = [m for m in messages if m["type"] == "ride"][2:]
        self.assertTrue(status)
        self.assertEqual(status[-1]["state"], "connected")
        self.assertGreater(len(rides), 4)
        self.assertGreater(sum(m["power"] for m in rides) / len(rides), 300)


class Stopping(unittest.TestCase):
    def test_sigterm_ends_it_cleanly(self):
        # Docker stops it with SIGTERM, and it runs as process 1 there, which
        # the kernel sends no signal it has no handler for.
        proc = subprocess.Popen(
            [sys.executable, str(Path(bikebridge.__file__)), "--fake",
             "--game-port", str(free_port()), "--bridge-port", str(free_port())],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1.0)
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, out)
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
