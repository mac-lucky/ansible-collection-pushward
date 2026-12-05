# Copyright (c) 2026 mac-lucky
# MIT License (see LICENSE or https://opensource.org/license/mit)
"""Runs ansible-playbook with the callback against a fake PushWard API and checks what it sent."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
KEY = 'hlk_integration_7c1e9d42ab'
MARKER = 's3cr3t-marker-5521'


class FakeApi:
    def __init__(self):
        self.requests = []
        self.lock = threading.Lock()
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                with api.lock:
                    api.requests.append({
                        'method': self.command,
                        'path': self.path,
                        'headers': {k.lower(): v for k, v in self.headers.items()},
                        'raw': raw.decode('utf-8'),
                        'body': json.loads(raw or b'{}'),
                    })
                data = b'{}'
                self.send_response(201 if self.command == 'POST' else 200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = _answer
            do_PATCH = _answer
            do_DELETE = _answer

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def take(self):
        with self.lock:
            requests, self.requests = self.requests, []
        return requests

    def started(self):
        """Whether the card is up: the start went out."""
        with self.lock:
            return any(r['method'] == 'PATCH' for r in self.requests)


def closed_port_url():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return f'http://127.0.0.1:{sock.getsockname()[1]}'


def write_inventory(directory):
    python = sys.executable
    path = os.path.join(directory, 'inventory.ini')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(
            '[good]\n'
            f'alpha ansible_connection=local ansible_python_interpreter={python}\n'
            f'beta ansible_connection=local ansible_python_interpreter={python}\n'
            '[bad]\n'
            f'alpha ansible_connection=local ansible_python_interpreter={python}\n'
            f'broken ansible_connection=local ansible_python_interpreter={python}\n'
            'gone ansible_connection=ssh ansible_host=127.0.0.1 ansible_port=1 '
            "ansible_ssh_common_args='-o ConnectTimeout=5 -o BatchMode=yes'\n"
            '[fqdn]\n'
            f'db01.prod.example.com ansible_connection=local ansible_python_interpreter={python}\n'
        )
    return path


class Runner:
    def __init__(self, workdir):
        self.workdir = workdir
        self.inventory = write_inventory(workdir)
        self.playbook_bin = shutil.which('ansible-playbook')
        if not self.playbook_bin:
            raise SystemExit('ansible-playbook is not on PATH')
        version = subprocess.run([self.playbook_bin, '--version'], capture_output=True, text=True, check=False).stdout
        match = re.search(r'core (\d+)\.(\d+)', version)
        self.core = (int(match.group(1)), int(match.group(2))) if match else (99, 0)

    def command(self, playbook, callback=True, extra_env=None, args=()):
        env = dict(os.environ)
        for name in list(env):
            if name.startswith('PUSHWARD_'):
                del env[name]
        env.pop('ANSIBLE_CALLBACKS_ENABLED', None)
        if callback:
            env['ANSIBLE_CALLBACKS_ENABLED'] = 'maclucky.pushward.pushward'
        env.update({
            'ANSIBLE_RETRY_FILES_ENABLED': 'false',
            'ANSIBLE_HOST_KEY_CHECKING': 'false',
            'ANSIBLE_NOCOLOR': '1',
            'ANSIBLE_FORCE_COLOR': '0',
            'PYTHONWARNINGS': 'ignore::DeprecationWarning',
            'PUSHWARD_API_TOKEN': KEY,
            'PUSHWARD_ANSIBLE_UPDATE_INTERVAL': '5',
        })
        env.update(extra_env or {})
        command = [self.playbook_bin, '-i', self.inventory, os.path.join(HERE, 'playbooks', playbook),
                   '-e', f'marker={MARKER}', '-e', f'drift_dir={self.workdir}', *args]
        return command, env

    def run(self, playbook, callback=True, extra_env=None, args=()):
        command, env = self.command(playbook, callback, extra_env, args)
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=300, check=False)
        output = result.stdout + result.stderr
        print(f'--- {playbook} callback={callback} {" ".join(args)} -> exit {result.returncode}')
        return result.returncode, output

    def signalled(self, playbook, signum, callback=True, extra_env=None, ready=None):
        """Run a playbook and send it signum once ready() says so (or after 3 seconds).

        Returns the exit code, the output and the seconds the playbook took to stop after the signal.
        The output goes to a file, not a pipe: ansible-core before 2.14 leaves its workers running
        after a SIGTERM, and they would hold a pipe open until their task ends.
        """
        command, env = self.command(playbook, callback, extra_env)
        with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as log:
            process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
            try:
                deadline = time.monotonic() + 60
                if ready is None:
                    time.sleep(3)
                else:
                    while not ready() and time.monotonic() < deadline:
                        time.sleep(0.1)
                    time.sleep(1)
                process.send_signal(signum)
                sent = time.monotonic()
                process.wait(timeout=60)
                took = time.monotonic() - sent
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            log.seek(0)
            output = log.read()
        print(f'--- {playbook} callback={callback} {signal.Signals(signum).name} -> exit {process.returncode} after {took:.1f}s')
        return process.returncode, output, took


def check(condition, message, output=''):
    if not condition:
        if output:
            print(output)
        raise AssertionError(message)


def activity_requests(requests):
    return [r for r in requests if r['path'].startswith('/activities')]


def notifications(requests):
    return [r for r in requests if r['path'] == '/notifications']


def check_lifecycle(requests, output):
    acts = activity_requests(requests)
    check(len(acts) >= 3, f'expected create, updates and end, got {[(r["method"], r["path"]) for r in acts]}', output)
    create, updates, end = acts[0], acts[1:-1], acts[-1]
    check(create['method'] == 'POST' and create['path'] == '/activities', 'the first request creates the activity', output)
    check(len(acts) <= 12, f'at most max_updates (12) activity requests, got {len(acts)}', output)
    slug = create['body']['slug']
    for index, update in enumerate(updates):
        check(update['method'] == 'PATCH' and update['path'] == f'/activities/{slug}', 'updates patch the same slug', output)
        # Only the start says ongoing: on a card the user swiped away that would start it again.
        expected = 'ongoing' if index == 0 else None
        check(update['body'].get('state') == expected, f"update {index} state {update['body'].get('state')}", output)
        check(update['headers']['content-type'] == 'application/merge-patch+json', 'updates are merge patches', output)
    check(end['method'] == 'PATCH' and end['body']['state'] == 'ended', 'the last activity request ends it', output)
    for request in requests:
        check(request['headers'].get('authorization') == f'Bearer {KEY}', 'every request carries the key', output)
        check(MARKER not in request['raw'], 'variables, results and no_log names never leave the machine', output)
    return create, updates, end


def main():
    api = FakeApi()
    workdir = tempfile.mkdtemp(prefix='pushward-it-')
    runner = Runner(workdir)
    up = {'PUSHWARD_API_URL': api.url}

    # A passing run: create, updates (the start and at least one periodic one), a green end, no notification.
    code, output = runner.run('deploy.yml', extra_env=up)
    requests = api.take()
    check(code == 0, f'deploy.yml should pass, exit {code}', output)
    create, updates, end = check_lifecycle(requests, output)
    check(create['body']['name'] == 'deploy', 'the activity is named after the playbook', output)
    check(len(updates) >= 2, f'expected the start and a periodic update, got {len(updates)}', output)
    content = end['body']['content']
    check(content['template'] == 'steps', 'steps template', output)
    check(content['step_labels'] == ['Prepare', 'Configure', 'Settle'], f"labels {content.get('step_labels')}", output)
    check(content['accent_color'] == 'green', f"green end, got {content['accent_color']}", output)
    check(content['current_step'] == 3 and content['progress'] == 1.0, 'the end shows every play done', output)
    check(content['state'].startswith('ok='), f"recap in the end state, got {content['state']}", output)
    check(notifications(requests) == [], 'notify_on=failed sends nothing for a passing run', output)
    check('PushWard' not in output, 'no warning on a passing run', output)

    # A failing run: red end naming the hosts, a failure notification, exit code untouched.
    # One host fails and one is unreachable, which ansible-core 2.19 and later report as 4.
    # With max_updates=3 the card gets its create, its start and its end, nothing in between.
    baseline, baseline_output = runner.run('broken.yml', callback=False)
    code, output = runner.run('broken.yml', extra_env=dict(up, PUSHWARD_MAX_UPDATES='3'))
    requests = api.take()
    check(baseline in (2, 4), f'broken.yml fails without the callback, got {baseline}', baseline_output)
    check(code == baseline, f'the callback changed the exit code: {code} != {baseline}', output)
    _create, updates, end = check_lifecycle(requests, output)
    check(len(updates) == 1, f'max_updates=3 leaves room for the start only, got {len(updates)} updates', output)
    content = end['body']['content']
    check(content['accent_color'] == 'red', f"red end, got {content['accent_color']}", output)
    check('broken' in content['subtitle'] and 'gone' in content['subtitle'], f"end names the hosts: {content['subtitle']}", output)
    check('failed=1' in content['state'] and 'unreachable=1' in content['state'], f"recap counts: {content['state']}", output)
    notes = notifications(requests)
    check(len(notes) == 1, f'one failure notification, got {len(notes)}', output)
    note = notes[0]['body']
    check(note['title'] == 'broken failed on 2 hosts', f"title {note['title']}", output)
    check('Failed: broken' in note['body'] and 'Unreachable: gone' in note['body'], f"body {note['body']}", output)
    check(requests.index(notes[0]) < requests.index(end), 'the notification goes out before the end', output)

    # The same run with hide_hosts: the playbook is named after a host, and no host name may leave.
    code, output = runner.run('broken.yml', extra_env=dict(up, PUSHWARD_ANSIBLE_HIDE_HOSTS='true'))
    requests = api.take()
    check(code == baseline, f'hide_hosts changed the exit code: {code} != {baseline}', output)
    create, _updates, end = check_lifecycle(requests, output)
    for request in requests:
        for host in ('alpha', 'beta', 'broken', 'gone'):
            check(host not in request['raw'].lower(), f'host {host} left the machine: {request["raw"]}', output)
    check(create['body']['name'] == 'ansible', f"activity name {create['body']['name']}", output)
    check(end['body']['content']['accent_color'] == 'red', 'red end with hide_hosts', output)
    notes = notifications(requests)
    check(len(notes) == 1 and notes[0]['body']['title'] == 'ansible failed on 2 hosts', f'hidden notification {notes}', output)

    # Host names that turn up during the run stay local too: a host add_host brings in and the
    # short name of a dotted inventory name, both inside a templated task name.
    code, output = runner.run('provision.yml', extra_env=dict(up, PUSHWARD_ANSIBLE_HIDE_HOSTS='true'))
    requests = api.take()
    check(code == 0, f'provision.yml should pass, exit {code}', output)
    _create, updates, _end = check_lifecycle(requests, output)
    states = [u['body']['content']['state'] for u in updates]
    check('Wait for [host] after [host]' in states, f'the templated task name went out scrubbed: {states}', output)
    for request in requests:
        for host in ('newvm01', 'db01', 'example.com'):
            check(host not in request['raw'].lower(), f'host {host} left the machine: {request["raw"]}', output)

    # broken fails twice (once inside an include_tasks) and both rescue sections catch it, and gone
    # is unreachable for a task with ignore_unreachable. The recap counts neither as a failure, so
    # the card never says so while the run goes, and neither does the notification of a run that
    # stops. ansible-core 2.13 still counts the ignored host as unreachable, in the recap too.
    old_core = runner.core < (2, 14)
    pause = 'Wait long enough for a periodic update'
    for stops in (False, True):
        code, output = runner.run('rescued.yml', extra_env=up, args=() if stops else ('-e', 'next_group=good'))
        requests = api.take()
        check((code != 0) if stops else (code == 0), f'rescued.yml stops={stops} exited {code}', output)
        _create, updates, end = check_lifecycle(requests, output)
        running = [u['body']['content'] for u in updates]
        paused = [c['subtitle'] for c in running if c['state'] == pause]
        check(paused, f'an update went out after the rescues, got {[c["state"] for c in running]}', output)
        for content in running:
            check('failed' not in content['subtitle'], f"the card counted a rescued failure: {content['subtitle']}", output)
            if not old_core:
                check('unreachable' not in content['subtitle'], f"the card counted an ignored host: {content['subtitle']}", output)
        if old_core:
            check(all('unreachable' in subtitle for subtitle in paused), f'2.13 counts the ignored host: {paused}', output)
        content = end['body']['content']
        notes = notifications(requests)
        if stops:
            check(content['state'] == 'Interrupted', f"interrupted end, got {content['state']}", output)
            check(len(notes) == 1, f'one notification for the stopped run, got {len(notes)}', output)
            body = notes[0]['body']['body']
            check(body.startswith('Stopped in play ') and 'Failed before that' not in body, f'body {body}', output)
            check(('Unreachable before that: gone' in body) == old_core, f'body {body}', output)
        else:
            check('rescued=2' in content['state'] and 'failed=0' in content['state'], f"recap counts: {content['state']}", output)
            check(content['accent_color'] == ('red' if old_core else 'green'), f"end colour {content['accent_color']}", output)
            check(len(notes) == (1 if old_core else 0), f'notifications for a rescued run: {notes}', output)

    # A scheduled drift check: --check with activity=apply and notify_on=changed.
    drift_env = dict(up, PUSHWARD_ANSIBLE_ACTIVITY='apply', PUSHWARD_ANSIBLE_NOTIFY_ON='changed')
    code, output = runner.run('drift.yml', extra_env=drift_env, args=('--check',))
    requests = api.take()
    check(code == 0, f'drift.yml --check should pass, exit {code}', output)
    check(activity_requests(requests) == [], 'activity=apply sends no Live Activity in check mode', output)
    notes = notifications(requests)
    check(len(notes) == 1, f'one drift notification, got {len(notes)}', output)
    note = notes[0]['body']
    check(note['title'] == 'drift: 2 hosts would change', f"title {note['title']}", output)
    check('Would change: alpha, beta' in note['body'], f"body {note['body']}", output)
    check(not os.path.exists(os.path.join(workdir, 'alpha.txt')), 'check mode changed nothing', output)

    # A drift check that breaks on an Ansible error gets no recap, but still says so: with
    # notify_on=changed,failed a run that stops counts as failed.
    nightly_env = dict(drift_env, PUSHWARD_ANSIBLE_NOTIFY_ON='changed,failed')
    baseline, baseline_output = runner.run('unfinished.yml', callback=False, args=('--check',))
    code, output = runner.run('unfinished.yml', extra_env=nightly_env, args=('--check',))
    requests = api.take()
    check(baseline != 0, f'unfinished.yml stops on an error without the callback, got {baseline}', baseline_output)
    check(code == baseline, f'the callback changed the exit code: {code} != {baseline}', output)
    check(activity_requests(requests) == [], 'activity=apply sends no Live Activity in check mode', output)
    notes = notifications(requests)
    check(len(notes) == 1, f'one notification for the broken run, got {len(notes)}', output)
    note = notes[0]['body']
    check(note['title'] == 'unfinished did not finish', f"title {note['title']}", output)
    check(note['body'].startswith('Stopped in play ') and note['body'].endswith('Check mode'), f"body {note['body']}", output)

    # The API is down: the playbook's own exit code stays (2 for a failed host, 0 otherwise), with a single warning.
    down = {'PUSHWARD_API_URL': closed_port_url(), 'PUSHWARD_ANSIBLE_NOTIFY_ON': 'always'}
    for playbook, args, expected in (('broken.yml', ('--limit', 'alpha,broken'), 2), ('drift.yml', (), 0)):
        baseline, baseline_output = runner.run(playbook, callback=False, args=args)
        code, output = runner.run(playbook, extra_env=down, args=args)
        check(baseline == expected, f'{playbook} exits {expected} without the callback, got {baseline}', baseline_output)
        check(code == baseline, f'with the API down {playbook} exited {code}, expected {baseline}', output)
        warnings = [line for line in output.splitlines() if 'PushWard:' in line]
        check(len(warnings) == 1, f'one warning with the API down, got {warnings}', output)
        check(KEY not in output, 'the key never shows up in the output', output)

    # SIGTERM (a cancelled AWX or CI job, timeout) skips atexit. The run still notifies and ends its
    # card, within the 3 seconds it allows itself, and then dies of the signal as it would have.
    baseline, baseline_output, _took = runner.signalled('longrun.yml', signal.SIGTERM, callback=False)
    code, output, took = runner.signalled('longrun.yml', signal.SIGTERM, extra_env=up, ready=api.started)
    requests = api.take()
    check(baseline == -signal.SIGTERM, f'longrun.yml dies of SIGTERM without the callback, got {baseline}', baseline_output)
    check(code == baseline, f'the callback changed the exit status after SIGTERM: {code} != {baseline}', output)
    check(took < 6, f'stopping took {took:.1f}s after SIGTERM', output)
    _create, _updates, end = check_lifecycle(requests, output)
    check(end['body']['content']['state'] == 'Interrupted', f"interrupted end, got {end['body']['content']['state']}", output)
    notes = notifications(requests)
    check(len(notes) == 1 and notes[0]['body']['title'] == 'longrun did not finish', f'stopped-run notification {notes}', output)
    check(requests.index(notes[0]) < requests.index(end), 'the notification goes out before the end', output)

    api.server.shutdown()
    shutil.rmtree(workdir, ignore_errors=True)
    print('callback_pushward: all checks passed')


if __name__ == '__main__':
    main()
