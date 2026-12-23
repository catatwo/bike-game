class_name SafeFile
extends RefCounted
## Saving that can't leave half a file: the new version is written beside the
## old one, then takes its place in one step. The computer by the bike gets
## switched off at the wall, and a file cut short there used to lose the
## rider or their whole history.


static func store(path: String, text: String) -> Error:
	var tmp := path + ".tmp"
	var f := FileAccess.open(tmp, FileAccess.WRITE)
	if f == null:
		return FileAccess.get_open_error()
	f.store_string(text)
	var err := f.get_error()
	f.close()
	if err == OK:
		err = DirAccess.rename_absolute(ProjectSettings.globalize_path(tmp), ProjectSettings.globalize_path(path))
	if err != OK:
		DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp))
	return err
