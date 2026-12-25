# CLAUDE.md

A cycling game for Bluetooth (FTMS) indoor bikes, first built on 2026-09-28
for a Decathlon Domyos Challenge Bike (2023). README.md has the overview, the
keys, how to run it and troubleshooting. This file is what a future session
needs to not break it.

## Public repo

Published at https://github.com/catatwo/bike-game under the MIT licence
(2026-09-29). Everything committed is public: no names, emails, addresses,
host names or machine details, in files or in commit messages. Commits go
under the `catatwo` GitHub no-reply address (set in this clone's git
config). The history was started afresh when it went public.

## Goals that must stay true

- **Turn on the bike and the screen, and ride.** No phone apps, no fiddling.
  So: the bridge reconnects to the bike by itself; in kiosk mode the computer
  boots into the game; pedalling in the menu starts a free ride (a setting);
  the screen sleeps when nobody rides and wakes when someone pedals.
- 🔴 **"Nobody's riding" means no pedalling and no keys, never "the bike is
  off".** A bike on mains power stays connected for hours, so the old
  connection-based sleep never fired on the maintainer's bike. Mid-ride, stopped
  for `WALK_AWAY` (5 min, paused or not) finishes and saves the ride (or
  drops one under a minute), shows the summary, and the summary sleeps after
  `SLEEP_AFTER`; waking from it goes to the menu. The build tests both with
  `--walk-away` / `--sleep-after`.
- **Keyboard only, no mouse.** Every screen works with arrows, Enter, Esc
  and Left/Right. The cursor is hidden and buttons ignore the mouse.
- **Sound**, through the first USB sound card in kiosk mode.
- **A range of routes and workouts**, beginner 10 minutes up to an hour, plus
  free ride. Cartoon/Tron style; graphics were never meant to be realistic.
- **Runs in Docker.** Keep the world cheap to draw: unshaded materials, few
  draw calls, chunked road.
- 🔴 **Linux only, by the maintainer's decision (2026-09-29).** No Android, iPad,
  Windows or macOS builds, and no F-Droid: an Android build and an iPad
  build were looked into and both dropped. Don't propose ports.
- 🔴 **Generic, so it can be published.** Nothing about one particular
  machine, network or person goes in this repo: no addresses, host names,
  Wi-Fi names, user names or disk images. A machine's own setup (how it's
  installed, deployed, what it's called) lives with that machine's config,
  outside this repo.

## Not built yet

`TODO.md` holds computer riders (bots), with how they'd work. The maintainer
put them off (2026-09-29). Day and night was ruled out.

## The bike

Bluetooth FTMS: Indoor Bike Data, and the Control Point with simulation
(gradient) and target power (ERG). Tested only with the Domyos Challenge Bike
(2023), whose power is estimated from resistance, so it's approximate. Only
one app can hold a bike's Bluetooth connection at a time, so a phone app, or
another computer running this bridge, keeps the bridge from finding it.

## Rules and traps

- 🔴 **`xvfb-run` in a container needs `docker run --init`.** Without it,
  `xvfb-run` is PID 1, never gets Xvfb's ready signal, and hangs forever
  with no output (lost 10 minutes on 2026-09-28).
- 🔴 **Timers about the person run on real time; timers about the ride run
  on game time.** `--time-scale` speeds up rides for tests. The key-idle,
  pedal-to-start and sleep timers once used game time, so at 40x a free ride
  auto-started before the scripted keys arrived. `main.gd` divides by
  `Engine.time_scale` for those.
- 🔴 **Ride samples are interpolated to whole seconds** (`ride.gd`), because
  ghosts depend on them. Taking "the distance now" for every
  second a long frame skipped put the ghost up to a frame's distance ahead.
  `test_samples_are_exact_even_with_long_frames` fails on the old code.
- 🔴 **One world: every ride is a path along the island's roads** (`Island`,
  `scripts/island.gd`). Places and roads are laid out by hand (`PLACES`,
  `ROADS`: via points, rolling hills, walls); routes and free rides in
  `Catalog` are lists of legs (`"road"`, or `"-road"` backwards), each
  starting where the last ended. To add a route, add a path of existing
  roads; to reshape the island, change `PLACES`/`ROADS`. Changing either
  changes route ids' roads, so give a changed route a new id (old bests and
  ghosts would be raced on a different road otherwise). Route ids were all
  replaced when the island came in (2026-09-29).
- 🔴 **Riders follow a smooth curve, never straight pieces between points.**
  `Route.position_at` is a cubic B-spline through the 5 m points: straight
  pieces jolted the rider sideways at every point on a bend (the maintainer saw
  "shakes/wobbles"), and a curve *through* the points (Catmull-Rom) still
  steps its bend at each point. `heading_at` is the curve's own direction.
  `test_riding_is_smooth` measures the sideways pull at 30 km/h along every
  route and free ride, and how fast it changes; keep it. (It was only
  written on 2026-09-29, though this file had named it before. Its first
  run on the plaza version found a 218 m/s² kink where a dead end on "Easy
  roaming" turned the way back on itself.)
- 🔴 **Every place is a roundabout** (`Island.roundabout()`), clockwise as in
  the UK (`CLOCKWISE`), the maintainer's idea after two plaza versions: a
  disc (ridden over as "a big block of black hole") and then a curve from
  every road to every other (a web of crossing lines). Each road stops
  where its curve on to the ring starts (`start`; `road_span`); the curves
  on and off are circle arcs of `RING_TURN` that touch both road and ring
  (`ramp_on`/`ramp_off`), so the ring is only as big as leaves `RING_GAP`
  between one road's curves and the next's (14-22 m, found per place).
  `Island.path()` rides on, round and off (`way_round`), then resamples the
  whole way 5 m apart (a route's distance is its point index); the first
  leg starts where its road leaves the roundabout. Turning back is once
  round, so dead ends need no special routes any more. The world draws it
  in three layers 1 cm apart (ring with a dashed middle, plain surface for
  the ways on and off, then the glowing edges only along the real
  outline), so nothing flickers and no edge line crosses a road's mouth.
  🔴 **Roads that meet a place need about 50° between them** or the ring
  grows to `RING_MAX`; some roads have a via point ~200 m out only to
  spread them (`test_roundabouts_leave_room_between_roads`). A loop road
  isn't smooth through its place; it's two ends at a roundabout, and the
  City Loop runs anticlockwise so a lap turns left there, not most of the
  way round. Meshes must wind clockwise seen from the front, or Godot culls
  them.
- 🔴 **Roaming lays out only the road ahead** (`Route.ROAM_AHEAD`, topped up
  by `keep_ahead()`, called every frame by the ride and the menu's
  backdrop), so a turn can be chosen: `next_turn()` / `choose_turn()` re-lay
  the way beyond the next place only. That's safe because `Island.path()`
  samples exactly every `STEP` m from the start (never stretched to fit),
  so identical legs give identical points; and a turn closes `TURN_CLOSES`
  m before the way round the roundabout (`legs[j].turn_s`), which already
  depends on the choice. `test_choosing_a_turn_keeps_the_road_ridden`.
  The world drops its gates when `route.changes` moves.
- **Segments** (`Island.SEGMENTS`, a stretch of one road one way) are found
  on any way by `Route._find_segments()`; `Ride` times them line to line
  and queues events; bests live in the saved rides (`segments`).
  `ride.segment_best/_kom` are as before the ride (XP), `..._now` include
  this ride's laps (the screen). Power records (`Ride.RECORD_SPANS`) are
  rolling averages over the per-second samples, saved as `powers`; the
  first ride only sets them (no bonus, no banner).
- **Workout targets**: steps are `[s, from, to, rpm]` (rpm 0: none).
  `Ride.smooth_power/_cadence` (a ~2 s average) are what's coloured and
  judged, never a single reading; each block settles for `Workout.SETTLE`
  s first; bands are `POWER_BAND` (10%) and `CADENCE_BAND` (5 rpm). The FTP
  test isn't judged. On an ERG bike the power is held for you, so cadence
  is the part the rider controls. `--demo-rpm` makes the made-up rider
  ignore cadence targets, to see "off target".
- **Free rides** are laps (`"loop"`: legs that end where they start) or
  roaming (`"roam"`: a road at random at each place, never one in `"avoid"`
  or steeper than `"max_grade"`; `Route.avoided()`). Roaming gets a new
  seed every ride (`main._start`); the spec's seed is only for the menu's
  backdrop and the tests. Pedalling in the menu starts `PEDAL_FREE_RIDE`.
- 🔴 **No water, by the maintainer's decision** ("leave the water, make the map
  only land", 2026-09-29): a sea and a lake were built and taken out. The
  land settles to `OUTSIDE` at the baked area's edge, far past the roads.
- **The land is baked once** (`Island.bake()`: road-side flats, a relaxed
  surface through the roads' heights, per-area hills from noise), saved by
  `tools/bake_island.gd` during the image build to `game/world/island.bin`
  (git-ignored) with a fingerprint of every input; a stale or missing file
  is baked at startup instead, with a warning. The land shader raises flat
  tiles from it as a texture. The road is drawn 0.3% nearer the camera so
  it never flickers into the land.
- **Rendering is OpenGL 3.3** (`--rendering-driver opengl3`, Compatibility
  renderer, set by `game/run.sh`). `GAME_RENDERER=vulkan` is the fallback
  (Mobile renderer). The image is x86-64 only.
- **The kiosk container runs cage on the screen directly**: `privileged`,
  `LIBSEAT_BACKEND=noop` (no logind or seatd inside), `WLR_LIBINPUT_NO_DEVICES=1`
  (start without a keyboard), `/run/udev` mounted read-only so libinput can
  find devices. It needs a machine with no desktop running (compose profile
  `kiosk`; `desktop` is the windowed one).
- **144 Hz in kiosk mode**: cage takes the monitor's preferred mode, which
  is often native@60 Hz on a monitor that does 144. `game/kiosk-client.sh`
  runs inside cage and switches each output to its fastest refresh at its
  preferred resolution (`wlr-randr`), then execs godot. `GAME_MODE` forces one.
- 🔴 **Only the menu's Exit button may power the computer off.** In kiosk mode
  it quits with status 10 (`EXIT_STATUS` in `main.gd`), and
  `kiosk-client.sh` powers off through the host's logind only on that status
  with `EXIT_ACTION=poweroff`. Ctrl+Q (0), a crash, or Docker stopping the
  game (a signal) must never power off: a deploy would shut the machine down.
  `tests/kiosk_client_test.sh` runs in the build, and the build presses Exit
  in both modes. Don't `exec godot` in the wrapper again: the status would be
  lost. Machine choices (poweroff or not) go in a `compose.override.yaml`,
  which git ignores.
- 🔴 **The bridge keeps asking the bike for control until it agrees**
  (`bikebridge.ride`: Request Control, then Start or Resume, every
  `CONTROL_RETRY` s), and asks again when the bike's Fitness Machine
  Status says reset, stopped or control lost, or a command is refused with
  "control not permitted". Asking once wasn't enough: switched on together
  with the computer, the bike refused while still starting up and only
  took commands after someone pressed play on it. A bike that never
  answers is treated as agreeing (as before). The game shows "asking it to
  take control" until it does. The tests in `test_bridge.py` fail on the
  old one-shot code. The Domyos reports "started by the user" (status 0x04)
  in reply to our own start, before answering it, so that report counts as
  play pressed only while the bridge isn't itself asking.
  It also asks again (control, then start) when the rider starts pedalling
  after `PEDAL_AGAIN` s still: at power-on the first ask goes out before
  anyone is on the bike. The bridge logs the bike's resistance level
  whenever it changes.
- 🔴 **The Domyos has an app-controlled mode ("virtual gear" on its
  console) that taking control doesn't switch on; pressing play does**
  (`bridge/appmode.py`, 2026-12-23). It says "success" to every command
  either way, even asleep, follows hills either way, and sends nothing when
  play is pressed. Only the console shows it, and the resistance level:
  pedalling at 0% it's 1-2 in its own mode and 6-12 in this one (by the
  gear). When pedalling starts, `into_app_mode()` puts the road at 0%, looks
  at the level (`Look`), and in the bike's own mode tries `SEQUENCES` one at
  a time (~5 s each; the game says "Switching the bike to app control...").
  What works or fails is kept in `app-mode.json` in the bridge's state.
  🔴 It must be this quick: the first version looked after 7 s, by when the
  rider had pressed play, took that for its own mode and tried nothing. For
  the same reason, "it's in it" in the log may be the rider's own press.
  **Which sequence works, if any, isn't known yet**: look for
  "app-controlled mode" in the bridge's log after a ride, then cut the list
  to it. Ruled out with someone pedalling: control and start again, and
  connecting again. The bike refuses resistance levels in tenths (the
  standard) and takes whole ones, 1-32. Its private channels (Nordic UART,
  and 04831523-...) are silent when only listened to. Never write to its
  8ec9... one: that's the firmware updater.
- 🔴 **The bike's connection had a supervision timeout of 0.4 s** (seen with
  `btmon`, 2026-12-23): about 8 missed packets, so a moment's interference
  dropped it mid-ride, at -57 dBm. `longer_timeout()` sets
  `LINK_TIMEOUT` (3 s) over a raw HCI socket, which Docker allows with host
  networking and no extra privileges; BlueZ has no call for it. The bike
  hanging up after ~7 minutes with nobody pedalling is separate, and normal.
- 🔴 **The bridge must disconnect the bike when it stops.** It's process 1 in
  its container, which the kernel sends no signal it has no handler for, so
  `main()` handles SIGTERM (Docker's stop) by cancelling itself, and
  `async with BleakClient` disconnects. Without that, Docker killed it 10 s
  later and BlueZ kept the connection with nothing using it: the bike
  doesn't advertise while connected, so no search found it again (bleak
  searches even when given an address). As a backstop, when a search finds
  nothing and a bike is remembered, `let_go_of()` asks BlueZ over D-Bus
  whether it's still connected and disconnects it. `test_bridge.Stopping`
  fails without the handler.
- 🔴 **A Bluetooth controller can come up from a cold start in a state
  where every link drops within 2-20 s**, whatever is sent over it (seen on
  the maintainer's Intel 7265, 2026-09-29: this morning's bridge, today's,
  and a script that connected and did nothing all dropped alike, at -49
  dBm, with the chip awake and Wi-Fi on 5 GHz). Switching the adapter off
  and on cleared it at once. So after `DROPS_BEFORE_RESTART` connections in
  a row shorter than `SHORT_LINK`, `run_bike` calls `restart_bluetooth()`
  (Adapter1 `Powered` off and on over D-Bus, no root needed), at most every
  `RESTART_GAP`, and never while anything but the bike is connected to that
  adapter (a desktop's headphones or keyboard). Don't blame the bike or the
  bridge's commands for quick drops before trying that.
- **The bridge keeps retrying when there's no Bluetooth adapter** (state
  `no_adapter`, shown in the game) instead of crash-looping on BlueZ's D-Bus
  timeout.
- 🔴 **Each rider's own settings live in `Rider` (`riders/<n>/rider.cfg`),
  what the bike's users share in `Settings` (`settings.cfg`).** Weight, FTP,
  hill feel, colour, camera, last choice, history, bests and ghosts are the
  rider's; volumes, mute, graphics, FPS and pedal-to-start are everyone's.
  Don't put a personal setting back in `Settings`. `History.dir` follows the
  active rider (`main._use_rider`).
- 🔴 **Data from before riders becomes Rider 1's, once**: `Riders.load_all`
  does it only when `riders/` doesn't exist, moving `rides/` (a rename, not a
  copy) and taking the old personal keys from `settings.cfg`, whose next save
  drops them. `test_old_data_becomes_rider_1` covers it; keep it passing.
- **There is always a rider** (`Riders.remove` refuses the last one; an
  empty `riders/` gets "Rider 1"). Folders are numbered, not named, so a
  rename moves nothing. A freed number can be reused: its folder is gone.
- **"Who's riding?" shows only with more than one rider**, when the game
  starts and when it wakes. Pedalling there starts a free ride as the
  highlighted rider (`menu.picker_choice()`); never on the name or delete
  screens (`no_pedal`), where a ride would start mid-typing.
- 🔴 **XP is worked out once, when a ride is saved, and stored in its summary**
  (`xp`, `xp_parts`); a rider's level is the sum over their saved rides, never
  a separate counter, so it can't drift from the history. Effort XP is each
  second's (power / FTP)^2, capped at 1.5x FTP, against the FTP at the time:
  that's what makes it fair between riders (`test_xp_is_fair_across_riders`).
  Rides from before XP are estimated from average power (`Levels.estimate`).
  Changing a constant in `levels.gd` changes only future rides and estimates.
- **Achievements** (`Achievements`, `riders/<n>/achievements.json`) are measured
  from the rider's saved rides, with everyone's rides for King of the Mountain.
  At a save, `main._finish` compares before and after, adds each new award's XP
  to that ride before `History.save`, then remembers it. Remembered awards stay
  earned when another rider later takes a KOM. Existing achievements are
  baselined for every rider at startup, without XP.
- **The FTP test is a workout built for the rider's FTP** (`Workout.ftp_test`,
  id `ftp-test`, not in `Catalog`). It ends when power stays under
  `TEST_GIVE_UP` of the target for `TEST_GIVE_UP_AFTER` s (`main._test_check`,
  on ride time); the answer is 75% of the best 60 s (`Workout.test_result`),
  and the rider chooses whether to use it. Intensity keys are off in it.
  `--demo-max=W` gives the made-up rider a ceiling so the test can be tried.
- **Whose ghost**: `menu.ghost_for(route)` picks, per rider and route, what
  was chosen with Left/Right, else your own best, else the fastest rider's.
  `ride.rival` carries it; the ghost bike, profile marker and minimap wear the
  other rider's colour. Beating another rider's best is `Levels.BEAT_RIVAL`.
- **The minimap is racing-game style** (`MiniMap`), the maintainer's choice
  ("NFS style where it is zoomed in a bit"): `SPAN` m tall round you,
  turned so your heading is up, redrawn every frame (it moves). It draws in
  island metres under `draw_set_transform`, so widths are pixels times
  `1 / scale`; labels, the ghost, north and your arrow are drawn upright
  after resetting it. A whole-island north-up map was tried first and
  called useless. It sits in its own square (`Hud.MAP_SIZE`) at the bottom
  right, as tall as the height profile beside it (the maintainer's layout).
- 🔴 **Save files only through `SafeFile.store`** (written beside the old
  file, then renamed over it, 2026-12-23): a file cut short by switching off
  at the wall lost a rider or their whole history. As a backstop,
  `History.rides()` makes a broken or missing `index.json` again from the
  ride files, and a rider whose `rider.cfg` can't be read is kept as
  "Rider <n>".
- **The ride clock waits for the first pedal stroke** (`Ride.idle` starts at
  `INF`), or every best and ghost would carry the wait. Power records are
  compared in whole watts, as they're saved. A finished ride isn't always
  `completed()`: an FTP test with no answer earns nothing.
- **Settings are saved when you leave the Settings screen (Esc)**, when the
  screen sleeps, and on ride start (last choice) or camera change. A test that changes a setting
  and screenshots before Esc sees nothing on disk; that's expected.
- **Sounds are generated at image build** by `tools/make_sounds.py`; never
  commit WAVs. The music loops are rendered three times and the middle one
  kept, with its start faded in from the next loop's start, so the wrap has
  no click.
- **The Docker build is the test run**: import, `tests/run.gd`, then a few
  seconds each of a route, a workout and a free ride with `--demo`. Any
  `SCRIPT ERROR` fails the build. Keep it that way.
- **Screenshots are how the looks get checked.** `--screenshot=... --after=N`
  plus `--keys=...` drives whole journeys; README → Handy options.
- 🔴 **The rider is smooth shapes, not primitives** (`Loft`, 2026-10-26). The
  first one, built from balls, capsules and cones, each glowing round its
  own outline so every joint showed, the maintainer called "dogshit". The
  upper body is one mesh made once; the legs are one mesh skinned to a
  `Skeleton3D` (thigh, shin and foot bones per leg) that `_update_legs`
  poses from the pedals, so nothing is rebuilt per frame. 🔴 The leg mesh
  needs `skeleton = NodePath("..")` set: Godot's default is none, and the
  legs then stay in the shape they were made in while the cranks turn (it
  shipped that way once). It wears a dark neon suit like the bike's frame
  (the maintainer's choice, after a pink cycling-kit version whose "body
  shape, head and helmet, the flat pink kit" were the worst of it): a V from
  shoulders to waist, a one-piece aero helmet over the whole head with a
  visor along its outline, the outline glowing in the rider's colour.
  `rider.gdshader` paints from vertex colours: g lines down both sides of a
  part (UV.x 0 and 0.5), r along the other two (the spine), b glowing all
  over (visor, cuffs, ankles), a a fill of the rider's colour. Keep the hips
  narrow: wide hips with glowing bands round the thighs looked like a nappy.
  The upper body rocks `SWAY` about the hips-to-hands line with the cranks.
- 🔴 **The front tyre must clear the frame and the rider's toes.** It ran
  through the down tube and the fork crown, and the toe went into it at the
  front of the stroke, until `FRONT_HUB` moved ahead of the steering axis
  (as a fork's offset puts it) and `HEAD_BOTTOM` rose (2026-10-26): 1.5 cm
  to the down tube, 3.7 cm to the crown, 5.5 cm to the toe. Check those
  after moving any of `FRONT_HUB`, `HEAD_*`, `BB`, `WHEEL_R` or `CRANK`. The
  bike is a time-trial machine: a disc wheel behind (flat dark
  `_disc_mat`: the frame's edge-glow material lit the whole disc), three
  aero blades in front, glowing treads, a compact sloping frame.
- **Road edges are neon tubes** (`road.gdshader`): a band of the area's
  colour at full saturation round a thin core of the colour itself. A pale
  edge colour drawn bright enough to glow came out white (the mountain,
  hills, valley and gold areas did). Roundabout lines (`World._line`) get
  UVs spanning the same width, so they match.
- **Beside every road** (`World._roadside`) stand posts, every `POST_GAP / 2`
  m on alternate sides (tall lamps in the city), and small scenery of the
  area's kind: passing them is what shows the speed. They stand only
  between a road's `road_span` ends, 10 m clear of the curves on to
  roundabouts, and `nearest_road()` keeps them off other roads. The land
  grid fades its two directions separately and has 40 m and 160 m levels,
  so the ground stays lined to the horizon. On the bike PC (RX 580, High) all
  of this held 144 fps with the GPU 7-15% busy (2026-10-26).
