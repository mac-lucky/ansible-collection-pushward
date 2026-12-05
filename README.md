# maclucky.pushward

An Ansible callback plugin that puts an `ansible-playbook` run on your phone as a [PushWard](https://pushward.app) Live Activity, and sends you a notification when hosts fail. You need a PushWard account and the PushWard app on your phone.

Every play is a segment of the bar on the card, with the running task's name under it. Inside a play the segment fills as its tasks go by. When the run ends the card turns green, or red if a host failed or was unreachable, and shows the recap (`ok=17 changed=2 unreachable=0 failed=0`) and the hosts that failed. A failure that a block's `rescue` section catches, or that `ignore_errors` or `ignore_unreachable` lets through, does not count as failed, on the card or in the notification, just as in the recap.

## Install

```sh
ansible-galaxy collection install maclucky.pushward
```

Until it is on Galaxy, install it from git:

```sh
ansible-galaxy collection install git+https://github.com/mac-lucky/ansible-collection-pushward.git
```

It needs ansible-core 2.13 or later and nothing besides Ansible itself.

## Turn it on

In `ansible.cfg`:

```ini
[defaults]
callbacks_enabled = maclucky.pushward.pushward
```

Then give it an integration key and run your playbook as usual:

```sh
export PUSHWARD_API_TOKEN=hlk_...
ansible-playbook site.yml
```

For a single run, `ANSIBLE_CALLBACKS_ENABLED=maclucky.pushward.pushward` does the same as the `ansible.cfg` line. The variable is the one the `pushward` CLI reads too.

The PushWard app creates a key when you sign in, under Settings > Integration Key. That key can start Live Activities and send notifications, which is all this plugin needs: `manage` on activities, `send` on notifications. Without a key the plugin prints one warning and sends nothing.

## Options

Each option can be set with an environment variable, or in `ansible.cfg` under `[callback_pushward]` with the option name as the key.

| Option | Environment variable | Default | |
|---|---|---|---|
| `api_key` | `PUSHWARD_API_TOKEN` | | integration key (`hlk_...`) |
| `api_url` | `PUSHWARD_API_URL` | `https://api.pushward.app` | `https://`, or `http://` for localhost only |
| `activity` | `PUSHWARD_ANSIBLE_ACTIVITY` | `always` | `always`, `apply` (none in `--check` runs) or `never` |
| `notify_on` | `PUSHWARD_ANSIBLE_NOTIFY_ON` | `failed` | comma-separated: `failed`, `changed`, `always`, `never` |
| `name` | `PUSHWARD_ANSIBLE_NAME` | playbook file name | shown on the card and in the notification |
| `slug` | `PUSHWARD_ANSIBLE_SLUG` | new for every run | set it to reuse one activity across runs |
| `hide_hosts` | `PUSHWARD_ANSIBLE_HIDE_HOSTS` | `false` | counts only, no host names |
| `update_interval` | `PUSHWARD_ANSIBLE_UPDATE_INTERVAL` | `30` | shortest gap between card updates in seconds, 5 to 3600 |
| `max_updates` | `PUSHWARD_MAX_UPDATES` | `12` | Live Activity requests one run may send, at least 3 |
| `timeout` | `PUSHWARD_ANSIBLE_TIMEOUT` | `5` | seconds per request |

`ansible-doc -t callback maclucky.pushward.pushward` has the long version.

`notify_on=failed` sends "site failed on 2 hosts" with the failed and unreachable hosts in the body. `changed` sends "site changed 3 hosts", or "site: 3 hosts would change" in check mode. `always` sends one after every run, "site finished" when nothing else applies.

A run that stops before its recap, on Ctrl-C, SIGTERM, SIGHUP or an Ansible error such as an undefined variable in a play, counts as failed: `failed` and `always` send "site did not finish" with the play it stopped in and the hosts that had failed by then.

## What leaves the machine

Play names, task names, host names and counts, and nothing else. Task results, module arguments and diffs stay on the controller. Play and task names go out the way Ansible templates them, though, so a variable inside a name (`Deploy {{ version }} to {{ env }}`) goes with it. Put `no_log` on a task whose name carries something secret: it shows up as "Hidden task", name included. For host names there is `hide_hosts`.

With `hide_hosts` on, host names stay local: the card and the notification only count hosts, an unnamed play is called "Play 1" instead of its host pattern, and a host name inside a play or task name (say `Restart {{ inventory_hostname }}`) is replaced with `[host]`. That covers the first label of a dotted name too (`db01` for `db01.prod.example.com`, which is what `inventory_hostname_short` gives), and hosts that `add_host` or `refresh_inventory` bring in while the playbook runs. The same goes for the activity name and the slug, so `db01.yml` run against a host called `db01` shows up as "ansible", and a `slug` of `db01-nightly` is sent as `host-nightly`.

The key goes to `api_url` in the `Authorization` header and nowhere else. It is never printed, not even with `-vvvv`. An `api_url` with plain `http://` is refused unless it points at localhost, so the key never crosses a network in the clear. Requests honour `HTTPS_PROXY` and `NO_PROXY`. Redirects are refused, so the key cannot follow one to another host.

## Scheduled drift checks

A nightly `--check` run that should only speak up when something drifted:

```ini
[callback_pushward]
activity = apply
notify_on = changed,failed
```

The `--check` run then sends no Live Activity, and a notification such as "site: 3 hosts would change" listing those hosts, "site failed on 1 host" when a host could not be checked, or "site did not finish" when the run broke off. The same settings on the apply run show the card and tell you what changed.

## Quota

Every Live Activity request counts against your PushWard account's monthly quota, the one that creates the activity included. The free tier has 250 a month. One run sends at most `max_updates` of them, 12 by default: the create, the start, the updates in between and the end, which always has one kept for it.

An update goes out only when the card would show something new, and the gap between two updates grows as the run goes on: 30 seconds after the start, then 1, 2 and 5 minutes, then 10 minutes from there on. `update_interval` sets the first gap, and the later ones are 2, 4, 10 and 20 times it, capped at 10 minutes unless `update_interval` is longer. A three minute playbook uses about five requests, and no run uses more than 12, so the free tier covers at least 20 runs a month. A card that has not changed for an hour is resent while the budget lasts, which keeps PushWard from ending the activity as abandoned after four quiet hours. `activity = apply` keeps check runs off the quota altogether. Notifications have their own quota.

When the API answers 429 (quota used up, or too many requests), the run sends no more updates and prints one warning. At the end it deletes the activity instead of ending it, since the end would be refused too: that takes the card off the phone rather than leave it showing a running playbook for hours, and a delete does not count against the quota. The notification still goes out as `notify_on` says.

Every run gets its own activity, which PushWard deletes an hour after it ends. If you run a playbook every few minutes, set `slug` so the runs share one activity.

## When the API is down

A failed request, a refused key or a timeout costs you one warning line. The playbook carries on, and its result and exit code are its own. Requests are sent from a background thread, so the playbook never waits on the network while it runs. At the end the plugin waits at most twice `timeout` plus 2 seconds: enough for a request already on its way and then the notification, which goes out before the card's end. Ctrl-C during that wait stops it and leaves the exit code alone.

Ctrl-C ends the card as "Interrupted". So do SIGTERM and SIGHUP, which is how a cancelled AWX or CI job, `timeout` or a closed SSH session stops a playbook: the plugin takes up to 3 seconds to send the notification and end the card, then Ansible stops the way it would have, with the same exit status. A run killed with SIGKILL cannot report anything, and its card shows the last task until PushWard ends it four hours after the last update.

## Limits

A play that pulls in tasks with `include_tasks` or `include_role` has no bar inside its segment, and neither has a run with `--tags`, `--skip-tags` or `--start-at-task`: nobody knows how many tasks will run until they do. The segment still moves on to the next play.

The card has room for 64 plays. A playbook with more gets its plays grouped onto 64 segments without labels, which only show for up to 6 plays anyway.

## Development

```sh
scripts/test.sh sanity
scripts/test.sh units
scripts/test.sh integration
```

The script copies the checkout into a temporary `ansible_collections/maclucky/pushward` tree and runs `ansible-test` from `uvx`, with `--venv`, so it needs [uv](https://docs.astral.sh/uv/) and nothing else. `ANSIBLE_CORE='ansible-core==2.16.*' ANSIBLE_TEST_PYTHON=3.12 scripts/test.sh units` runs against another ansible-core. The unit tests need ansible-core 2.16 or later (older `ansible-test` releases run them through a pytest plugin that current pytest breaks). The integration test runs real playbooks against localhost and a fake API, on ansible-core 2.13 and later.

## License

MIT
