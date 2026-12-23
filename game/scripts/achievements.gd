class_name Achievements
extends RefCounted

const EVEREST := 8849.0
const BIG_CLIMB := 500.0  # m in one ride: past any route (319 m), about 80 min of Mountain laps at 150 W
const ON_TARGET := 90.0
const DEFINITIONS := [
	{"id": "distance-10", "group": "Distance", "name": "First 10 km",
		"about": "Ride 10 km in total.", "xp": 100, "metric": "distance", "target": 10000.0, "format": "km"},
	{"id": "distance-100", "group": "Distance", "name": "100 km",
		"about": "Ride 100 km in total.", "xp": 250, "metric": "distance", "target": 100000.0, "format": "km"},
	{"id": "distance-500", "group": "Distance", "name": "500 km",
		"about": "Ride 500 km in total.", "xp": 500, "metric": "distance", "target": 500000.0, "format": "km"},
	{"id": "distance-1000", "group": "Distance", "name": "1000 km",
		"about": "Ride 1000 km in total.", "xp": 1000, "metric": "distance", "target": 1000000.0, "format": "km"},
	{"id": "climb-total", "group": "Climbing", "name": "Everest",
		"about": "Climb 8,849 m, Everest's height, in total.", "xp": 500, "metric": "ascent", "target": EVEREST, "format": "m"},
	{"id": "climb-single", "group": "Climbing", "name": "500 m up in one ride",
		"about": "Climb 500 m in one ride. Mountain laps is the place for it.", "xp": 300, "metric": "ride_ascent", "target": BIG_CLIMB, "format": "m"},
	{"id": "routes-all", "group": "Routes", "name": "Every route",
		"about": "Finish every route on the island.", "xp": 500, "metric": "routes", "format": "count"},
	{"id": "routes-advanced", "group": "Routes", "name": "Every Advanced route",
		"about": "Finish every route at Advanced level.", "xp": 250, "metric": "advanced_routes", "format": "count"},
	{"id": "segments-all", "group": "Segments", "name": "Every segment",
		"about": "Set a best time on every segment.", "xp": 300, "metric": "segments", "format": "count"},
	{"id": "kom-one", "group": "Segments", "name": "King of the Mountain",
		"about": "Hold the fastest time of any rider on a segment.", "xp": 150, "metric": "kom", "target": 1.0, "format": "count"},
	{"id": "kom-all", "group": "Segments", "name": "King of the island",
		"about": "Hold the fastest time of any rider on every segment.", "xp": 500, "metric": "kom", "format": "count"},
	{"id": "ftp-test", "group": "Workouts", "name": "FTP tested",
		"about": "Finish the FTP test.", "xp": 150, "metric": "ftp_test", "target": 1.0, "format": "flag"},
	{"id": "workouts-ten", "group": "Workouts", "name": "Ten workouts",
		"about": "Finish ten workouts, not counting the FTP test.", "xp": 500, "metric": "workouts", "target": 10.0, "format": "count"},
	{"id": "workout-target", "group": "Workouts", "name": "On target",
		"about": "Finish a workout with power, and cadence where asked, at least 90% on target.", "xp": 250,
		"metric": "on_target", "target": ON_TARGET, "format": "percent"},
	{"id": "streak-3", "group": "Habits", "name": "Three days in a row",
		"about": "Ride on three days in a row.", "xp": 150, "metric": "streak", "target": 3.0, "format": "days"},
	{"id": "streak-7", "group": "Habits", "name": "Seven days in a row",
		"about": "Ride on seven days in a row.", "xp": 300, "metric": "streak", "target": 7.0, "format": "days"},
	{"id": "streak-30", "group": "Habits", "name": "Thirty days in a row",
		"about": "Ride on thirty days in a row.", "xp": 1000, "metric": "streak", "target": 30.0, "format": "days"},
	{"id": "ride-hour", "group": "Habits", "name": "An hour in one ride",
		"about": "Ride for an hour without ending the ride.", "xp": 250, "metric": "ride_time", "target": 3600.0, "format": "time"},
	{"id": "power-all", "group": "Power", "name": "Every power record",
		"about": "Set a record over 5 seconds, 1 minute, 5 minutes and 20 minutes.", "xp": 300,
		"metric": "power_spans", "format": "count"},
]

var dir := ""
var unlocked := {}


func _path() -> String:
	return dir.path_join("achievements.json")


func load_file() -> void:
	unlocked.clear()
	if not FileAccess.file_exists(_path()):
		return
	var data = JSON.parse_string(FileAccess.get_file_as_string(_path()))
	if not data is Dictionary:
		return
	for id in data.get("unlocked", []):
		if not _definition(str(id)).is_empty():
			unlocked[str(id)] = true


func remember(ids: Array) -> void:
	var changed := false
	for id in ids:
		if not unlocked.has(str(id)) and not _definition(str(id)).is_empty():
			unlocked[str(id)] = true
			changed = true
	if not changed:
		return
	DirAccess.make_dir_recursive_absolute(dir)
	var names := unlocked.keys()
	names.sort()
	var err := SafeFile.store(_path(), JSON.stringify({"unlocked": names}, " "))
	if err != OK:
		push_warning("couldn't save achievements: %s" % error_string(err))


func status(histories: Dictionary, rider_id: String) -> Array:
	var measured := evaluate(histories, rider_id)
	var out := []
	for d in DEFINITIONS:
		var row: Dictionary = d.duplicate()
		row.merge(measured[d["id"]])
		row["earned"] = row["earned"] or unlocked.has(d["id"])
		out.append(row)
	return out


func newly_earned(before: Dictionary, after: Dictionary, rider_id: String) -> Array:
	var was := evaluate(before, rider_id)
	var now := evaluate(after, rider_id)
	var out := []
	for d in DEFINITIONS:
		var id: String = d["id"]
		if now[id]["earned"] and not was[id]["earned"] and not unlocked.has(id):
			out.append(d.duplicate())
	return out


static func qualified(histories: Dictionary, rider_id: String) -> Array:
	var measured := evaluate(histories, rider_id)
	var out := []
	for d in DEFINITIONS:
		if measured[d["id"]]["earned"]:
			out.append(d["id"])
	return out


static func evaluate(histories: Dictionary, rider_id: String) -> Dictionary:
	var rides: Array = histories.get(rider_id, [])
	var distance := 0.0
	var ascent := 0.0
	var ride_ascent := 0.0
	var ride_time := 0.0
	var routes := {}
	var advanced_routes := {}
	var segments := {}
	var workouts := 0
	var ftp_test := false
	var on_target := 0.0
	var power_spans := {}
	var days := {}
	var known_segments := {}
	for seg in Island.SEGMENTS:
		known_segments[seg["id"]] = true
	for s in rides:
		distance += float(s.get("distance", 0.0))
		ascent += float(s.get("ascent", 0.0))
		ride_ascent = maxf(ride_ascent, float(s.get("ascent", 0.0)))
		ride_time = maxf(ride_time, float(s.get("time", 0.0)))
		var day := str(s.get("date", "")).substr(0, 10)
		if day.length() == 10:
			days[day] = true
		for seg in s.get("segments", []):
			if known_segments.has(seg.get("id", "")):
				segments[seg["id"]] = true
		for span in s.get("powers", {}):
			if Ride.RECORD_SPANS.has(int(span)) and float(s["powers"][span]) > 0.0:
				power_spans[int(span)] = true
		if not s.get("completed", false):
			continue
		var id := str(s.get("id", ""))
		match str(s.get("kind", "")):
			"route":
				var spec := Catalog.find(Catalog.routes(), id)
				if not spec.is_empty():
					routes[id] = true
					if spec.get("level") == "Advanced":
						advanced_routes[id] = true
			"workout":
				if id == Workout.TEST_ID:
					ftp_test = true
				else:
					workouts += 1
					var held: Dictionary = s.get("on_target", {})
					if held.has("power"):
						var score := float(held["power"])
						if held.has("cadence"):
							score = minf(score, float(held["cadence"]))
						on_target = maxf(on_target, score)
	var kom := _kom_segments(histories, rider_id)
	var values := {
		"distance": distance,
		"ascent": ascent,
		"ride_ascent": ride_ascent,
		"routes": float(routes.size()),
		"advanced_routes": float(advanced_routes.size()),
		"segments": float(segments.size()),
		"kom": float(kom.size()),
		"ftp_test": 1.0 if ftp_test else 0.0,
		"workouts": float(workouts),
		"on_target": on_target,
		"streak": float(_longest_streak(days)),
		"ride_time": ride_time,
		"power_spans": float(power_spans.size()),
	}
	var out := {}
	for d in DEFINITIONS:
		var target := float(d.get("target", 0.0))
		match d["metric"]:
			"routes":
				target = Catalog.routes().size()
			"advanced_routes":
				target = Catalog.routes().filter(func(spec: Dictionary) -> bool: return spec["level"] == "Advanced").size()
			"segments":
				target = Island.SEGMENTS.size()
			"kom":
				target = Island.SEGMENTS.size() if d["id"] == "kom-all" else 1.0
			"power_spans":
				target = Ride.RECORD_SPANS.size()
		var value := float(values[d["metric"]])
		out[d["id"]] = {"value": value, "target": target, "earned": value + 0.0001 >= target}
	return out


static func _kom_segments(histories: Dictionary, rider_id: String) -> Dictionary:
	var fastest := {}
	var owners := {}
	for who in histories:
		for s in histories[who]:
			for seg in s.get("segments", []):
				var id := str(seg.get("id", ""))
				var t := float(seg.get("time", INF))
				if t < float(fastest.get(id, INF)):
					fastest[id] = t
					owners[id] = str(who)
	var out := {}
	for seg in Island.SEGMENTS:
		if owners.get(seg["id"], "") == rider_id:
			out[seg["id"]] = true
	return out


static func _longest_streak(days: Dictionary) -> int:
	var dates := days.keys()
	dates.sort()
	var longest := 0
	var run := 0
	var previous := 0.0
	for day in dates:
		var at := Time.get_unix_time_from_datetime_string(str(day))
		run = run + 1 if run > 0 and is_equal_approx(at - previous, 86400.0) else 1
		longest = maxi(longest, run)
		previous = at
	return longest


static func progress(a: Dictionary) -> String:
	var value := float(a.get("value", 0.0))
	var target := float(a.get("target", 0.0))
	match a.get("format", "count"):
		"km":
			return "%s / %s" % [UiStyle.km(value), UiStyle.km(target, 0)]
		"m":
			return "%d / %d m" % [roundi(value), roundi(target)]
		"time":
			return "%s / %s" % [UiStyle.clock(value), UiStyle.clock(target)]
		"percent":
			return "%d / %d%%" % [roundi(value), roundi(target)]
		"days":
			return "%d / %d days" % [roundi(value), roundi(target)]
		"flag":
			return "Done" if value >= target else "Not yet"
	return "%d / %d" % [roundi(value), roundi(target)]


static func _definition(id: String) -> Dictionary:
	for d in DEFINITIONS:
		if d["id"] == id:
			return d
	return {}
