# Copyright (c) 2026 mac-lucky
# MIT License (see LICENSE or https://opensource.org/license/mit)

from __future__ import annotations

DOCUMENTATION = r"""
name: pushward
type: notification
short_description: Show a playbook run as a PushWard Live Activity
version_added: 1.0.0
author:
  - PushWard (@mac-lucky)
description:
  - Shows an C(ansible-playbook) run on your phone as a PushWard Live Activity. Each play is a step,
    the running task is the status line, and the bar fills as the play's tasks run.
  - The card ends green when no host failed or was unreachable, red otherwise, with the recap counts
    and the hosts that failed.
  - At the end of the run it sends a PushWard notification when hosts failed, or on the other
    events O(notify_on) lists.
  - Only play names, task names, host names and counts leave the machine. Task results and module
    arguments never do. Names are sent as Ansible templates them, so a variable inside a play or task
    name goes with it. A task with C(no_log) is sent as a placeholder, name included, and
    O(hide_hosts) keeps host names local.
  - When the API cannot be reached or refuses a request, the callback prints one warning and the
    playbook carries on with its own result and exit code.
requirements:
  - Enable it with C(callbacks_enabled = maclucky.pushward.pushward) in the C([defaults]) section of
    C(ansible.cfg), or with E(ANSIBLE_CALLBACKS_ENABLED=maclucky.pushward.pushward).
  - A PushWard integration key. Without one the callback sends nothing.
options:
  api_key:
    description:
      - PushWard integration key, the one that starts with C(hlk_). The Live Activity needs C(manage)
        on activities and the notification needs C(send) on notifications.
      - It is only ever sent to O(api_url) and never printed, not even at C(-vvvv).
    type: str
    env:
      - name: PUSHWARD_API_TOKEN
    ini:
      - section: callback_pushward
        key: api_key
  api_url:
    description:
      - Base URL of the PushWard API.
      - It must start with C(https://). Plain C(http://) is accepted for C(localhost) only, so the key
        never crosses a network in the clear.
    type: str
    default: https://api.pushward.app
    env:
      - name: PUSHWARD_API_URL
    ini:
      - section: callback_pushward
        key: api_url
  activity:
    description:
      - When to show the Live Activity.
      - V(apply) leaves it out of check mode runs (C(--check)), for scheduled drift checks that should
        only send a notification.
    type: str
    default: always
    choices:
      - always
      - apply
      - never
    env:
      - name: PUSHWARD_ANSIBLE_ACTIVITY
    ini:
      - section: callback_pushward
        key: activity
  notify_on:
    description:
      - When to send a notification at the end of the run.
      - V(failed) when a host failed or was unreachable, V(changed) when a host changed (in check mode,
        when a host would change), V(always) after every run, V(never) for no notification at all.
      - A run that stops before its recap (Ctrl-C, SIGTERM, SIGHUP, an Ansible error) counts as failed,
        so V(failed) and V(always) send a notification such as C(site did not finish) for it.
    type: list
    elements: str
    default:
      - failed
    choices:
      - failed
      - changed
      - always
      - never
    env:
      - name: PUSHWARD_ANSIBLE_NOTIFY_ON
    ini:
      - section: callback_pushward
        key: notify_on
  name:
    description: Name of the activity and of the notification. Defaults to the playbook file name without its extension.
    type: str
    env:
      - name: PUSHWARD_ANSIBLE_NAME
    ini:
      - section: callback_pushward
        key: name
  slug:
    description:
      - Activity slug. Defaults to a new one for every run, such as C(ansible-site-3fa9c1).
      - Set it to reuse one activity for every run of a playbook. Letters, digits, C(-) and C(_), up to
        128 characters.
    type: str
    env:
      - name: PUSHWARD_ANSIBLE_SLUG
    ini:
      - section: callback_pushward
        key: slug
  hide_hosts:
    description:
      - Keep host names on this machine. The card and the notification then show counts only.
      - A known host name inside the activity name, the slug, or a play or task name is replaced too,
        by C([host]) in text and C(host) in the slug. That includes a playbook named after a host, the
        first label of a dotted host name (what C(inventory_hostname_short) gives), and hosts that
        C(add_host) or C(refresh_inventory) bring in during the run.
    type: bool
    default: false
    env:
      - name: PUSHWARD_ANSIBLE_HIDE_HOSTS
    ini:
      - section: callback_pushward
        key: hide_hosts
  update_interval:
    description:
      - Shortest gap, in seconds, between two Live Activity updates. Values under 5 count as 5, values
        over 3600 as 3600.
      - The gap grows as the run goes on, to 2, 4, 10 and then 20 times this value, and stops growing at
        10 minutes unless this value is longer. With the default that is 30 seconds, then 1, 2 and
        5 minutes, then every 10 minutes.
      - An update goes out only when the card would show something new, so a quiet stretch costs nothing.
    type: int
    default: 30
    env:
      - name: PUSHWARD_ANSIBLE_UPDATE_INTERVAL
    ini:
      - section: callback_pushward
        key: update_interval
  max_updates:
    description:
      - Most Live Activity requests one run sends, counting the one that creates the activity, the
        start, every update and the end. One is always kept for the end. Values under 3 count as 3.
      - Each of them counts against the account's monthly Live Activity quota.
    type: int
    default: 12
    env:
      - name: PUSHWARD_MAX_UPDATES
    ini:
      - section: callback_pushward
        key: max_updates
  timeout:
    description: Seconds a single request to the API may take.
    type: float
    default: 5
    env:
      - name: PUSHWARD_ANSIBLE_TIMEOUT
    ini:
      - section: callback_pushward
        key: timeout
notes:
  - Every Live Activity request counts against the PushWard account's monthly quota, the one that
    creates the activity too. The free tier has 250 a month. A run sends at most O(max_updates),
    12 by default.
  - A card that has not changed for an hour is resent while O(max_updates) leaves room, so the server
    does not end the activity as abandoned, which it does after 4 hours without an update.
  - After an HTTP 429 the run sends no more updates, and at the end it deletes the activity instead of
    ending it, so the card does not stay on the phone as a running playbook. A delete does not count
    against the quota. The notification, which has a quota of its own, still goes out.
  - A run stopped by SIGTERM or SIGHUP (a cancelled AWX or CI job, C(timeout), a closed SSH session)
    takes up to 3 seconds to send its notification and end the card, then stops the way Ansible
    would have. A run killed with SIGKILL sends nothing, and its card stays until PushWard ends it
    4 hours after the last update.
seealso:
  - name: PushWard
    description: Live Activities, widgets and notifications for your own services.
    link: https://pushward.app
"""

import atexit
import functools
import ipaddress
import json
import math
import os
import re
import secrets
import signal
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

from ansible import constants as C
from ansible import context
from ansible.plugins.callback import CallbackBase

try:
    from ansible.release import __version__ as ANSIBLE_CORE_VERSION
except ImportError:  # pragma: no cover
    ANSIBLE_CORE_VERSION = 'unknown'

COLLECTION_VERSION = '1.0.0'  # keep in step with galaxy.yml (a unit test and the release workflow check)
USER_AGENT = f'maclucky.pushward/{COLLECTION_VERSION} ansible-core/{ANSIBLE_CORE_VERSION}'
DEFAULT_API_URL = 'https://api.pushward.app'

MIN_INTERVAL = 5
DEFAULT_INTERVAL = 30
MAX_STEPS = 64          # server cap on total_steps
LABEL_MAX = 32          # server cap on one step label
STATE_MAX = 120         # one line on the card; the server allows 256
SUBTITLE_MAX = 120
NAME_MAX = 200
TITLE_MAX = 256
TITLE_BYTES = 512       # APNs caps the whole alert at 4096 bytes, so title and body are cut in bytes
BODY_BYTES = 3000
HOST_LIST_BYTES = 900   # one host list in a notification body; three of them and the recap fit BODY_BYTES
ENDED_TTL = 3600        # the server deletes the ended activity an hour later
STALE_TTL = 14400       # and ends one nobody updated for 4 hours (a killed run)
KEEPALIVE = 3600        # a task running that long without a new card resends it, so STALE_TTL never hits a live run
MAX_INTERVAL = KEEPALIVE
SPACING = (1, 2, 4, 10, 20)  # gap after the start, after the next update, ...: in update intervals
MAX_GAP = 600           # where the gap stops growing, unless update_interval is longer
DEFAULT_MAX_UPDATES = 12
MIN_UPDATES = 3         # the create, the start and the end
CREATE_TRIES = 3
RECHECK = 1.0           # how soon an unchanged card is looked at again once an update is due
SIGNAL_WAIT = 3.0       # how long a SIGTERM or SIGHUP waits for the notification and the end
STOP_SIGNALS = ('SIGTERM', 'SIGHUP')
ICON = 'mdi:server-network'  # in the MDI tables of both the iOS and the Android app
HIDDEN_TASK = 'Hidden task'
HOST_PLACEHOLDER = '[host]'
COUNTERS = ('ok', 'changed', 'failures', 'dark', 'skipped', 'rescued', 'ignored')
SLUG_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$')
MAX_PARENTS = 256       # a parent chain longer than this is not a real playbook


def _core_series(version):
    match = re.match(r'(\d+)\.(\d+)', str(version))
    return (int(match.group(1)), int(match.group(2))) if match else (99, 0)


META_ACTIONS = frozenset(getattr(C, '_ACTION_META', ('meta', 'ansible.builtin.meta', 'ansible.legacy.meta')))

# ansible-core 2.13 counts a host that a task with ignore_unreachable could not reach as
# unreachable in the recap; 2.14 and later count it as ok and ignored.
IGNORED_UNREACHABLE_COUNTS = _core_series(ANSIBLE_CORE_VERSION) < (2, 14)


def _one_line(value, limit):
    text = ' '.join(str(value or '').split())
    if len(text) > limit:
        text = text[:limit - 3].rstrip() + '...'
    return text


def _plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def _utf8_len(text):
    return len(text.encode('utf-8'))


def _cut_bytes(text, limit):
    """Text cut to at most limit UTF-8 bytes, never inside a character."""
    data = text.encode('utf-8')
    if len(data) <= limit:
        return text
    return data[:limit - 3].decode('utf-8', 'ignore').rstrip() + '...'


def _join_hosts(names, limit, size=len):
    names = list(names)
    text = ', '.join(names)
    if size(text) <= limit:
        return text
    shown = []
    for name in names:
        more = f' and {len(names) - len(shown) - 1} more'
        if size(', '.join(shown + [name])) + size(more) > limit:
            break
        shown.append(name)
    if not shown:
        return _plural(len(names), 'host')
    return f"{', '.join(shown)} and {len(names) - len(shown)} more"


def _slug_part(text):
    part = re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-')
    return part[:40].strip('-') or 'playbook'


def _is_hidden(task):
    value = getattr(task, 'no_log', None)
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value.strip().lower() not in ('', 'false', 'no', 'off', '0', 'n', 'f')
    return bool(value)


def _hosts_text(play):
    hosts = getattr(play, 'hosts', None)
    if isinstance(hosts, (list, tuple)):
        return ','.join(str(h) for h in hosts)
    return str(hosts or '')


def _templated(text):
    return '{{' in text or '{%' in text


def _play_label(play, index, hide_hosts):
    """Name shown under the play's step: its own name, else its host pattern."""
    name = str(getattr(play, 'name', '') or '').strip()
    hosts = _hosts_text(play)
    # Ansible names an unnamed play after its host pattern while it runs.
    if name and name != hosts and not _templated(name):
        return name
    if not hide_hosts and hosts and not _templated(hosts):
        return hosts
    return f'Play {index}'


def _host_name(result):
    host = getattr(result, 'host', None)
    if host is None:
        host = getattr(result, '_host', None)
    if host is None:
        return None
    try:
        return str(host.get_name())
    except Exception:  # pylint: disable=broad-except
        return str(host)


def _result_task(result):
    task = getattr(result, 'task', None)
    if task is None:
        task = getattr(result, '_task', None)
    return task


def _rescue_runs(block):
    """Whether the block's rescue section keeps any task once --tags and --skip-tags had their say."""
    if not block.rescue:
        return False
    try:
        return bool(block.filter_tagged_tasks({}).rescue)
    except Exception:  # pylint: disable=broad-except
        return True


def _caught_by_rescue(task):
    """Whether ansible-core counts a failure of this task as rescued instead of failed.

    It does when the task sits, at any depth, in the block section of a block whose rescue
    section runs (the play iterator's is_any_block_rescuing). Tasks from include_tasks,
    import_tasks and roles hang below their include task, so the walk goes through it. An include
    task that fails is left as failed, as the strategy counts one whose file does not load, and so
    is a handler.
    """
    try:
        from ansible.playbook.block import Block
        from ansible.playbook.handler import Handler
        from ansible.playbook.task_include import TaskInclude

        if task is None or isinstance(task, (Handler, TaskInclude)):
            return False
        # Copies keep the _uuid, so it tells where a node sits in its parent's lists.
        below = {getattr(task, '_uuid', None)}
        node = getattr(task, '_parent', None)
        for _depth in range(MAX_PARENTS):
            if node is None:
                break
            if isinstance(node, Block):
                in_block = any(getattr(child, '_uuid', None) in below for child in node.block or ())
                if in_block and _rescue_runs(node):
                    return True
                below = set()
            below.add(getattr(node, '_uuid', None))
            node = getattr(node, '_parent', None)
        return False
    except Exception:  # pylint: disable=broad-except
        return False


def _inventory_of(play):
    try:
        inventory = play.get_variable_manager()._inventory  # pylint: disable=protected-access
        len(inventory.hosts)
        return inventory
    except Exception:  # pylint: disable=broad-except
        return None


def _inventory_hosts(play):
    inventory = _inventory_of(play)
    try:
        return [str(name) for name in inventory.hosts] if inventory is not None else []
    except Exception:  # pylint: disable=broad-except
        return []


def _added_hosts(result):
    """The hosts an add_host result puts in the inventory, looped or not."""
    action = str(getattr(_result_task(result), 'action', '') or '')
    if action.rsplit('.', 1)[-1] != 'add_host':
        return []
    data = getattr(result, 'result', None)  # ansible-core 2.19 and later
    if not isinstance(data, Mapping):
        data = getattr(result, '_result', None)
    if not isinstance(data, Mapping):
        return []
    items = [data] + [item for item in data.get('results') or () if isinstance(item, Mapping)]
    names = []
    for item in items:
        info = item.get('add_host')
        if isinstance(info, Mapping) and info.get('host_name'):
            names.append(str(info['host_name']))
    return names


def _loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _url_allowed(url):
    """The key may go to https:// anywhere, and to plain http:// on this machine only."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ''
    except ValueError:
        return False
    if parts.scheme == 'https':
        return bool(host)
    return parts.scheme == 'http' and _loopback(host)


def _tag_filtering():
    only = set(context.CLIARGS.get('tags') or ()) - {'all'}
    skip = set(context.CLIARGS.get('skip_tags') or ())
    return bool(only or skip or context.CLIARGS.get('start_at_task'))


def _gathers_facts(play):
    gathering = str(getattr(C, 'DEFAULT_GATHERING', 'implicit') or 'implicit').lower()
    value = getattr(play, 'gather_facts', None)
    if isinstance(value, str):
        value = value.strip().lower() in ('yes', 'true', 'on', '1', 'y', 't')
    if gathering == 'explicit':
        return bool(value)
    return value is None or bool(value)


def _count_tasks(play):
    """Number of task starts the play will show, or None when that cannot be known up front.

    Dynamic includes add tasks nobody can count before they run, and tag filters drop tasks, so
    both leave the play without a bar. Meta tasks never get a task start, and tasks tagged never
    do not run without --tags, so neither counts.
    """
    if _tag_filtering():
        return None
    try:
        from ansible.playbook.block import Block
        from ansible.playbook.task_include import TaskInclude

        def walk(items):
            count = 0
            for item in items or ():
                if isinstance(item, Block):
                    inner = walk(item.block)
                    always = walk(item.always)
                    if inner is None or always is None:
                        return None
                    count += inner + always
                elif isinstance(item, TaskInclude):
                    return None
                elif getattr(item, 'implicit', False) or getattr(item, 'action', None) in META_ACTIONS:
                    continue
                else:
                    count += 1
            return count

        # The play iterator runs each block through filter_tagged_tasks, which drops the never tag.
        blocks = [b.filter_tagged_tasks({}) if isinstance(b, Block) else b for b in play.compile()]
        total = walk(blocks)
    except Exception:  # pylint: disable=broad-except
        return None
    if total is None:
        return None
    if _gathers_facts(play):
        total += 1
    if getattr(play, 'validate_argspec', None):
        total += 1
    return total or None


class _Scrubber:
    """Replaces known host names inside free text such as a templated task name.

    A name matches wherever no letter or digit touches it, so web01 goes in web01.example.com,
    web01-upgrade and Web01 alike, but not in web012. Replacing too much beats sending a host name.
    A dotted name brings its first label along (db01 for db01.example.com, what
    inventory_hostname_short gives), unless the name is an IP address or that label is a number.
    """

    def __init__(self):
        self._names = set()
        self._regex = None

    @staticmethod
    def _variants(name):
        yield name
        first = name.split('.', 1)[0]
        if first == name or not first or first.isdigit():
            return
        try:
            ipaddress.ip_address(name)
        except ValueError:
            yield first

    def add(self, names):
        new = {v for n in names if n for v in self._variants(str(n))} - self._names
        if new:
            self._names |= new
            self._regex = None

    def __call__(self, text):
        if not text or not self._names:
            return text
        if self._regex is None:
            alternatives = '|'.join(re.escape(n) for n in sorted(self._names, key=len, reverse=True))
            self._regex = re.compile(r'(?<![^\W_])(?:%s)(?![^\W_])' % alternatives, re.IGNORECASE)
        return self._regex.sub(HOST_PLACEHOLDER, text)

    def name(self, text):
        """A display name with the host names taken out; 'ansible' when nothing else is left."""
        cleaned = self(text)
        if not re.search(r'[^\W_]', cleaned.replace(HOST_PLACEHOLDER, '')):
            return 'ansible'
        return cleaned

    def slug(self, text):
        """A slug with the host names taken out, still a valid slug."""
        return self(text).replace(HOST_PLACEHOLDER, 'host')[:128]


class _Summary:
    """The run's recap: per-host counters taken from Ansible's stats."""

    def __init__(self, per_host):
        self.per_host = per_host
        self.hosts = sorted(per_host)
        self.totals = {key: sum(c.get(key, 0) for c in per_host.values()) for key in COUNTERS}
        self.failed = sorted(h for h, c in per_host.items() if c.get('failures'))
        self.unreachable = sorted(h for h, c in per_host.items() if c.get('dark'))
        self.changed = sorted(h for h, c in per_host.items() if c.get('changed'))

    @property
    def bad(self):
        return sorted(set(self.failed) | set(self.unreachable))

    @property
    def success(self):
        return not self.failed and not self.unreachable

    def recap(self):
        t = self.totals
        parts = [f"ok={t['ok']}", f"changed={t['changed']}", f"unreachable={t['dark']}", f"failed={t['failures']}"]
        for key in ('skipped', 'rescued', 'ignored'):
            if t[key]:
                parts.append(f'{key}={t[key]}')
        return ' '.join(parts)

    @staticmethod
    def counters(stats):
        return {key: dict(getattr(stats, key, None) or {}) for key in COUNTERS}

    @classmethod
    def from_stats(cls, stats, before=None):
        """Counters of this playbook only: stats add up across the playbooks of one command."""
        now = cls.counters(stats)
        before = before or {}
        hosts = set(getattr(stats, 'processed', None) or {})
        for values in now.values():
            hosts |= set(values)
        per_host = {}
        for host in hosts:
            counts = {}
            for key in COUNTERS:
                counts[key] = max(0, int(now[key].get(host, 0)) - int(before.get(key, {}).get(host, 0)))
            if any(counts.values()) or not before:
                per_host[str(host)] = counts
        return cls(per_host)


class _Run:
    """What the card shows, fed by the callback events and read by the sender thread."""

    def __init__(self, play_keys, labels, check_mode, hide_hosts, scrubber=None):
        # Reentrant: a SIGTERM handler reads the run on the main thread, maybe while it holds the lock.
        self._lock = threading.RLock()
        self._keys = list(play_keys)
        self._labels = list(labels)
        self._check = check_mode
        self._hide = hide_hosts
        self._scrub = (scrubber or _Scrubber()) if hide_hosts else None
        self._play = 0
        self._play_key = None
        self._task_total = None
        self._started = set()
        self._task = ''
        self._hosts = set()
        self._failed = set()
        self._unreachable = set()
        self.version = 0

    def _index_for(self, key):
        if key is not None and key in self._keys:
            return self._keys.index(key) + 1
        if key is not None and key == self._play_key:
            return self._play  # the next serial batch of the same play
        return self._play + 1

    def index_for(self, key):
        with self._lock:
            return self._index_for(key)

    def play_started(self, key, label, task_total, host_names=()):
        with self._lock:
            index = self._index_for(key)
            while len(self._labels) < index:
                self._labels.append(f'Play {len(self._labels) + 1}')
                self._keys.append(None)
            self._labels[index - 1] = label
            self._play = index
            self._play_key = key
            self._task_total = task_total
            self._started = set()
            self._task = ''
            if self._scrub is not None:
                self._scrub.add(host_names)
            self.version += 1

    def task_started(self, key, name, handler=False):
        with self._lock:
            if not handler:
                self._started.add(key)
            self._task = f'Handler: {name}' if handler else name
            self.version += 1

    def add_hosts(self, names):
        if self._scrub is None:
            return
        with self._lock:
            self._scrub.add(names)

    def host_result(self, host, failed=False, unreachable=False):
        if not host:
            return
        with self._lock:
            before = (len(self._hosts), len(self._failed), len(self._unreachable))
            self._hosts.add(host)
            if failed:
                self._failed.add(host)
            if unreachable:
                self._unreachable.add(host)
            if self._scrub is not None:
                self._scrub.add([host])
            if before != (len(self._hosts), len(self._failed), len(self._unreachable)):
                self.version += 1

    def snapshot(self):
        with self._lock:
            return self.version, self._card()

    def end_card(self, summary):
        with self._lock:
            card = self._card()
            if summary.success:
                card['current_step'] = card['total_steps']
                card['progress'] = 1.0
                card['accent_color'] = 'green'
            else:
                card['current_step'] = max(card['current_step'], 1)
                card['accent_color'] = 'red'
            card['state'] = _one_line(summary.recap(), STATE_MAX)
            card['subtitle'] = _one_line(self._end_subtitle(summary), SUBTITLE_MAX)
            return card

    def interrupted_card(self):
        with self._lock:
            card = self._card()
            card['current_step'] = max(card['current_step'], 1)
            card['accent_color'] = 'orange'
            card['state'] = 'Interrupted'
            return card

    def progress(self):
        """Where a run that never reached its recap stopped, for its notification."""
        with self._lock:
            total = max(len(self._labels), self._play)
            label = self._labels[self._play - 1] if 0 < self._play <= len(self._labels) else ''
            return {
                'play': self._play,
                'plays': total,
                'label': _one_line(self._clean(label), LABEL_MAX),
                'failed': sorted(self._failed),
                'unreachable': sorted(self._unreachable),
            }

    def _clean(self, text):
        if self._scrub is not None:
            return self._scrub(text)
        return text

    def _steps(self):
        count = max(len(self._labels), self._play, 1)
        if count <= MAX_STEPS:
            labels = [_one_line(self._clean(label), LABEL_MAX) for label in self._labels]
            labels += [f'Play {i + 1}' for i in range(len(labels), count)]
            return count, self._play, labels
        step = math.ceil(self._play * MAX_STEPS / count) if self._play else 0
        return MAX_STEPS, step, None

    def _card(self):
        total, step, labels = self._steps()
        progress = 0.0
        if self._task_total:
            progress = min(1.0, max(0, len(self._started) - 1) / self._task_total)
        card = {
            'template': 'steps',
            'progress': round(progress, 3),
            'current_step': step,
            'total_steps': total,
            'step_weights': [1] * total,
            'state': _one_line(self._clean(self._task), STATE_MAX) or 'Starting',
            'subtitle': self._running_subtitle(),
            'icon': ICON,
            'accent_color': 'blue',
        }
        if labels:
            card['step_labels'] = labels
        return card

    def _running_subtitle(self):
        parts = ['Check mode'] if self._check else []
        if self._hosts:
            parts.append(_plural(len(self._hosts), 'host'))
        if self._failed:
            parts.append(f'{len(self._failed)} failed')
        if self._unreachable:
            parts.append(f'{len(self._unreachable)} unreachable')
        return ', '.join(parts) or 'Ansible'

    def _end_subtitle(self, summary):
        if not summary.success:
            if self._hide:
                parts = []
                if summary.failed:
                    parts.append(f"{_plural(len(summary.failed), 'host')} failed")
                if summary.unreachable:
                    noun = '' if summary.failed else f" {'host' if len(summary.unreachable) == 1 else 'hosts'}"
                    parts.append(f'{len(summary.unreachable)}{noun} unreachable')
                return ', '.join(parts)
            parts = []
            if summary.failed:
                parts.append('Failed: ' + _join_hosts(summary.failed, SUBTITLE_MAX))
            if summary.unreachable:
                parts.append('Unreachable: ' + _join_hosts(summary.unreachable, SUBTITLE_MAX))
            return '; '.join(parts)
        count = _plural(len(summary.hosts), 'host')
        if self._check:
            if summary.changed:
                return f"Check mode, {_plural(len(summary.changed), 'host')} would change"
            return f'Check mode, no changes on {count}'
        return count


def build_notification(name, thread, check_mode, notify_on, summary, hide_hosts):
    """The end-of-run notification, or None when notify_on does not ask for one."""
    notify_on = set(notify_on)
    if 'never' in notify_on:
        return None
    every = 'always' in notify_on
    bad = summary.bad
    if bad and ('failed' in notify_on or every):
        title = f"{name} failed on {_plural(len(bad), 'host')}"
    elif summary.changed and ('changed' in notify_on or every):
        hosts = _plural(len(summary.changed), 'host')
        title = f'{name}: {hosts} would change' if check_mode else f'{name} changed {hosts}'
    elif every:
        title = f'{name} finished'
    else:
        return None
    lines = []
    if hide_hosts:
        counts = [(len(summary.failed), 'failed'), (len(summary.unreachable), 'unreachable'),
                  (len(summary.changed), 'would change' if check_mode else 'changed')]
        parts = []
        for count, word in counts:
            if count:
                parts.append(f"{_plural(count, 'host')} {word}" if not parts else f'{count} {word}')
        if parts:
            lines.append(', '.join(parts))
    else:
        if summary.failed:
            lines.append('Failed: ' + _join_hosts(summary.failed, HOST_LIST_BYTES, _utf8_len))
        if summary.unreachable:
            lines.append('Unreachable: ' + _join_hosts(summary.unreachable, HOST_LIST_BYTES, _utf8_len))
        if summary.changed:
            label = 'Would change: ' if check_mode else 'Changed: '
            lines.append(label + _join_hosts(summary.changed, HOST_LIST_BYTES, _utf8_len))
    lines.append(f"{summary.recap()} on {_plural(len(summary.hosts), 'host')}")
    return _notification(title, lines, thread, check_mode)


def build_stopped_notification(name, thread, check_mode, notify_on, progress, hide_hosts):
    """The notification for a run that ended without a recap: Ctrl-C, an Ansible error, a crash.

    Such a run counts as failed, so notify_on failed or always asks for it.
    """
    notify_on = set(notify_on)
    if 'never' in notify_on or not notify_on & {'failed', 'always'}:
        return None
    lines = []
    if progress['play']:
        where = f"Stopped in play {progress['play']} of {progress['plays']}"
        lines.append(f"{where}: {progress['label']}" if progress['label'] else where)
    else:
        lines.append('Stopped before the first play')
    failed, unreachable = progress['failed'], progress['unreachable']
    if hide_hosts:
        parts = []
        if failed:
            parts.append(f"{_plural(len(failed), 'host')} failed")
        if unreachable:
            parts.append(f"{_plural(len(unreachable), 'host')} unreachable")
        if parts:
            lines.append(', '.join(parts) + ' before that')
    else:
        if failed:
            lines.append('Failed before that: ' + _join_hosts(failed, HOST_LIST_BYTES, _utf8_len))
        if unreachable:
            lines.append('Unreachable before that: ' + _join_hosts(unreachable, HOST_LIST_BYTES, _utf8_len))
    return _notification(f'{name} did not finish', lines, thread, check_mode)


def _notification(title, lines, thread, check_mode):
    if check_mode:
        lines = lines + ['Check mode']
    return {
        'title': _cut_bytes(title[:TITLE_MAX], TITLE_BYTES),
        'body': _cut_bytes('\n'.join(lines), BODY_BYTES),
        'source': 'ansible',
        'source_display_name': 'Ansible',
        'thread_id': thread[:128],
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to wherever it points: refuse them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Api:
    """Plain urllib client. send() never raises and never puts the key in what it returns."""

    def __init__(self, base_url, api_key, timeout):
        self._base = base_url.rstrip('/')
        self._key = api_key
        self._timeout = timeout
        # Proxies come from the environment (HTTPS_PROXY, NO_PROXY) only. The macOS system proxy
        # lookup goes through Objective-C, which aborts in processes forked after it ran.
        proxies = urllib.request.ProxyHandler(urllib.request.getproxies_environment())
        self._opener = urllib.request.build_opener(proxies, _NoRedirect)
        self.host = urllib.parse.urlsplit(self._base).netloc or self._base

    def redact(self, text):
        text = str(text)
        if self._key:
            text = text.replace(self._key, '<redacted>')
        return text

    def send(self, method, path, body):
        try:
            return self._send(method, path, body)
        except Exception as exc:  # pylint: disable=broad-except
            return 0, exc.__class__.__name__

    def _send(self, method, path, body):
        data = None if body is None else json.dumps(body, separators=(',', ':')).encode('utf-8')
        request = urllib.request.Request(self._base + path, data=data, method=method)
        request.add_header('Authorization', 'Bearer ' + self._key)
        if data is not None:
            request.add_header('Content-Type', 'application/merge-patch+json' if method == 'PATCH' else 'application/json')
        request.add_header('Accept', 'application/json')
        request.add_header('User-Agent', USER_AGENT)
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                response.read(65536)
                return response.getcode(), ''
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, self._problem(exc)
            finally:
                exc.close()
        except (socket.timeout, TimeoutError):
            return 0, f'{self.host} timed out'
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                return 0, f'{self.host} timed out'
            reason = getattr(exc.reason, 'strerror', None) or exc.reason
            return 0, f'could not reach {self.host}: {self.redact(reason)}'
        except OSError as exc:
            return 0, f'could not reach {self.host}: {self.redact(exc.strerror or exc.__class__.__name__)}'

    def _problem(self, exc):
        try:
            problem = json.loads(exc.read(4096).decode('utf-8', 'replace'))
            detail = problem.get('detail') or problem.get('title') or ''
        except Exception:  # pylint: disable=broad-except
            detail = ''
        return self.redact(_one_line(detail, 200))


class _Sender:
    """Talks to the API from one background thread so the playbook never waits on the network.

    The card is read through card(), which returns (version, content). An update goes out only
    when the version moved and the content differs from the last one sent, so intermediate states
    are dropped instead of queued, and the gap between two updates grows as the run goes on
    (SPACING). An unchanged card is resent once per KEEPALIVE so a long task does not look like a
    dead run to the server. Every Live Activity request counts against the budget (max_updates),
    and one is always kept for the end. finish() hands over the end card and the notification,
    which are always kept. The notification goes first: when the API is slow, the bounded wait at
    the end cuts the card's end rather than the alert.

    Only the start says state ongoing. On an activity the user swiped away (preempted on the
    server) that would start the card again, so later updates leave the state out and the server
    refuses them instead. After a 429 the end would be refused too, so it goes out as a DELETE,
    which the quota does not count, and the card does not stay up as a running playbook.
    """

    def __init__(self, api, card, interval, create_body=None, budget=DEFAULT_MAX_UPDATES, clock=time.monotonic):
        self._api = api
        self._card = card
        self._interval = interval
        self._budget = max(MIN_UPDATES, budget)
        self._clock = clock
        self._cond = threading.Condition()
        self._create_body = create_body
        self._path = f"/activities/{urllib.parse.quote(create_body['slug'])}" if create_body else None
        self._activity = 'pending' if create_body else 'off'   # pending, live, dead, off
        self._calls = 0
        self._create_tries = 0
        self._next_create = 0.0
        self._updates = 0
        self._updates_stopped = False
        self._quota_refused = False
        self._next_update = 0.0
        self._last_update = 0.0
        self._sent_version = None
        self._sent_card = None
        self._finishing = False
        self._end_card = None
        self._end_sent = False
        self._delete_sent = False
        self._notification = None
        self._notify_sent = False
        self._disabled = False
        self._warned = False
        self._wake = False
        self._messages = []
        self._thread = None

    # main thread side

    def start(self):
        self._thread = threading.Thread(target=self._loop, name='pushward-callback', daemon=True)
        self._thread.start()

    def finish(self, end_card=None, notification=None):
        with self._cond:
            if self._finishing:
                return
            self._finishing = True
            self._end_card = end_card
            self._notification = notification
            self._wake = True
            self._cond.notify_all()

    def abort(self):
        with self._cond:
            self._disabled = True
            self._wake = True
            self._cond.notify_all()

    def wait(self, timeout):
        """Wait for the end and the notification; True when everything went out in time."""
        if self._thread is None:
            while self.step() is not None:
                pass
            return True
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def take_messages(self):
        with self._cond:
            messages, self._messages = self._messages, []
        return messages

    def warn(self, text):
        with self._cond:
            self._warn(text)

    @property
    def has_messages(self):
        return bool(self._messages)

    # worker side

    def _loop(self):
        try:
            while True:
                wait = self.step()
                if wait is None:
                    break
                if wait > 0:
                    with self._cond:
                        if not self._wake:
                            self._cond.wait(wait)
                        self._wake = False
        except Exception as exc:  # pylint: disable=broad-except
            self.warn(f'PushWard: stopped after an internal error ({exc.__class__.__name__})')

    def step(self):
        """Send at most one request. Returns seconds until the next look, or None when done."""
        with self._cond:
            action = self._next(self._clock())
        if not isinstance(action, tuple):
            return action
        kind, method, path, body, sent = action
        try:
            status, detail = self._api.send(method, path, body)
        except Exception as exc:  # pylint: disable=broad-except
            status, detail = 0, exc.__class__.__name__
        with self._cond:
            self._result(kind, status, detail, self._clock(), sent)
        return 0.0

    def _room(self, calls):
        return self._calls + calls <= self._budget

    def _gap(self):
        """Seconds from the last update to the next one: longer the more updates went out."""
        step = SPACING[min(max(self._updates - 1, 0), len(SPACING) - 1)]
        return min(self._interval * step, max(self._interval, MAX_GAP))

    def _call(self, kind, method, body, sent=None):
        if kind != 'delete':
            self._calls += 1
        return (kind, method, self._path if kind != 'create' else '/activities', body, sent)

    def _next(self, now):
        if self._disabled:
            return None
        if self._finishing and self._notification is not None and not self._notify_sent:
            self._notify_sent = True
            return ('notify', 'POST', '/notifications', self._notification, None)
        if self._activity == 'pending':
            due = self._create_tries == 0 or (not self._finishing and self._create_tries < CREATE_TRIES and now >= self._next_create)
            # A create is worth its call only with room left for the start and the end.
            if due and self._room(3):
                self._create_tries += 1
                return self._call('create', 'POST', self._create_body)
            if self._finishing or self._create_tries >= CREATE_TRIES or not self._room(3):
                self._activity = 'dead'
            else:
                return max(0.0, self._next_create - now)
        if self._activity == 'live':
            if self._updates == 0 and not self._updates_stopped:
                # The start is sent even when finishing: a new activity starts out ended on the
                # server, and only an ongoing update puts the card on the phone.
                version, card = self._card()
                return self._call('update', 'PATCH', {'state': 'ongoing', 'content': card}, (version, card))
            if not self._updates_stopped and not self._finishing:
                if now >= self._next_update:
                    version, card = self._card()
                    changed = version != self._sent_version and card != self._sent_card
                    if changed or now - self._last_update >= KEEPALIVE:
                        if self._room(2):  # this one and the end
                            return self._call('update', 'PATCH', {'content': card}, (version, card))
                        self._updates_stopped = True
                        self._messages.append((3, f'PushWard: {self._calls} of {self._budget} Live Activity '
                                                  'requests (max_updates) used, the card waits for the end of the run'))
                    else:
                        self._sent_version = version
                        self._next_update = now + min(RECHECK, self._gap())
                if not self._updates_stopped:
                    return max(0.0, self._next_update - now)
            if self._finishing and self._end_card is not None and not self._end_sent:
                self._end_sent = True
                if not self._quota_refused:
                    return self._call('end', 'PATCH', {'state': 'ended', 'content': self._end_card})
            if self._finishing and self._quota_refused and self._end_sent and not self._delete_sent:
                self._delete_sent = True
                return self._call('delete', 'DELETE', None)
        if not self._finishing:
            return 3600.0
        return None

    def _describe(self, status, detail):
        detail = self._api.redact(detail)
        if not status:
            return detail or 'no response'
        return f'HTTP {status}: {detail}' if detail else f'HTTP {status}'

    def _warn(self, text):
        text = self._api.redact(text)
        if self._warned:
            self._messages.append((3, text))
        else:
            self._warned = True
            self._messages.append((0, text))

    def _result(self, kind, status, detail, now, sent):
        ok = 200 <= status < 300
        why = self._describe(status, detail)
        if status == 401:
            self._disabled = True
            self._warn(f'PushWard: the API key was refused ({why}); nothing more is sent for this run')
            return
        if kind == 'create':
            if ok:
                self._activity = 'live'
            elif status == 0 or status >= 500:
                self._next_create = now + self._interval
                self._warn(f'PushWard: could not start the Live Activity ({why})')
            else:
                self._activity = 'dead'
                self._warn(f'PushWard: no Live Activity for this run ({why})')
        elif kind == 'update':
            self._updates += 1
            self._next_update = now + self._gap()
            self._last_update = now
            if ok:
                self._sent_version, self._sent_card = sent
            elif status == 429:
                self._updates_stopped = True
                self._quota_refused = True
                self._warn(f'PushWard: Live Activity updates stopped for this run ({why}); the card is removed at the end')
            elif status in (403, 404):
                self._activity = 'dead'
                self._warn(f'PushWard: Live Activity updates stopped for this run ({why})')
            elif status == 422 and 'preempted' in str(detail).lower():
                # Swiped away on the phone, or evicted for another activity: leave it be.
                self._updates_stopped = True
                self._messages.append((3, 'PushWard: the Live Activity was swiped away or made room for another one, '
                                          'no more updates for this run'))
            elif 400 <= status < 500:
                self._updates_stopped = True
                self._warn(f'PushWard: Live Activity updates stopped for this run ({why})')
            else:
                self._warn(f'PushWard: a Live Activity update failed ({why})')
        elif kind == 'end' and status == 429:
            self._quota_refused = True
            self._warn(f'PushWard: could not end the Live Activity ({why}), removing it instead')
        elif kind in ('end', 'delete') and not ok:
            self._warn(f'PushWard: could not end the Live Activity ({why})')
        elif kind == 'notify' and not ok:
            self._warn(f'PushWard: the notification was not sent ({why})')


def _guarded(method):
    """No exception from this plugin reaches Ansible: the first one disables it with one warning."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if self._broken:  # pylint: disable=protected-access
            return None
        try:
            return method(self, *args, **kwargs)
        except Exception as exc:  # pylint: disable=broad-except
            self._fail(exc)  # pylint: disable=protected-access
        return None

    return wrapper


class CallbackModule(CallbackBase):
    """Show a playbook run as a PushWard Live Activity and notify when hosts fail."""

    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'notification'
    CALLBACK_NAME = 'maclucky.pushward.pushward'
    CALLBACK_NEEDS_ENABLED = True

    # Seams for the unit tests.
    api_class = _Api
    start_threads = True
    clock = staticmethod(time.monotonic)
    stop_signals = STOP_SIGNALS

    def __init__(self, display=None, options=None):
        self._broken = False
        self._options_error = None
        self._said = set()
        self._secret = None
        self._run = None
        self._sender = None
        self._settings = None
        self._stats_before = None
        self._exit_hook = False
        self._signals_caught = False
        self._pid = os.getpid()
        self._pending_interrupt = False
        self._inventory = None
        self._inventory_size = 0
        self._notify_on = set()
        self._check_mode = False
        self._name = 'ansible'
        self._thread_id = 'ansible'
        super().__init__(display=display, options=options)

    def set_options(self, task_keys=None, var_options=None, direct=None):
        try:
            super().set_options(task_keys=task_keys, var_options=var_options, direct=direct)
            self._options_error = None
        except Exception as exc:  # pylint: disable=broad-except
            self._options_error = exc.__class__.__name__ + ': ' + str(exc)

    # helpers

    def _redact(self, text):
        text = str(text)
        if self._secret:
            text = text.replace(self._secret, '<redacted>')
        return text

    def _say_once(self, key, text):
        if key not in self._said:
            self._said.add(key)
            self._display.warning(self._redact(text))

    def _fail(self, exc):
        self._broken = True
        sender, self._sender = self._sender, None
        if sender is not None:
            sender.abort()
        detail = self._redact(_one_line(f'{exc.__class__.__name__}: {exc}', 300))
        self._say_once('internal', f'PushWard: callback disabled after an internal error ({detail})')

    def _flush_messages(self):
        sender = self._sender
        if sender is None or not sender.has_messages:
            return
        self._show(sender.take_messages())

    def _show(self, messages):
        for level, text in messages:
            text = self._redact(text)
            if level == 0:
                self._display.warning(text)
            else:
                self._display.vvv(text)

    def _option(self, name, default=None):
        try:
            value = self.get_option(name)
        except KeyError:
            return default
        return default if value is None else value

    def _read_settings(self):
        if self._options_error:
            self._say_once('options', f'PushWard: callback disabled, its settings are invalid ({self._redact(self._options_error)})')
            return None
        key = str(self._option('api_key', '') or '').strip()
        if not key:
            self._say_once('nokey', 'PushWard: no API key, nothing is sent (set PUSHWARD_API_TOKEN or api_key in [callback_pushward])')
            return None
        self._secret = key
        if not key.isprintable() or any(ch.isspace() for ch in key):
            self._say_once('badkey', 'PushWard: the API key contains spaces or control characters, nothing is sent')
            return None
        url = str(self._option('api_url', DEFAULT_API_URL) or DEFAULT_API_URL).strip()
        if not _url_allowed(url):
            self._say_once('badurl', 'PushWard: api_url must start with https:// (http:// only for localhost), nothing is sent')
            return None
        # Ansible's config manager already refused any activity or notify_on value outside the
        # documented choices (set_options failed above), so both are known values here.
        activity = self._option('activity', 'always')
        notify_on = set(self._option('notify_on', ['failed']))
        try:
            interval = min(MAX_INTERVAL, max(MIN_INTERVAL, int(self._option('update_interval', DEFAULT_INTERVAL))))
        except (TypeError, ValueError):
            interval = DEFAULT_INTERVAL
        try:
            budget = max(MIN_UPDATES, int(self._option('max_updates', DEFAULT_MAX_UPDATES)))
        except (TypeError, ValueError):
            budget = DEFAULT_MAX_UPDATES
        try:
            timeout = min(60.0, max(1.0, float(self._option('timeout', 5))))
        except (TypeError, ValueError):
            timeout = 5.0
        return {
            'key': key,
            'url': url,
            'activity': activity,
            'notify_on': notify_on,
            'name': self._option('name'),
            'slug': self._option('slug'),
            'hide_hosts': bool(self._option('hide_hosts', False)),
            'interval': interval,
            'max_updates': budget,
            'timeout': timeout,
        }

    def _close_run(self, end_card, notification, bound=None, quiet=False):
        sender, self._sender = self._sender, None
        self._run = None
        self._inventory = None
        if sender is None:
            return
        sender.finish(end_card, notification)
        if bound is None:
            # Room for a request already on its way and then the notification, which goes next.
            timeout = self._settings['timeout'] if self._settings else 5
            bound = 2 * timeout + 2
        try:
            if not sender.wait(bound):
                sender.warn(f'PushWard: gave up waiting for the API after {bound:g}s')
        except KeyboardInterrupt:
            # Ctrl-C during the wait: the run is over and its exit code stands. A playbook that
            # would follow in the same command is interrupted at its start instead.
            self._pending_interrupt = True
        if not quiet:
            self._show(sender.take_messages())

    def _close_stopped_run(self, bound=None, quiet=False):
        """End a run that never got its recap: the card as Interrupted, the notification as failed."""
        run = self._run
        notification = build_stopped_notification(self._name, self._thread_id, self._check_mode, self._notify_on,
                                                  run.progress(), self._settings['hide_hosts'])
        self._close_run(run.interrupted_card(), notification, bound, quiet)

    def _on_exit(self):
        """Ctrl-C and errors skip v2_playbook_on_stats: still end the card and say so."""
        try:
            if os.getpid() == self._pid and self._sender is not None and self._run is not None and not self._broken:
                self._close_stopped_run()
        except Exception:  # pylint: disable=broad-except
            pass

    def _catch_stop_signals(self):
        """SIGTERM and SIGHUP skip atexit, so they get a handler that ends the run first.

        It wraps whatever handles the signal at playbook start (ansible-core's task queue manager
        for SIGTERM, the default for SIGHUP) and hands the signal on to it, so Ansible stops the way
        it would have. An ignored signal stays ignored.
        """
        if self._signals_caught:
            return
        self._signals_caught = True
        if threading.current_thread() is not threading.main_thread():
            return
        self._pid = os.getpid()
        for name in self.stop_signals:
            signum = getattr(signal, name, None)
            if signum is None:
                continue
            try:
                previous = signal.getsignal(signum)
                if previous is None or previous == signal.SIG_IGN:
                    continue
                signal.signal(signum, functools.partial(self._on_stop_signal, previous))
            except (ValueError, OSError, RuntimeError):
                continue

    def _on_stop_signal(self, previous, signum, frame):
        try:
            signal.signal(signum, previous)  # a second signal goes straight through
        except (ValueError, OSError, RuntimeError):
            pass
        if os.getpid() == self._pid:
            try:
                if self._sender is not None and self._run is not None and not self._broken:
                    self._close_stopped_run(bound=SIGNAL_WAIT, quiet=True)
            except Exception:  # pylint: disable=broad-except
                pass
        if callable(previous):
            previous(signum, frame)
        else:
            os.kill(os.getpid(), signum)

    def _refresh_hosts(self):
        """Hosts that add_host or refresh_inventory brought in are host names from the next task on."""
        inventory = self._inventory
        if inventory is None or self._run is None:
            return
        try:
            hosts = inventory.hosts
            if len(hosts) != self._inventory_size:
                self._inventory_size = len(hosts)
                self._run.add_hosts([str(name) for name in hosts])
        except Exception:  # pylint: disable=broad-except
            pass

    # events

    @_guarded
    def v2_playbook_on_start(self, playbook):
        if self._pending_interrupt:
            self._pending_interrupt = False
            raise KeyboardInterrupt
        if self._sender is not None and self._run is not None:
            self._close_stopped_run()
        settings = self._read_settings()
        if settings is None:
            return
        self._settings = settings
        check_mode = bool(context.CLIARGS.get('check', False))
        notify_on = set() if 'never' in settings['notify_on'] else settings['notify_on']
        activity = settings['activity'] == 'always' or (settings['activity'] == 'apply' and not check_mode)
        if not activity and not notify_on:
            return

        try:
            plays = list(playbook.get_plays())
        except Exception:  # pylint: disable=broad-except
            plays = []
        keys = [getattr(p, '_uuid', None) for p in plays]
        labels = [_play_label(p, i + 1, settings['hide_hosts']) for i, p in enumerate(plays)]

        # With hide_hosts every name and slug sent below goes through the scrubber first, since a
        # playbook is often named after the host it manages.
        scrub = None
        if settings['hide_hosts']:
            scrub = _Scrubber()
            if plays:
                scrub.add(_inventory_hosts(plays[0]))

        file_name = str(getattr(playbook, '_file_name', '') or '')
        stem = os.path.splitext(os.path.basename(file_name))[0]
        if not stem or stem.startswith('__adhoc'):
            stem = 'ansible'
        name = settings['name'] or stem
        if scrub is not None:
            stem, name = scrub.name(stem), scrub.name(name)
        name = _one_line(name, NAME_MAX) or 'ansible'

        slug = settings['slug']
        if slug and not SLUG_RE.match(str(slug)):
            self._say_once('slug', 'PushWard: slug may hold letters, digits, - and _ (up to 128), using a generated one')
            slug = None
        if slug and scrub is not None:
            slug = scrub.slug(str(slug))
        if not slug:
            stem_part = _slug_part(stem)
            slug = f"ansible-{'' if stem_part == 'ansible' else stem_part + '-'}{secrets.token_hex(3)}"

        self._run = _Run(keys, labels, check_mode, settings['hide_hosts'], scrub)
        self._notify_on = notify_on
        self._check_mode = check_mode
        self._name = name
        part = _slug_part(name)
        self._thread_id = 'ansible' if part == 'ansible' else f'ansible-{part}'
        create = None
        if activity:
            create = {'slug': str(slug), 'name': name, 'ended_ttl': ENDED_TTL, 'stale_ttl': STALE_TTL}
        api = self.api_class(settings['url'], settings['key'], settings['timeout'])
        self._sender = _Sender(api, self._run.snapshot, settings['interval'], create, settings['max_updates'],
                               clock=self.clock)
        if self.start_threads:
            self._sender.start()
        self._display.vvv(f"PushWard: reporting to {api.host}, activity {create['slug'] if create else 'off'}")
        if not self._exit_hook:
            self._exit_hook = True
            atexit.register(self._on_exit)
        self._catch_stop_signals()

    @_guarded
    def v2_playbook_on_play_start(self, play):
        if self._run is None:
            return
        self._flush_messages()
        hide = self._settings['hide_hosts']
        key = getattr(play, '_uuid', None)
        label = _play_label(play, self._run.index_for(key), hide)
        hosts = ()
        if hide:
            self._inventory = _inventory_of(play)
            hosts = _inventory_hosts(play)
            self._inventory_size = len(hosts)
        self._run.play_started(key, label, _count_tasks(play), hosts)

    def _task_start(self, task, handler):
        if self._run is None:
            return
        self._flush_messages()
        self._refresh_hosts()
        if _is_hidden(task):
            name = HIDDEN_TASK
        else:
            try:
                name = task.get_name()
            except Exception:  # pylint: disable=broad-except
                name = getattr(task, 'name', '') or getattr(task, 'action', '') or 'Task'
        key = getattr(task, '_uuid', None) or id(task)
        self._run.task_started(key, str(name), handler=handler)

    @_guarded
    def v2_playbook_on_task_start(self, task, is_conditional):
        self._task_start(task, handler=False)

    @_guarded
    def v2_playbook_on_handler_task_start(self, task):
        self._task_start(task, handler=True)

    @_guarded
    def v2_runner_on_ok(self, result):
        if self._run is not None:
            self._run.host_result(_host_name(result))
            if self._settings['hide_hosts']:
                self._run.add_hosts(_added_hosts(result))

    @_guarded
    def v2_runner_on_skipped(self, result):
        if self._run is not None:
            self._run.host_result(_host_name(result))

    # ansible-core calls these for a failure that ignore_errors or a rescue section catches and for
    # an unreachable host under ignore_unreachable too. The recap does not count those as failed
    # or unreachable, so neither does the card.

    @_guarded
    def v2_runner_on_failed(self, result, ignore_errors=False):
        if self._run is not None:
            failed = not ignore_errors and not _caught_by_rescue(_result_task(result))
            self._run.host_result(_host_name(result), failed=failed)

    @_guarded
    def v2_runner_on_unreachable(self, result):
        if self._run is not None:
            ignored = bool(getattr(_result_task(result), 'ignore_unreachable', False))
            self._run.host_result(_host_name(result), unreachable=IGNORED_UNREACHABLE_COUNTS or not ignored)

    @_guarded
    def v2_playbook_on_stats(self, stats):
        before, self._stats_before = self._stats_before, _Summary.counters(stats)
        if self._run is None or self._sender is None:
            return
        summary = _Summary.from_stats(stats, before)
        notification = build_notification(self._name, self._thread_id, self._check_mode, self._notify_on,
                                          summary, self._settings['hide_hosts'])
        self._close_run(self._run.end_card(summary), notification)
