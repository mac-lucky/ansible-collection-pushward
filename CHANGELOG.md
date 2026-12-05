# Changelog

## 1.0.0

First release, with one plugin: the `maclucky.pushward.pushward` callback. It shows a playbook run as a PushWard Live Activity (one step per play, the running task as the status line, a green or red end with the recap) and sends a notification at the end of the run when hosts failed, changed or always, as `notify_on` says, including a run that stops before its recap. `activity = apply` keeps the card out of `--check` runs for scheduled drift checks, and `hide_hosts` keeps host names on the controller.
