"""EARS-84 full-suite fixture guard, including inherited Python subprocesses.
Not an OS sandbox. Allow only inspected fixture process shapes and local media tools.
"""
import errno
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

RUN = Path(__file__).resolve().parents[1]
TREE = RUN / 'tree'
REG = RUN / 'ports'
REG.mkdir(mode=0o700, exist_ok=True)
assert Path(os.environ['HOME']).is_relative_to(RUN)
assert Path(os.environ['TMPDIR']).is_relative_to(RUN)
assert os.environ.get('AWS_EC2_METADATA_DISABLED') == 'true'
assert not any(k in os.environ for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','SSLKEYLOGFILE','AWS_PROFILE','AWS_SESSION_TOKEN'))

def note(event, detail):
    record = {'pid': os.getpid(), 'event': event, 'detail': str(detail), 'time': time.time()}
    with (RUN / 'boundaries.jsonl').open('a') as f:
        f.write(json.dumps(record) + '\n')

def loopback(host):
    if isinstance(host, bytes):
        host = host.decode()
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False

def refused(detail):
    note('network-refused', detail)
    raise ConnectionRefusedError(errno.ECONNREFUSED, 'fixture guard refused destination')

OriginalSocket = socket.socket
original_gai = socket.getaddrinfo
class GuardSocket(OriginalSocket):
    def bind(self, address):
        if self.family in (socket.AF_INET,socket.AF_INET6):
            if not loopback(address[0]) or address[1] != 0:
                refused('non-dynamic or non-loopback bind')
        elif self.family != socket.AF_UNIX:
            refused('non-IP/Unix bind')
        return super().bind(address)
    def listen(self, *a):
        result = super().listen(*a)
        if self.family in (socket.AF_INET,socket.AF_INET6):
            port = self.getsockname()[1]
            self._registered_port = port
            (REG / str(port)).write_text(str(os.getpid()))
            note('listener', port)
        return result
    def _check(self,address):
        if self.family not in (socket.AF_INET,socket.AF_INET6):
            refused('non-IP connect')
        host, port = address[:2]
        if not loopback(host) or not (REG / str(port)).exists():
            refused(f'{host}:{port}')
    def connect(self,address):
        self._check(address)
        return super().connect(address)
    def connect_ex(self,address):
        self._check(address)
        return super().connect_ex(address)
    def sendto(self,*a,**kw):
        refused('datagram')
    def sendmsg(self,*a,**kw):
        refused('sendmsg')
    def close(self):
        port = getattr(self, '_registered_port', None)
        if port is not None:
            try:
                (REG / str(port)).unlink()
            except FileNotFoundError:
                pass
            self._registered_port = None
        return super().close()

def gai(host, port, *a, **kw):
    if not loopback(host) and host is not None:
        note('dns-refused', host)
        raise socket.gaierror(socket.EAI_NONAME, 'fixture guard refused DNS')
    return original_gai(host, port, *a, **kw)

socket.socket = GuardSocket
socket.getaddrinfo = gai
socket.getfqdn = lambda host='': host if loopback(host) else 'localhost'
socket.gethostbyname = lambda host: '127.0.0.1' if loopback(host) else refused('DNS')
socket.gethostbyname_ex = lambda host: (host, [], ['127.0.0.1']) if loopback(host) else refused('DNS')
socket.gethostbyaddr = lambda host: (host, [], [host]) if loopback(host) else refused('reverse DNS')

def private(path):
    try:
        return Path(path).resolve().is_relative_to(RUN)
    except (TypeError,ValueError):
        return False

def endpoint_allowed(url):
    u = urlsplit(url)
    return u.scheme == 'http' and loopback(u.hostname) and u.port is not None and (REG / str(u.port)).exists()

ADMIN_COMMANDS = {
    'exec "$PYTHON" -m earshot_relay admin init --contract "$PRIVATE/contract.json" --owner-fd 3 3<"$OWNER_FILE"',
    'exec "$PYTHON" -m earshot_relay admin create --agent assistant --channel phone --receipts --output "$PRIVATE/assistant.token" --owner-fd 3 3<"$OWNER_FILE"',
    'exec "$PYTHON" -m earshot_relay admin revoke "$PRINCIPAL_ID" --owner-fd 3 3<"$OWNER_FILE"',
}
OriginalPopen = subprocess.Popen
class GuardPopen(OriginalPopen):
    def __init__(self, args, *a, **kw):
        if isinstance(args, (str,bytes)) or kw.get('shell'):
            raise AssertionError('fixture guard: arbitrary shell refused')
        cmd = [os.fsdecode(x) for x in args]
        name = Path(cmd[0]).name
        env = dict(kw.get('env') or os.environ)
        kind = None
        if name.startswith('python'):
            kind = 'python'
            if len(cmd) > 2 and cmd[1] == '-m' and cmd[2] == 'earshot_relay':
                pass
            elif len(cmd) > 2 and cmd[1] == '-c' and (
                cmd[2].startswith('from earshot_relay.cli import main;') or
                cmd[2].startswith('import os, sys; from earshot_relay.config import load_settings;') or
                ('held message unexpectedly wrote to provider' in cmd[2] and 'injected crash between pending and alias commits' in cmd[2])):
                pass
            elif len(cmd) > 1 and Path(cmd[1]).resolve() in (
                TREE/'examples/claude-code/earshot_hook.py', TREE/'examples/codex-notify.py'):
                pass
            elif len(cmd) > 1 and private(cmd[1]) and Path(cmd[1]).name == 'supervisor.py':
                assert Path(cmd[1]).read_text() == (TREE/'tests/test_hermes_hook.py').read_text().split("SUPERVISOR = r'''",1)[1].split("'''",1)[0]
            else:
                raise AssertionError('fixture guard: uninspected Python command refused')
            oldpaths = env.get('PYTHONPATH', '').split(os.pathsep)
            paths = [str(RUN/'guard'), *[p for p in oldpaths if p and p != str(RUN/'guard')]]
            # Preserve legacy base-tree source precedence requested by its fixture.
            if str(TREE/'src') not in paths:
                paths += [str(TREE/'src'), str(TREE)]
            env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE='1',
                       PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', EARS84_GUARD='1')
        elif cmd == ['git','archive','4206b81','src','tests']:
            kind = 'read-only legacy archive'
        elif name in ('ffmpeg','ffprobe'):
            kind = 'local media'
            assert all('://' not in part for part in cmd)
            for index, part in enumerate(cmd[:-1]):
                if part == '-i':
                    assert cmd[index+1] == 'pipe:0' or private(cmd[index+1])
            assert cmd[-1] in ('pipe:1','-') or private(cmd[-1])
        elif cmd[0] == '/bin/sh' and len(cmd) == 3 and cmd[1] == '-c' and cmd[2] in ADMIN_COMMANDS:
            kind = 'documented admin shell'
            assert private(env['PRIVATE']) and private(env['OWNER_FILE'])
            # The shell execs Python; sitecustomize must apply in that descendant too.
            env['PYTHONPATH'] = str(RUN/'guard') + os.pathsep + str(TREE/'src') + os.pathsep + str(TREE)
            env['PYTHONDONTWRITEBYTECODE'] = '1'
        elif Path(cmd[0]).resolve() == TREE/'examples/curl.sh':
            kind = 'reviewed curl example'
            assert endpoint_allowed(env['EARSHOT_API_URL'])
            assert env['EARSHOT_API_TOKEN'] == 't'*40
            assert not any(k.lower().endswith('_proxy') and k.lower() != 'no_proxy' for k in env)
        elif Path(cmd[0]).resolve() == TREE/'examples/hermes/earshot-say.sh':
            kind = 'hook with fixture CLI'
            fake_cli = Path(env['PATH'].split(os.pathsep)[0])/'earshot-relay'
            assert private(fake_cli) and fake_cli.is_file()
            assert fake_cli.read_text().startswith('#!/bin/sh\n{ printf ')
        else:
            note('process-refused', cmd[0])
            raise AssertionError('fixture guard: operational subprocess refused')
        assert private(env.get('HOME')) and private(env.get('TMPDIR'))
        kw['env'] = env
        note('process-allowed', kind)
        super().__init__(args, *a, **kw)

subprocess.Popen = GuardPopen

def no_shell(*a,**kw):
    raise AssertionError('fixture guard: os shell/exec fallback refused')
os.system = os.popen = no_shell
for _name in dir(os):
    if _name.startswith(('exec', 'spawn', 'posix_spawn')):
        setattr(os,_name,no_shell)
note('guard-loaded', sys.executable)
