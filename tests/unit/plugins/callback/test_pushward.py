# Copyright (c) 2026 mac-lucky
# MIT License (see LICENSE or https://opensource.org/license/mit)

from __future__ import annotations

import itertools
import json
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ansible import context
from ansible.module_utils.common.collections import ImmutableDict

from ansible_collections.maclucky.pushward.plugins.callback import pushward as pw

KEY = 'hlk_unit_test_key_3f9a1c77d2'
_ids = itertools.count(1)


class FakeDisplay:
    verbosity = 0

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return record

    @property
    def warnings(self):
        return [args[0] for name, args, _kw in self.calls if name == 'warning']

    def text(self):
        return repr(self.calls)


class FakeApi:
    """Stands in for pw._Api: records requests and answers with canned statuses."""

    host = 'api.test'

    def __init__(self, statuses=None):
        self.calls = []
        self.times = []
        self.clock = None
        self.statuses = statuses or {}
        self.key = None

    def redact(self, text):
        text = str(text)
        return text.replace(self.key, '<redacted>') if self.key else text

    def send(self, method, path, body):
        self.calls.append((method, path, json.loads(json.dumps(body))))
        self.times.append(self.clock() if self.clock else None)
        kind = self.kind(method, path, body)
        answer = self.statuses.get(kind, 200)
        if callable(answer):
            answer = answer()
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, tuple):
            return answer
        return answer, ''

    @staticmethod
    def kind(method, path, body):
        if path == '/notifications':
            return 'notify'
        if method == 'POST':
            return 'create'
        if method == 'DELETE':
            return 'delete'
        return 'end' if body.get('state') == 'ended' else 'update'

    def of(self, kind):
        return [body for method, path, body in self.calls if self.kind(method, path, body) == kind]

    def kinds(self):
        return [self.kind(m, p, b) for m, p, b in self.calls]


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeTask:
    def __init__(self, name, no_log=False, ignore_unreachable=False, action='debug'):
        self.name = name
        self.no_log = no_log
        self.ignore_unreachable = ignore_unreachable
        self.action = action
        self._uuid = f'task-{next(_ids)}'

    def get_name(self):
        return self.name


class FakeInventory:
    def __init__(self, hosts):
        self.hosts = {h: object() for h in hosts}


class FakeVariableManager:
    def __init__(self, hosts):
        self._inventory = FakeInventory(hosts)


class FakePlay:
    def __init__(self, name, tasks=(), hosts='all', inventory=()):
        self.name = name
        self.hosts = hosts
        self.gather_facts = False
        self.tasks = list(tasks)
        self._uuid = f'play-{next(_ids)}'
        self._vm = FakeVariableManager(inventory)

    def compile(self):
        return list(self.tasks)

    def get_variable_manager(self):
        return self._vm


class FakePlaybook:
    def __init__(self, path, plays):
        self._file_name = path
        self._plays = plays

    def get_plays(self):
        return list(self._plays)


class FakeHost:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


class FakeResult:
    def __init__(self, host, task=None, result=None):
        self.host = FakeHost(host)
        if task is not None:
            self.task = task
        if result is not None:
            self.result = result


class FakeStats:
    def __init__(self, **per_host):
        self.processed = {}
        for key in pw.COUNTERS:
            setattr(self, key, {})
        for host, counts in per_host.items():
            self.processed[host] = 1
            for key, value in counts.items():
                getattr(self, key)[host] = value


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(pw.atexit, 'register', lambda func: None)
    monkeypatch.setattr(pw.CallbackModule, 'stop_signals', ())
    monkeypatch.setattr(context, 'CLIARGS', ImmutableDict(check=False))


def make_callback(monkeypatch, check=False, statuses=None, api=None, **options):
    monkeypatch.setattr(context, 'CLIARGS', ImmutableDict(check=check))
    display = FakeDisplay()
    cb = pw.CallbackModule(display=display)
    settings = {
        'api_key': KEY,
        'api_url': 'https://api.test',
        'activity': 'always',
        'notify_on': ['failed'],
        'name': None,
        'slug': None,
        'hide_hosts': False,
        'update_interval': 10,
        'max_updates': 12,
        'timeout': 5,
    }
    settings.update(options)
    cb._plugin_options = settings
    fake = api if api is not None else FakeApi(statuses)

    def factory(url, key, timeout):
        if isinstance(fake, FakeApi):
            fake.key = key
            return fake
        return pw._Api(url, key, timeout)

    cb.api_class = factory
    cb.start_threads = False
    clock = FakeClock()
    cb.clock = clock
    if isinstance(fake, FakeApi):
        fake.clock = clock
    return cb, fake, display, clock


def pump(cb):
    """Let the sender do everything it would do right now."""
    for _i in range(50):
        wait = cb._sender.step()
        if wait is None or wait > 0:
            return


def two_play_book():
    deploy = FakePlay('Deploy app', tasks=[FakeTask(f't{i}') for i in range(4)])
    verify = FakePlay('Verify', tasks=[FakeTask('curl'), FakeTask('check')])
    return FakePlaybook('/srv/playbooks/site.yml', [deploy, verify]), deploy, verify


def run_ok(cb, play, hosts):
    cb.v2_playbook_on_play_start(play)
    for task in play.tasks:
        cb.v2_playbook_on_task_start(task, False)
        for host in hosts:
            cb.v2_runner_on_ok(FakeResult(host))


# payloads


def test_start_creates_the_activity_then_sets_it_ongoing(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)

    assert api.kinds() == ['create', 'update']
    create = api.of('create')[0]
    assert create['name'] == 'site'
    assert create['slug'].startswith('ansible-site-') and pw.SLUG_RE.match(create['slug'])
    assert create['ended_ttl'] == pw.ENDED_TTL and create['stale_ttl'] == pw.STALE_TTL
    method, path, start = api.calls[1]
    assert method == 'PATCH' and path == f"/activities/{create['slug']}"
    assert start['state'] == 'ongoing'
    content = start['content']
    assert content['template'] == 'steps'
    assert content['total_steps'] == 2
    assert content['step_labels'] == ['Deploy app', 'Verify']
    assert content['step_weights'] == [1, 1]
    assert content['current_step'] == 1
    assert content['progress'] == 0.0
    assert content['icon'] == 'mdi:server-network'
    assert display.warnings == []


def test_update_follows_plays_and_task_progress(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)
    for task in deploy.tasks[:3]:
        cb.v2_playbook_on_task_start(task, False)
        cb.v2_runner_on_ok(FakeResult('web1'))
    clock.advance(10)
    pump(cb)
    content = api.of('update')[-1]['content']
    assert content['current_step'] == 1
    assert content['progress'] == 0.5  # two of four tasks done, the third running
    assert content['state'] == 't2'
    assert content['subtitle'] == '1 host'

    cb.v2_playbook_on_play_start(verify)
    cb.v2_playbook_on_task_start(verify.tasks[0], False)
    clock.advance(20)  # the gap doubles after the first update
    pump(cb)
    content = api.of('update')[-1]['content']
    assert content['current_step'] == 2
    assert content['progress'] == 0.0
    assert content['state'] == 'curl'


def test_unknown_task_count_sends_no_bar(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    play = FakePlay('Dynamic', tasks=[FakeTask('a')])
    monkeypatch.setattr(pw, '_count_tasks', lambda p: None)
    cb.v2_playbook_on_start(FakePlaybook('dyn.yml', [play]))
    cb.v2_playbook_on_play_start(play)
    for _i in range(5):
        cb.v2_playbook_on_task_start(FakeTask('x'), False)
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['progress'] == 0.0


def test_end_is_green_when_every_host_succeeded(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1', 'web2'])
    run_ok(cb, verify, ['web1', 'web2'])
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 6, 'changed': 2}, web2={'ok': 6}))

    assert api.kinds() == ['create', 'update', 'end']
    end = api.of('end')[0]
    assert end['state'] == 'ended'
    content = end['content']
    assert content['accent_color'] == 'green'
    assert content['current_step'] == 2 and content['progress'] == 1.0
    assert content['state'] == 'ok=12 changed=2 unreachable=0 failed=0'
    assert content['subtitle'] == '2 hosts'


def test_end_is_red_and_names_failed_hosts(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_playbook_on_task_start(deploy.tasks[0], False)
    cb.v2_runner_on_ok(FakeResult('web1'))
    cb.v2_runner_on_failed(FakeResult('web2'))
    cb.v2_runner_on_unreachable(FakeResult('db1'))
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 1}, web2={'failures': 1}, db1={'dark': 1}))

    end = api.of('end')[0]['content']
    assert end['accent_color'] == 'red'
    assert end['current_step'] == 1
    assert end['state'] == 'ok=1 changed=0 unreachable=1 failed=1'
    assert end['subtitle'] == 'Failed: web2; Unreachable: db1'


def test_failure_notification(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 3, 'changed': 1}, web2={'ok': 1, 'failures': 1}, db1={'dark': 1}))

    kinds = api.kinds()
    assert kinds.index('notify') < kinds.index('end')  # the alert goes out before the card's end
    note = api.of('notify')[0]
    assert note['title'] == 'site failed on 2 hosts'
    assert note['body'].splitlines() == [
        'Failed: web2',
        'Unreachable: db1',
        'Changed: web1',
        'ok=4 changed=1 unreachable=1 failed=1 on 3 hosts',
    ]
    assert note['source'] == 'ansible'
    assert note['thread_id'] == 'ansible-site'


def test_ignored_errors_do_not_count_as_failed(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_runner_on_failed(FakeResult('web1'), ignore_errors=True)
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['subtitle'] == '1 host'


# coalescing


def test_a_burst_of_events_costs_at_most_a_couple_of_requests(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    play = FakePlay('Big', tasks=[FakeTask(f'task {i}') for i in range(100)])
    cb.v2_playbook_on_start(FakePlaybook('big.yml', [play]))
    cb.v2_playbook_on_play_start(play)
    for task in play.tasks:
        cb.v2_playbook_on_task_start(task, False)
        for host in ('a', 'b', 'c'):
            cb.v2_runner_on_ok(FakeResult(host))
        clock.advance(0.01)
        pump(cb)
    assert len(api.calls) <= 2
    assert api.kinds() == ['create', 'update']

    clock.advance(10)
    pump(cb)
    assert api.kinds() == ['create', 'update', 'update']
    assert api.of('update')[-1]['content']['state'] == 'task 99'


def test_nothing_is_sent_while_the_card_stays_the_same(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_playbook_on_task_start(deploy.tasks[0], False)
    pump(cb)
    for _i in range(10):
        clock.advance(30)
        cb.v2_runner_on_ok(FakeResult('web1'))  # same host again: the card does not change
        pump(cb)
    assert api.kinds() == ['create', 'update', 'update']


def test_a_long_quiet_task_keeps_the_activity_alive(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_playbook_on_task_start(deploy.tasks[0], False)
    pump(cb)
    minutes = pw.KEEPALIVE // 60
    for _i in range(minutes - 1):
        clock.advance(60)
        pump(cb)
    assert api.kinds() == ['create', 'update']
    clock.advance(60)
    pump(cb)
    assert api.kinds() == ['create', 'update', 'update']
    assert api.of('update')[1] == {'content': api.of('update')[0]['content']}  # the same card, resent
    # Even two keepalives lost in a row leave the server's stale timer short of ending the run.
    assert 3 * pw.KEEPALIVE <= pw.STALE_TTL


def test_update_interval_has_a_floor(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch, update_interval=1)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)
    cb.v2_playbook_on_task_start(deploy.tasks[0], False)
    clock.advance(2)
    pump(cb)
    assert api.kinds() == ['create', 'update']
    clock.advance(pw.MIN_INTERVAL)
    pump(cb)
    assert api.kinds() == ['create', 'update', 'update']


# what leaves the machine


def test_no_log_task_name_is_never_sent(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    secret_task = FakeTask('set password to hunter2', no_log=True)
    play = FakePlay('Secrets', tasks=[secret_task])
    cb.v2_playbook_on_start(FakePlaybook('secrets.yml', [play]))
    cb.v2_playbook_on_play_start(play)
    cb.v2_playbook_on_task_start(secret_task, False)
    cb.v2_runner_on_ok(FakeResult('web1'))
    pump(cb)
    clock.advance(10)
    pump(cb)
    cb.v2_playbook_on_handler_task_start(FakeTask('restart with hunter2', no_log='yes'))
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['state'] == 'Handler: Hidden task'
    states = [body['content']['state'] for body in api.of('update')]
    assert 'Hidden task' in states
    assert 'hunter2' not in json.dumps(api.calls)


def test_hide_hosts_keeps_every_host_name_local(monkeypatch):
    hosts = ['web1', 'web2.example.com', 'db-1']
    cb, api, display, clock = make_callback(monkeypatch, hide_hosts=True, notify_on=['always'])
    unnamed = FakePlay('', tasks=[FakeTask('Restart nginx on web1'), FakeTask('ping db-1.')],
                       hosts='web2.example.com', inventory=hosts)
    named = FakePlay('Patch web1 and web2.example.com', tasks=[FakeTask('check')], inventory=hosts)
    cb.v2_playbook_on_start(FakePlaybook('fleet.yml', [unnamed, named]))
    cb.v2_playbook_on_play_start(unnamed)
    pump(cb)
    for task in unnamed.tasks:
        cb.v2_playbook_on_task_start(task, False)
        cb.v2_runner_on_ok(FakeResult('web1'))
        cb.v2_runner_on_failed(FakeResult('web2.example.com'))
        cb.v2_runner_on_unreachable(FakeResult('db-1'))
        clock.advance(10)
        pump(cb)
    cb.v2_playbook_on_play_start(named)
    clock.advance(10)
    pump(cb)
    cb.v2_playbook_on_stats(FakeStats(**{
        'web1': {'ok': 2, 'changed': 1}, 'web2.example.com': {'failures': 1}, 'db-1': {'dark': 1},
    }))

    sent = json.dumps(api.calls)
    for host in hosts:
        assert host not in sent
    labels = api.of('update')[-1]['content']['step_labels']
    assert labels == ['Play 1', 'Patch [host] and [host]']
    assert api.of('update')[1]['content']['state'] == 'Restart nginx on [host]'
    end = api.of('end')[0]['content']
    assert end['subtitle'] == '1 host failed, 1 unreachable'
    note = api.of('notify')[0]
    assert note['title'] == 'fleet failed on 2 hosts'
    assert note['body'].splitlines()[0] == '1 host failed, 1 unreachable, 1 changed'
    assert display.warnings == []


def test_hide_hosts_covers_a_playbook_named_after_a_host(monkeypatch):
    cb, api, display, clock = make_callback(monkeypatch, hide_hosts=True, notify_on=['always'])
    play = FakePlay('Patch', tasks=[FakeTask('apt')], inventory=['db01', 'web01'])
    cb.v2_playbook_on_start(FakePlaybook('/srv/playbooks/db01.yml', [play]))
    run_ok(cb, play, ['db01'])
    pump(cb)
    cb.v2_playbook_on_stats(FakeStats(db01={'failures': 1}))

    assert 'db01' not in json.dumps(api.calls).lower()
    create = api.of('create')[0]
    assert create['name'] == 'ansible'
    assert re.match(r'^ansible-[0-9a-f]{6}$', create['slug'])
    note = api.of('notify')[0]
    assert note['title'] == 'ansible failed on 1 host'
    assert note['thread_id'] == 'ansible'
    assert display.warnings == []


@pytest.mark.parametrize('path, options, name, slug, thread', [
    ('web01-upgrade.yml', {}, '[host]-upgrade', r'ansible-host-upgrade-[0-9a-f]{6}', 'ansible-host-upgrade'),
    ('site.yml', {'name': 'Upgrade WEB01.example.com', 'slug': 'web01-nightly'},
     'Upgrade [host].example.com', 'host-nightly', 'ansible-upgrade-host-example-com'),
    ('site.yml', {'name': 'web01'}, 'ansible', r'ansible-site-[0-9a-f]{6}', 'ansible'),
])
def test_hide_hosts_scrubs_names_and_slugs(monkeypatch, path, options, name, slug, thread):
    cb, api, _display, _clock = make_callback(monkeypatch, hide_hosts=True, notify_on=['always'], **options)
    play = FakePlay('Patch', tasks=[FakeTask('apt')], inventory=['web01'])
    cb.v2_playbook_on_start(FakePlaybook(path, [play]))
    run_ok(cb, play, ['web01'])
    cb.v2_playbook_on_stats(FakeStats(web01={'ok': 1}))
    create = api.of('create')[0]
    assert create['name'] == name
    assert re.fullmatch(slug, create['slug']) and pw.SLUG_RE.match(create['slug'])
    assert {path for method, path, _body in api.calls if method == 'PATCH'} == {f"/activities/{create['slug']}"}
    assert api.of('notify')[0]['thread_id'] == thread
    assert 'web01' not in json.dumps(api.calls).lower()


@pytest.mark.parametrize('text, expected', [
    ('Wait for web01.example.com', 'Wait for [host].example.com'),
    ('Wait for mirror.web01.lan', 'Wait for mirror.[host].lan'),
    ('Restart WEB01', 'Restart [host]'),
    ('web01-upgrade and web01_upgrade', '[host]-upgrade and [host]_upgrade'),
    ('ping db-1.', 'ping [host].'),
    ('web012, db-10 and website stay', 'web012, db-10 and website stay'),
])
def test_scrubber_catches_host_names_inside_longer_names(text, expected):
    scrub = pw._Scrubber()
    scrub.add(['web01', 'db-1', 'web'])
    assert scrub(text) == expected


def test_api_key_is_never_displayed(monkeypatch):
    def boom():
        raise RuntimeError(f'cannot send with {KEY}')

    for statuses in ({'create': 401}, {'update': 429}, {'create': (0, f'refused {KEY}')}, {'create': boom},
                     {'notify': (500, f'echo {KEY}')}):
        cb, _api, display, _clock = make_callback(monkeypatch, statuses=statuses, notify_on=['always'])
        book, deploy, _verify = two_play_book()
        cb.v2_playbook_on_start(book)
        run_ok(cb, deploy, ['web1'])
        pump(cb)
        cb.v2_playbook_on_stats(FakeStats(web1={'ok': 4}))
        assert KEY not in display.text()
        assert len(display.warnings) == 1


def test_internal_error_disables_the_callback_with_one_warning(monkeypatch):
    cb, _api, display, _clock = make_callback(monkeypatch)

    class Exploding(FakePlaybook):
        def get_plays(self):
            raise ValueError(f'cannot read {KEY}')

    cb.v2_playbook_on_start(FakePlaybook('a.yml', []))

    class BadPlay:
        @property
        def name(self):
            raise ValueError(f'bad play {KEY}')

    cb.v2_playbook_on_play_start(BadPlay())
    cb.v2_playbook_on_task_start(FakeTask('x'), False)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 1}))
    assert len(display.warnings) == 1
    assert 'internal error' in display.warnings[0]
    assert KEY not in display.text()
    cb2, _api2, display2, _clock2 = make_callback(monkeypatch)
    cb2.v2_playbook_on_start(Exploding('b.yml', []))  # get_plays failing is not fatal
    assert display2.warnings == []


# HTTP failures against a real server


class Recorder:
    def __init__(self, statuses):
        self.statuses = statuses
        self.requests = []


def serve(statuses):
    recorder = Recorder(statuses)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _answer(self):
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            payload = json.loads(body or b'{}')
            recorder.requests.append((self.command, self.path, payload, dict(self.headers)))
            kind = FakeApi.kind(self.command, self.path, payload)
            status = recorder.statuses.get(kind, 201 if self.command == 'POST' else 200)
            data = b'{}'
            if status >= 400:
                data = json.dumps({'detail': f'refused {kind}', 'status': status}).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = _answer
        do_PATCH = _answer
        do_DELETE = _answer

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, recorder


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.mark.parametrize('case', ['401', '429', 'timeout', 'refused'])
def test_http_failures_never_raise_and_warn_once(monkeypatch, case):
    server = recorder = blackhole = None
    if case in ('401', '429'):
        statuses = {'create': 401} if case == '401' else {'update': 429}
        server, recorder = serve(statuses)
        url = f'http://127.0.0.1:{server.server_address[1]}'
    elif case == 'timeout':
        blackhole = socket.socket()
        blackhole.bind(('127.0.0.1', 0))
        blackhole.listen(8)
        url = f'http://127.0.0.1:{blackhole.getsockname()[1]}'
    else:
        url = f'http://127.0.0.1:{free_port()}'
    try:
        cb, _api, display, clock = make_callback(monkeypatch, api=object(), api_url=url, timeout=1,
                                                 notify_on=['always'])
        book, deploy, verify = two_play_book()
        cb.v2_playbook_on_start(book)
        run_ok(cb, deploy, ['web1'])
        pump(cb)
        clock.advance(10)
        run_ok(cb, verify, ['web1'])
        pump(cb)
        cb.v2_playbook_on_stats(FakeStats(web1={'ok': 6}))
        assert len(display.warnings) == 1, display.warnings
        assert KEY not in display.text()
        if case == '401':
            assert [r[0] for r in recorder.requests] == ['POST']  # nothing after the refused key
            assert 'refused' in display.warnings[0]
        if case == '429':
            kinds = [FakeApi.kind(m, p, b) for m, p, b, _h in recorder.requests]
            assert kinds == ['create', 'update', 'notify', 'delete']  # no updates after the 429, then a delete
            assert 'HTTP 429' in display.warnings[0]
            assert recorder.requests[0][3]['Authorization'] == f'Bearer {KEY}'
            method, path, _payload, headers = recorder.requests[-1]
            assert method == 'DELETE' and path == recorder.requests[1][1]
            assert headers['Authorization'] == f'Bearer {KEY}' and 'Content-Type' not in headers
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if blackhole is not None:
            blackhole.close()


def test_real_client_refuses_redirects(monkeypatch):
    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.send_response(307)
            self.send_header('Location', 'http://example.invalid/steal')
            self.send_header('Content-Length', '0')
            self.end_headers()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        api = pw._Api(f'http://127.0.0.1:{server.server_address[1]}', KEY, 2)
        status, _detail = api.send('POST', '/activities', {'slug': 'x'})
        assert status == 307
    finally:
        server.shutdown()
        server.server_close()


# notify_on and activity rules


def summary(**per_host):
    return pw._Summary.from_stats(FakeStats(**per_host))


@pytest.mark.parametrize('notify_on, check, hosts, title', [
    (['failed'], False, {'a': {'ok': 1}}, None),
    (['failed'], False, {'a': {'failures': 1}, 'b': {'dark': 1}}, 'site failed on 2 hosts'),
    (['failed'], False, {'a': {'failures': 1}}, 'site failed on 1 host'),
    (['changed'], False, {'a': {'failures': 1}}, None),
    (['changed'], False, {'a': {'changed': 2}, 'b': {'ok': 1}}, 'site changed 1 host'),
    (['changed'], True, {'a': {'changed': 2}, 'b': {'changed': 1}, 'c': {'changed': 1}}, 'site: 3 hosts would change'),
    (['changed', 'failed'], True, {'a': {'ok': 1}}, None),
    (['changed', 'failed'], True, {'a': {'failures': 1}, 'b': {'changed': 1}}, 'site failed on 1 host'),
    (['always'], False, {'a': {'ok': 1}}, 'site finished'),
    (['always'], True, {'a': {'changed': 1}}, 'site: 1 host would change'),
    (['always', 'never'], False, {'a': {'failures': 1}}, None),
    (['never'], False, {'a': {'failures': 1}}, None),
])
def test_notify_on_rules(notify_on, check, hosts, title):
    note = pw.build_notification('site', 'ansible-site', check, notify_on, summary(**hosts), False)
    if title is None:
        assert note is None
    else:
        assert note['title'] == title


def test_check_mode_drift_body():
    note = pw.build_notification('nightly', 'ansible-nightly', True, ['changed'],
                                 summary(web1={'ok': 3, 'changed': 1}, web2={'ok': 4}), False)
    assert note['title'] == 'nightly: 1 host would change'
    assert note['body'].splitlines() == ['Would change: web1', 'ok=7 changed=1 unreachable=0 failed=0 on 2 hosts', 'Check mode']


def test_activity_apply_skips_check_mode_but_still_notifies_drift(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch, check=True, activity='apply', notify_on=['changed', 'failed'])
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1', 'web2'])
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 4, 'changed': 1}, web2={'ok': 4, 'changed': 2}))
    assert api.kinds() == ['notify']
    assert api.of('notify')[0]['title'] == 'site: 2 hosts would change'
    assert display.warnings == []


def test_activity_apply_still_shows_the_card_when_applying(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch, check=False, activity='apply')
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 4}))
    assert api.kinds() == ['create', 'update', 'end']


def test_activity_always_in_check_mode_says_so(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch, check=True)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 4, 'changed': 1}))
    assert api.of('update')[0]['content']['subtitle'].startswith('Check mode')
    assert api.of('end')[0]['content']['subtitle'] == 'Check mode, 1 host would change'


def test_activity_never_and_notify_never_send_nothing(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch, activity='never', notify_on=['never'])
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
    assert api.calls == []


def test_without_an_api_key_nothing_is_sent_and_it_warns_once(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch, api_key=None)
    for _i in range(2):
        book, deploy, _verify = two_play_book()
        cb.v2_playbook_on_start(book)
        run_ok(cb, deploy, ['web1'])
        cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
    assert api.calls == []
    assert len(display.warnings) == 1
    assert 'PUSHWARD_API_TOKEN' in display.warnings[0]


def test_invalid_slug_falls_back_to_a_generated_one(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch, slug='no spaces/please')
    book, _deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    pump(cb)
    assert api.of('create')[0]['slug'].startswith('ansible-site-')
    assert len(display.warnings) == 1


def test_fixed_slug_and_name(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch, slug='nightly_drift', name='Nightly drift')
    book, _deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    pump(cb)
    assert api.of('create')[0] == {'slug': 'nightly_drift', 'name': 'Nightly drift', 'ended_ttl': pw.ENDED_TTL,
                                   'stale_ttl': pw.STALE_TTL}
    assert api.calls[1][1] == '/activities/nightly_drift'


# plays, batches and counting


def test_serial_batches_stay_on_their_play(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    for _batch in range(3):
        cb.v2_playbook_on_play_start(deploy)
        cb.v2_playbook_on_task_start(deploy.tasks[1], False)
        clock.advance(10)
        pump(cb)
    assert {body['content']['current_step'] for body in api.of('update')} == {1}


def test_more_plays_than_steps(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    plays = [FakePlay(f'p{i}') for i in range(100)]
    cb.v2_playbook_on_start(FakePlaybook('many.yml', plays))
    cb.v2_playbook_on_play_start(plays[99])
    pump(cb)
    content = api.of('update')[0]['content']
    assert content['total_steps'] == 64 and content['current_step'] == 64
    assert 'step_labels' not in content and len(content['step_weights']) == 64


def test_long_names_are_cut_to_fit():
    run = pw._Run(['k'], ['x' * 80], False, False)
    run.play_started('k', 'y' * 80, None)
    run.task_started('t', 'line one\nline two ' + 'z' * 300)
    _version, card = run.snapshot()
    assert len(card['step_labels'][0]) == pw.LABEL_MAX and card['step_labels'][0].endswith('...')
    assert len(card['state']) == pw.STATE_MAX and '\n' not in card['state']


class RealPlays:
    """Loads real ansible-core plays from task lists, with files for imports under basedir."""

    def __init__(self, basedir=None):
        from ansible.inventory.manager import InventoryManager
        from ansible.parsing.dataloader import DataLoader
        from ansible.vars.manager import VariableManager

        self.loader = DataLoader()
        if basedir:
            self.loader.set_basedir(str(basedir))
        inventory = InventoryManager(loader=self.loader, sources='localhost,')
        self.manager = VariableManager(loader=self.loader, inventory=inventory)

    def load(self, tasks, gather=False):
        from ansible.playbook.play import Play

        data = {'hosts': 'localhost', 'gather_facts': gather, 'tasks': tasks}
        return Play.load(data, variable_manager=self.manager, loader=self.loader)

    def include(self, play, include_task, tasks):
        """Blocks of an include_tasks file, parented the way the strategy does it."""
        from ansible.playbook.helpers import load_list_of_blocks

        ti_copy = include_task.copy(exclude_parent=True)
        ti_copy._parent = include_task._parent
        return load_list_of_blocks(tasks, play=play, parent_block=ti_copy.build_parent_block(),
                                   loader=self.loader, variable_manager=self.manager)


def tasks_by_name(blocks):
    from ansible.playbook.block import Block

    found = {}

    def walk(items):
        for item in items or ():
            if isinstance(item, Block):
                walk(item.block)
                walk(item.rescue)
                walk(item.always)
            elif item.name:
                found[item.name] = item

    walk(blocks)
    return found


def test_task_count_from_a_real_play(monkeypatch):
    load = RealPlays().load
    debug = {'debug': {'msg': 'hi'}}
    block = {'block': [debug, debug], 'rescue': [debug], 'always': [debug]}
    assert pw._count_tasks(load([debug, block])) == 4
    assert pw._count_tasks(load([debug], gather=True)) == 2
    assert pw._count_tasks(load([debug, {'include_tasks': 'other.yml'}])) is None
    # Meta tasks get no task start, and tasks tagged never do not run without --tags.
    never = {'name': 'never', 'debug': {'msg': 'hi'}, 'tags': ['never']}
    assert pw._count_tasks(load([debug, {'meta': 'noop'}, never, {'block': [debug, debug], 'tags': ['never']}])) == 1
    assert pw._inventory_hosts(load([debug])) == ['localhost']
    monkeypatch.setattr(context, 'CLIARGS', ImmutableDict(check=False, tags=['web']))
    assert pw._count_tasks(load([debug])) is None


def debug(name, **extra):
    return dict({'name': name, 'debug': {'msg': 'hi'}}, **extra)


RESCUE_PLAY = [
    {'block': [debug('restart')], 'rescue': [debug('roll back')], 'always': [debug('clean up')]},
    {'block': [{'block': [debug('nested')], 'rescue': [debug('inner rescue')], 'always': [debug('inner always')]}],
     'rescue': [debug('outer rescue')]},
    {'block': [{'block': [debug('deep')], 'rescue': [debug('deep rescue')]}]},
    {'block': [debug('unguarded')], 'always': [debug('only always')]},
    debug('plain'),
    {'block': [{'import_tasks': 'restart.yml'},
               {'name': 'include', 'include_tasks': 'restart.yml'},
               {'name': 'include applied', 'include_tasks': {'file': 'restart.yml', 'apply': {'become': False}}}],
     'rescue': [debug('after include')]},
    {'block': [debug('deploy', tags=['deploy'])], 'rescue': [debug('untagged rescue')]},
    {'block': [debug('tagged block')], 'rescue': [debug('tagged rescue')], 'tags': ['deploy']},
]


def test_which_failures_a_rescue_section_catches(monkeypatch, tmp_path):
    (tmp_path / 'restart.yml').write_text('- name: imported\n  debug:\n    msg: hi\n')
    plays = RealPlays(tmp_path)
    play = plays.load(RESCUE_PLAY)
    tasks = tasks_by_name(play.compile())
    caught = {name for name, task in tasks.items() if pw._caught_by_rescue(task)}
    # ansible-core counts these as rescued: in a block section, at any depth, of a block with a
    # rescue. A failed include counts as failed wherever it sits.
    assert caught == {'restart', 'nested', 'inner rescue', 'inner always', 'deep', 'imported', 'deploy', 'tagged block'}

    # include_tasks hangs its blocks below a copy of the include task, with or without apply.
    for include in ('include', 'include applied'):
        included = tasks_by_name(plays.include(play, tasks[include], [debug('included'), {'block': [debug('inside')]}]))
        assert pw._caught_by_rescue(included['included']) and pw._caught_by_rescue(included['inside'])

    # --tags deploy drops the untagged rescue section, so that failure is a failure again.
    monkeypatch.setattr(context, 'CLIARGS', ImmutableDict(check=False, tags=['deploy']))
    tagged = tasks_by_name(RealPlays(tmp_path).load(RESCUE_PLAY).compile())
    assert not pw._caught_by_rescue(tagged['deploy'])
    assert pw._caught_by_rescue(tagged['tagged block'])
    assert not pw._caught_by_rescue(None) and not pw._caught_by_rescue(FakeTask('fake'))


def test_a_caught_failure_and_an_ignored_unreachable_host_are_not_counted(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    tasks = tasks_by_name(RealPlays().load(RESCUE_PLAY[:1]).compile())
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_runner_on_failed(FakeResult('web1', tasks['restart']))
    cb.v2_runner_on_ok(FakeResult('web1', tasks['roll back']))
    cb.v2_runner_on_unreachable(FakeResult('db1', FakeTask('probe', ignore_unreachable=True)))
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['subtitle'] == '2 hosts'
    cb._on_exit()
    assert api.of('notify')[0]['body'] == 'Stopped in play 1 of 2: Deploy app'


def test_a_failed_rescue_and_a_plain_unreachable_host_still_count(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch)
    tasks = tasks_by_name(RealPlays().load(RESCUE_PLAY[:1]).compile())
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_runner_on_failed(FakeResult('web1', tasks['restart']))
    cb.v2_runner_on_failed(FakeResult('web1', tasks['roll back']))
    cb.v2_runner_on_unreachable(FakeResult('db1', FakeTask('probe')))
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['subtitle'] == '2 hosts, 1 failed, 1 unreachable'
    cb._on_exit()
    assert api.of('notify')[0]['body'].splitlines() == [
        'Stopped in play 1 of 2: Deploy app',
        'Failed before that: web1',
        'Unreachable before that: db1',
    ]


def test_ansible_core_2_13_counts_an_ignored_unreachable_host(monkeypatch):
    assert pw._core_series('2.13.13') == (2, 13) and pw._core_series('2.22.1') == (2, 22)
    assert pw._core_series('unknown') == (99, 0)
    monkeypatch.setattr(pw, 'IGNORED_UNREACHABLE_COUNTS', True)
    cb, api, _display, clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_runner_on_unreachable(FakeResult('db1', FakeTask('probe', ignore_unreachable=True)))
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['subtitle'] == '1 host, 1 unreachable'


def test_result_task_reads_old_and_new_results():
    class OldResult:
        _task = 'old'

    assert pw._result_task(OldResult()) == 'old'
    assert pw._result_task(FakeResult('web1', 'new')) == 'new'
    assert pw._result_task(FakeResult('web1')) is None


def test_stats_of_a_second_playbook_only_count_that_playbook():
    first = FakeStats(web1={'ok': 2, 'failures': 1})
    before = pw._Summary.counters(first)
    second = FakeStats(web1={'ok': 5, 'failures': 1}, web2={'ok': 1})
    result = pw._Summary.from_stats(second, before)
    assert result.failed == []
    assert result.totals['ok'] == 4
    assert result.hosts == ['web1', 'web2']


def test_interrupted_run_ends_the_card_and_notifies(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)
    cb._on_exit()
    assert api.kinds() == ['create', 'update', 'notify', 'end']
    end = api.of('end')[0]['content']
    assert end['state'] == 'Interrupted' and end['accent_color'] == 'orange'
    note = api.of('notify')[0]
    assert note['title'] == 'site did not finish'
    assert note['body'] == 'Stopped in play 1 of 2: Deploy app'


def test_a_broken_drift_check_still_notifies(monkeypatch):
    # An Ansible error (a missing vars file, an undefined variable in a play keyword) ends the run
    # without a recap; with no card in check mode the notification is the only thing that can say so.
    cb, api, display, _clock = make_callback(monkeypatch, check=True, activity='apply', notify_on=['changed', 'failed'])
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_runner_on_failed(FakeResult('web2'))
    cb.v2_runner_on_unreachable(FakeResult('db1'))
    cb._on_exit()
    assert api.kinds() == ['notify']
    note = api.of('notify')[0]
    assert note['title'] == 'site did not finish'
    assert note['body'].splitlines() == [
        'Stopped in play 1 of 2: Deploy app',
        'Failed before that: web2',
        'Unreachable before that: db1',
        'Check mode',
    ]
    assert note['thread_id'] == 'ansible-site'
    assert display.warnings == []


def test_a_run_that_stops_before_its_first_play(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch, activity='never')
    book, _deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb._on_exit()
    assert api.kinds() == ['notify']
    assert api.of('notify')[0]['body'] == 'Stopped before the first play'


@pytest.mark.parametrize('notify_on, sent', [
    (['failed'], True),
    (['always'], True),
    (['changed', 'failed'], True),
    (['changed'], False),
    (['never'], False),
    (['failed', 'never'], False),
])
def test_stopped_run_notify_on_rules(notify_on, sent):
    progress = {'play': 2, 'plays': 3, 'label': 'Configure', 'failed': ['web2'], 'unreachable': []}
    note = pw.build_stopped_notification('site', 'ansible-site', False, notify_on, progress, False)
    assert (note is not None) == sent
    hidden = pw.build_stopped_notification('site', 'ansible-site', False, ['failed'], progress, True)
    assert hidden['body'].splitlines() == ['Stopped in play 2 of 3: Configure', '1 host failed before that']


def test_stats_after_a_finished_run_do_not_send_a_second_notification(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
    cb._on_exit()
    assert api.kinds().count('notify') == 1
    assert api.of('notify')[0]['title'] == 'site failed on 1 host'


def test_background_thread_sends_and_flushes(monkeypatch):
    server, recorder = serve({})
    try:
        cb, _api, display, _clock = make_callback(monkeypatch, api=object(),
                                                  api_url=f'http://127.0.0.1:{server.server_address[1]}')
        cb.start_threads = True
        cb.clock = pw.time.monotonic
        book, deploy, _verify = two_play_book()
        cb.v2_playbook_on_start(book)
        run_ok(cb, deploy, ['web1'])
        cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
        kinds = [FakeApi.kind(m, p, b) for m, p, b, _h in recorder.requests]
        assert kinds[0] == 'create' and kinds[-1] == 'end'
        assert kinds.index('notify') < kinds.index('end')
        assert display.warnings == []
    finally:
        server.shutdown()
        server.server_close()


def test_a_slow_api_still_gets_the_notification_out(monkeypatch):
    # Every request takes 0.85s and the run ends while the create is on its way. The notification
    # goes out right after it, well inside the wait at the end, whatever happens to the card.
    class SlowApi(FakeApi):
        def send(self, method, path, body):
            time.sleep(0.85)
            return super().send(method, path, body)

    cb, api, _display, _clock = make_callback(monkeypatch, api=SlowApi(), timeout=1)
    cb.start_threads = True
    cb.clock = pw.time.monotonic
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 1}, web2={'failures': 1}))
    kinds = api.kinds()
    assert 'notify' in kinds, kinds
    assert api.of('notify')[0]['title'] == 'site failed on 1 host'
    assert 'end' not in kinds or kinds.index('notify') < kinds.index('end')


def test_user_agent_version_matches_galaxy_yml():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..')
    with open(os.path.join(root, 'galaxy.yml'), encoding='utf-8') as handle:
        version = re.search(r'^version:\s*(\S+)', handle.read(), re.M).group(1)
    assert pw.COLLECTION_VERSION == version
    assert pw.USER_AGENT.startswith(f'maclucky.pushward/{version} ')


# options as Ansible loads them


def test_options_come_from_env(monkeypatch):
    from ansible.plugins.loader import callback_loader

    monkeypatch.setenv('PUSHWARD_API_TOKEN', KEY)
    monkeypatch.setenv('PUSHWARD_ANSIBLE_NOTIFY_ON', 'changed,failed')
    monkeypatch.setenv('PUSHWARD_ANSIBLE_ACTIVITY', 'apply')
    cb = callback_loader.get('maclucky.pushward.pushward')
    cb.set_options()
    assert cb.get_option('api_key') == KEY
    assert cb.get_option('notify_on') == ['changed', 'failed']
    assert cb.get_option('activity') == 'apply'
    assert cb.get_option('api_url') == 'https://api.pushward.app'
    assert cb.get_option('update_interval') == 30
    assert cb.get_option('max_updates') == 12
    monkeypatch.setenv('PUSHWARD_MAX_UPDATES', '20')
    cb.set_options()
    assert cb.get_option('max_updates') == 20


@pytest.mark.parametrize('env, value', [
    ('PUSHWARD_ANSIBLE_ACTIVITY', 'sometimes'),
    ('PUSHWARD_ANSIBLE_ACTIVITY', 'Apply'),
    ('PUSHWARD_ANSIBLE_NOTIFY_ON', 'changed,Failed'),
])
def test_invalid_option_value_does_not_raise(monkeypatch, env, value):
    # Ansible checks the choices itself, case-sensitively and per list element, so a value outside
    # them switches the callback off with one warning instead of reaching the plugin.
    from ansible.plugins.loader import callback_loader

    monkeypatch.setenv('PUSHWARD_API_TOKEN', KEY)
    monkeypatch.setenv(env, value)
    display = FakeDisplay()
    cb = callback_loader.get('maclucky.pushward.pushward')
    cb._display = display
    cb.set_options()
    cb.start_threads = False
    cb.v2_playbook_on_start(FakePlaybook('x.yml', []))
    assert len(display.warnings) == 1
    assert 'settings are invalid' in display.warnings[0]
    assert KEY not in display.text()


# the card's icon


def test_card_icon_is_one_both_apps_draw():
    # MDI marks ansible as deprecated, and the apps leave deprecated icons out of their tables, so
    # mdi:ansible drew a placeholder. These were checked in the iOS and the Android MDI table.
    assert pw.ICON in {'mdi:server-network', 'mdi:cog-play', 'mdi:playlist-play', 'mdi:console-line'}


# the update budget and spacing


def busy_run(cb, clock, tasks=300, step=1):
    """A play whose card changes every step seconds, pumped as it goes."""
    play = FakePlay('Busy', tasks=[FakeTask(f'task {i}') for i in range(tasks)])
    cb.v2_playbook_on_start(FakePlaybook('busy.yml', [play]))
    cb.v2_playbook_on_play_start(play)
    for task in play.tasks:
        cb.v2_playbook_on_task_start(task, False)
        pump(cb)
        clock.advance(step)
    return play


def activity_calls(api):
    return [kind for kind in api.kinds() if kind != 'notify']


def test_a_run_never_sends_more_than_max_updates(monkeypatch):
    cb, api, _display, clock = make_callback(monkeypatch, update_interval=5, notify_on=['always'])
    busy_run(cb, clock, tasks=400, step=30)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 400}))
    calls = activity_calls(api)
    assert len(calls) == 12
    assert calls[0] == 'create' and calls[-1] == 'end'  # one is always kept for the end
    assert api.kinds().count('notify') == 1


@pytest.mark.parametrize('budget', [1, 3])
def test_the_smallest_budget_still_starts_and_ends_the_card(monkeypatch, budget):
    cb, api, _display, clock = make_callback(monkeypatch, max_updates=budget)
    busy_run(cb, clock, tasks=50, step=60)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 50}))
    assert api.kinds() == ['create', 'update', 'end']


@pytest.mark.parametrize('interval, gaps', [
    (30, [30, 60, 120, 300, 600, 600]),
    (5, [5, 10, 20, 50, 100, 100]),
    (60, [60, 120, 240, 600, 600, 600]),
    (900, [900, 900, 900]),
])
def test_the_gap_between_updates_grows(monkeypatch, interval, gaps):
    cb, api, _display, clock = make_callback(monkeypatch, update_interval=interval, max_updates=100)
    busy_run(cb, clock, tasks=sum(gaps) + 5)
    times = [t for t, kind in zip(api.times, api.kinds()) if kind == 'update']
    assert [round(b - a) for a, b in zip(times, times[1:])][:len(gaps)] == gaps


def test_update_interval_and_max_updates_are_clamped(monkeypatch):
    cb, _api, _display, _clock = make_callback(monkeypatch, update_interval=99999, max_updates=0)
    cb.v2_playbook_on_start(FakePlaybook('a.yml', [FakePlay('A')]))
    assert cb._settings['interval'] == pw.MAX_INTERVAL == pw.KEEPALIVE
    assert cb._settings['max_updates'] == pw.MIN_UPDATES
    cb, _api, _display, _clock = make_callback(monkeypatch, update_interval='soon', max_updates='many')
    cb.v2_playbook_on_start(FakePlaybook('a.yml', [FakePlay('A')]))
    assert cb._settings['interval'] == pw.DEFAULT_INTERVAL and cb._settings['max_updates'] == pw.DEFAULT_MAX_UPDATES


def test_only_the_start_says_ongoing(monkeypatch):
    # An ongoing on an activity the user swiped away (preempted on the server) starts it again.
    cb, api, _display, clock = make_callback(monkeypatch)
    busy_run(cb, clock, tasks=60)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 60}))
    updates = api.of('update')
    assert len(updates) >= 3
    assert updates[0]['state'] == 'ongoing'
    assert all('state' not in body for body in updates[1:])
    assert api.of('end')[0]['state'] == 'ended'


def test_a_swiped_away_card_is_left_alone_but_still_ended(monkeypatch):
    answers = iter([200, (422, 'invalid activity state: "preempted", must be ongoing or ended')])
    cb, api, display, clock = make_callback(monkeypatch, statuses={'update': lambda: next(answers, 200)})
    busy_run(cb, clock, tasks=120)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 120}))
    assert api.kinds() == ['create', 'update', 'update', 'end']
    assert display.warnings == []


# a 429 and the end


def test_after_a_429_the_end_goes_out_as_a_delete(monkeypatch):
    cb, api, display, clock = make_callback(monkeypatch, statuses={'update': 429})
    busy_run(cb, clock, tasks=60)
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 60}))
    assert api.kinds() == ['create', 'update', 'delete']
    assert api.calls[-1][1] == api.calls[1][1]
    assert len(display.warnings) == 1 and 'HTTP 429' in display.warnings[0]


def test_an_end_refused_with_429_is_followed_by_a_delete(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch, statuses={'end': 429})
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    pump(cb)
    cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
    assert api.kinds() == ['create', 'update', 'notify', 'end', 'delete']
    assert len(display.warnings) == 1 and 'removing it instead' in display.warnings[0]


def test_a_failed_delete_warns(monkeypatch):
    cb, api, display, _clock = make_callback(monkeypatch, statuses={'update': 429, 'delete': 503})
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'ok': 4}))
    assert api.kinds() == ['create', 'update', 'delete']
    assert len(display.warnings) == 1
    assert any('could not end the Live Activity' in args[0] for name, args, _kw in display.calls if name == 'vvv')


# hide_hosts and names that turn up later


def test_scrubber_takes_the_short_name_of_dotted_hosts():
    scrub = pw._Scrubber()
    scrub.add(['db01.prod.example.com', 'web01.example.com', '10.1.2.3', '2001:db8::1', '123.example.com'])
    assert scrub('Restart db01') == 'Restart [host]'
    assert scrub('Drain web01 from the LB') == 'Drain [host] from the LB'
    assert scrub('Restart db01.prod.example.com') == 'Restart [host]'
    # An IP address or a numeric first label brings no short name along.
    assert scrub('Open port 10 for 123 users') == 'Open port 10 for 123 users'
    assert scrub('Ping 10.1.2.3') == 'Ping [host]'


def test_hide_hosts_covers_hosts_added_during_the_run(monkeypatch):
    cb, api, display, clock = make_callback(monkeypatch, hide_hosts=True)
    play = FakePlay('Provision', tasks=[FakeTask('a'), FakeTask('b')], inventory=['db01.prod.example.com'])
    cb.v2_playbook_on_start(FakePlaybook('provision.yml', [play]))
    cb.v2_playbook_on_play_start(play)
    pump(cb)
    # add_host puts a new host in the inventory before the next task's name is templated.
    play.get_variable_manager()._inventory.hosts['newvm01'] = object()
    cb.v2_playbook_on_task_start(FakeTask('Wait for newvm01 after db01'), False)
    clock.advance(10)
    pump(cb)
    assert api.of('update')[-1]['content']['state'] == 'Wait for [host] after [host]'
    # An add_host result names its host even when the inventory count does not move.
    added = {'add_host': {'host_name': 'vm02', 'groups': []}}
    cb.v2_runner_on_ok(FakeResult('db01.prod.example.com', FakeTask('register', action='ansible.builtin.add_host'), added))
    looped = {'results': [{'add_host': {'host_name': 'vm03'}}]}
    cb.v2_runner_on_ok(FakeResult('db01.prod.example.com', FakeTask('register', action='add_host'), looped))
    cb.v2_playbook_on_task_start(FakeTask('Boot vm02 and vm03'), False)
    clock.advance(20)
    pump(cb)
    assert api.of('update')[-1]['content']['state'] == 'Boot [host] and [host]'
    sent = json.dumps(api.calls).lower()
    for name in ('newvm01', 'db01', 'vm02', 'vm03'):
        assert name not in sent
    assert display.warnings == []


def test_added_hosts_reads_only_add_host_results():
    assert pw._added_hosts(FakeResult('a', FakeTask('x'), {'add_host': {'host_name': 'b'}})) == []

    class OldResult:
        task = FakeTask('r', action='add_host')
        _result = {'add_host': {'host_name': 'old01'}}

    assert pw._added_hosts(OldResult()) == ['old01']


# Ctrl-C, SIGTERM and SIGHUP


def test_ctrl_c_during_the_end_wait_keeps_the_exit_code(monkeypatch):
    cb, api, _display, _clock = make_callback(monkeypatch)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])

    def interrupted(self, timeout):
        raise KeyboardInterrupt

    monkeypatch.setattr(pw._Sender, 'wait', interrupted)
    cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))  # no KeyboardInterrupt reaches Ansible here
    # A playbook that would follow in the same command is interrupted at its start.
    with pytest.raises(KeyboardInterrupt):
        cb.v2_playbook_on_start(two_play_book()[0])
    assert cb._sender is None


class FakeSignals:
    def __init__(self, monkeypatch, handlers):
        self.handlers = dict(handlers)
        self.kills = []
        monkeypatch.setattr(pw.signal, 'getsignal', lambda signum: self.handlers.get(signum, pw.signal.SIG_DFL))
        monkeypatch.setattr(pw.signal, 'signal', self.install)
        monkeypatch.setattr(pw.os, 'kill', lambda pid, signum: self.kills.append((pid, signum)))

    def install(self, signum, handler):
        self.handlers[signum] = handler

    def send(self, signum):
        self.handlers[signum](signum, None)


def test_sigterm_ends_the_run_then_hands_the_signal_on(monkeypatch):
    previous = []

    def tqm(signum, frame):
        previous.append(signum)

    signals = FakeSignals(monkeypatch, {pw.signal.SIGTERM: tqm})
    cb, api, _display, _clock = make_callback(monkeypatch)
    cb.stop_signals = ('SIGTERM', 'SIGHUP')
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)
    assert signals.handlers[pw.signal.SIGTERM] is not tqm
    signals.send(pw.signal.SIGTERM)
    assert api.kinds() == ['create', 'update', 'notify', 'end']
    assert api.of('notify')[0]['title'] == 'site did not finish'
    assert api.of('end')[0]['content']['state'] == 'Interrupted'
    assert previous == [pw.signal.SIGTERM]  # ansible-core's own handler runs next
    assert signals.handlers[pw.signal.SIGTERM] is tqm  # and a second signal goes straight to it
    assert signals.kills == []


def test_sighup_with_the_default_action_still_kills_the_process(monkeypatch):
    signals = FakeSignals(monkeypatch, {pw.signal.SIGTERM: pw.signal.SIG_IGN})
    cb, api, _display, _clock = make_callback(monkeypatch, activity='never')
    cb.stop_signals = ('SIGTERM', 'SIGHUP')
    book, _deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    assert signals.handlers[pw.signal.SIGTERM] == pw.signal.SIG_IGN  # an ignored signal stays ignored
    signals.send(pw.signal.SIGHUP)
    assert api.kinds() == ['notify']
    assert signals.handlers[pw.signal.SIGHUP] == pw.signal.SIG_DFL
    assert signals.kills == [(os.getpid(), pw.signal.SIGHUP)]


def test_a_signal_in_a_forked_worker_sends_nothing(monkeypatch):
    signals = FakeSignals(monkeypatch, {})
    cb, api, _display, _clock = make_callback(monkeypatch)
    cb.stop_signals = ('SIGHUP',)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    cb.v2_playbook_on_play_start(deploy)
    pump(cb)
    cb._pid = -1  # as in a worker forked from the controller
    signals.send(pw.signal.SIGHUP)
    cb._on_exit()
    assert api.kinds() == ['create', 'update']
    assert signals.kills == [(os.getpid(), pw.signal.SIGHUP)]


# the API URL and the notification size


@pytest.mark.parametrize('url, allowed', [
    ('https://api.pushward.app', True),
    ('HTTPS://api.pushward.app/', True),
    ('http://localhost:8080', True),
    ('http://127.0.0.1:9', True),
    ('http://[::1]:9', True),
    ('http://api.pushward.app', False),
    ('http://10.0.0.5', False),
    ('ftp://api.pushward.app', False),
    ('https://', False),
    ('api.pushward.app', False),
])
def test_plain_http_is_refused_except_on_localhost(monkeypatch, url, allowed):
    cb, api, display, _clock = make_callback(monkeypatch, api_url=url)
    book, deploy, _verify = two_play_book()
    cb.v2_playbook_on_start(book)
    run_ok(cb, deploy, ['web1'])
    cb.v2_playbook_on_stats(FakeStats(web1={'failures': 1}))
    assert bool(api.calls) == allowed
    assert (display.warnings == []) == allowed
    if not allowed:
        assert 'https://' in display.warnings[0]


def test_notification_fits_the_apns_payload_with_non_ascii_names():
    db = '\u0441\u0435\u0440\u0432\u0435\u0440-\u0431\u0430\u0437\u0430-\u0434\u0430\u043d\u043d\u044b\u0445'
    web = '\u0432\u0435\u0431-\u0443\u0437\u0435\u043b'
    hosts = {f'{db}-{i:03}': {'failures': 1} for i in range(200)}
    hosts.update({f'{web}-{i:03}': {'changed': 1} for i in range(200)})
    name = '\u0420\u0430\u0437\u0432\u0451\u0440\u0442\u044b\u0432\u0430\u043d\u0438\u0435 \u2603 ' * 30
    note = pw.build_notification(name, 'ansible-x', False, ['failed'], summary(**hosts), False)
    assert len(note['body'].encode('utf-8')) <= pw.BODY_BYTES
    assert len(note['title'].encode('utf-8')) <= pw.TITLE_BYTES
    lines = note['body'].splitlines()
    assert lines[0].startswith('Failed: ') and lines[0].endswith(' more')
    assert lines[-1].startswith('ok=0 changed=200 unreachable=0 failed=200 on 400 hosts')
    assert pw._cut_bytes('ab' + '\u00e9' * 10, 8) == 'ab\u00e9...'
