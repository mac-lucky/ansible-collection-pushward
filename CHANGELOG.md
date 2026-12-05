# Changelog

## 1.0.0

First release, with one plugin: the `maclucky.pushward.pushward` callback. It shows a playbook run as a PushWard Live Activity (one step per play, the running task as the status line, a green or red end with the recap) and sends a notification at the end of the run when hosts failed, changed or always, as `notify_on` says, including a run that stops before its recap. `activity = apply` keeps the card out of `--check` runs for scheduled drift checks, and `hide_hosts` keeps host names on the controller. A failure that a `rescue` section catches, or that `ignore_errors` or `ignore_unreachable` lets through, counts as the recap counts it, so the running card and the notification of a run that stops early do not list that host as failed or unreachable.
