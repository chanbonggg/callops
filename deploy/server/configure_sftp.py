"""Configure the dedicated local operator and upload-only account."""
import base64
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

cfg = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / '.config' / 'callops'
base = 'http://127.0.0.1:18085/api/v2'
settings = dict(line.split('=', 1) for line in (cfg / 'sftp.env').read_text().splitlines())
account = 'callops-upload'
authorization = base64.b64encode((
    settings['SFTPGO_DEFAULT_ADMIN_USERNAME'] + ':' + settings['SFTPGO_DEFAULT_ADMIN_PASSWORD']).encode()).decode()

def call(path, payload=None, *, optional=False):
    request = Request(base + path, data=json.dumps(payload).encode() if payload is not None else None,
                      headers={'Content-Type': 'application/json', 'Authorization': authorization})
    try:
        with urlopen(request, timeout=8) as response:
            body = response.read()
            return json.loads(body) if body else {'status': response.status}
    except HTTPError as error:
        if error.code == 404 and optional:
            return None
        # Avoid printing any request details in provisioning errors.
        raise RuntimeError(f'{request.get_method()} {path} HTTP {error.code}') from None

authorization = 'Basic ' + authorization
authorization = 'Bearer ' + call('/token')['access_token']
user = {
    'status': 1,
    'username': account,
    'password': (cfg / 'sftp-upload-password').read_text().strip(),
    'home_dir': '/drop',
    'permissions': {'/': ['list', 'upload', 'rename_files', 'delete_files', 'chtimes']},
    'quota_size': 2 * 1024**3,
    'quota_files': 300,
    'max_sessions': 3,
    'filters': {
        'allowed_ip': ['100.64.0.0/10'],
        'denied_protocols': ['FTP', 'DAV', 'HTTP'],
        'max_upload_file_size': 500 * 1024**2,
        'file_patterns': [{'path': '/', 'allowed_patterns': [
            '*.[wW][aA][vV]', '*.[mM]4[aA]', '*.[mM][pP]3', '*.[aA][mM][rR]', '*.tacitpart'
        ]}],
    },
    'filesystem': {'provider': 0},
}
selector = '/users/' + account
if call(selector, optional=True) is None:
    call('/users', user)
settings = call(selector)
assert settings['quota_files'] == 300 and settings['quota_size'] == 2 * 1024**3
assert set(settings['permissions']['/']) == set(user['permissions']['/'])
assert settings['filters']['max_upload_file_size'] == 500 * 1024**2

action = 'scan-callops-upload-quota'
rule = 'recount-callops-upload-hourly'
if call('/eventactions/' + action, optional=True) is None:
    call('/eventactions', {'name': action, 'type': 5, 'options': {}})
if call('/eventrules/' + rule, optional=True) is None:
    call('/eventrules', {
        'name': rule, 'status': 1, 'trigger': 3,
        'conditions': {'options': {'names': [{'pattern': account}]},
                       'schedules': [{'hour': '*', 'day_of_week': '*', 'day_of_month': '*', 'month': '*'}]},
        'actions': [{'name': action, 'order': 1}],
    })
assert call('/eventrules/' + rule)['status'] == 1
print('SFTP account, ACL and hourly quota scan configured')
