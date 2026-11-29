import json
import os
import re
import shutil
import subprocess
import sys
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory


TEAM_REPOS = {
    'mgmt-db': 'v0.1.0-rc.1',
    'mgmt-terraform-private': 'main',
    'mgmt-ansible-private': 'main',
}
DB_RELEASE_COMMIT = '57163bf1b571075ec9ce6da68495e24a3f6d32c0'
DEFAULT_AWS_REGION = 'ap-northeast-2'
VERIFIED_RELEASE = 'oci://ghcr.io/albatross-1/mgmt-compose-release:verified'
GIT_ORIGIN = re.compile(
    r'(https://github\.com/|git@github\.com:|ssh://git@(?:github\.com(?::22)?|ssh\.github\.com:443)/)'
    r'Albatross-1/([A-Za-z0-9_-]+)(?:\.git)?', re.IGNORECASE,
)


def write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def env_value(key: str) -> str:
    for line in Path('.env').read_text().splitlines():
        if line.startswith(f'{key}='):
            return line.split('=', 1)[1].strip().strip('"\'')
    return ''


def set_env(key: str, value: str) -> None:
    path = Path('.env')
    lines = [line for line in path.read_text().splitlines() if not line.startswith(f'{key}=')]
    lines.append(f'{key}={value}')
    write_private(path, ('\n'.join(lines) + '\n').encode())


def configure_aws(ops: Path, profile: str) -> None:
    if not re.fullmatch(r'[A-Za-z0-9_.@+-]+', profile):
        raise ValueError('Enter an AWS CLI profile name.')
    result = subprocess.run(
        ['aws', 'configure', 'export-credentials', '--profile', profile,
         '--format', 'process', '--no-cli-pager'],
        capture_output=True, check=False, timeout=60,
    )
    if result.returncode:
        raise ValueError('AWS profile could not be read. Configure it or renew your SSO login on this VM.')
    credentials = json.loads(result.stdout)
    fields = [('aws_access_key_id', credentials.get('AccessKeyId')),
              ('aws_secret_access_key', credentials.get('SecretAccessKey'))]
    if credentials.get('SessionToken'):
        fields.append(('aws_session_token', credentials['SessionToken']))
    if any(not isinstance(value, str) or not re.fullmatch(r'\S+', value) for _, value in fields):
        raise ValueError('AWS CLI returned invalid credentials.')
    snapshot = '[default]\n' + ''.join(f'{key} = {value}\n' for key, value in fields)
    write_private(ops / 'aws' / 'credentials', snapshot.encode())
    set_env('AWS_PROFILE', 'default')
    expiration = credentials.get('Expiration')
    if isinstance(expiration, str) and re.fullmatch(r'[0-9T:.+Z-]+', expiration):
        print(f'AWS credentials configured. Renew and redeploy before {expiration}.')
    else:
        print('AWS profile configured for this VM.')


def optional_file(prompt: str) -> Path | None:
    value = input(prompt).strip()
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_file() or not path.stat().st_size:
        raise ValueError('Enter the path to an existing, nonempty file.')
    return path


def configure_ssh(key_prompt: str, hosts_prompt: str, key_path: Path, hosts_path: Path) -> None:
    key = optional_file(key_prompt)
    if key is None:
        return
    hosts = optional_file(hosts_prompt)
    if hosts is None:
        raise ValueError('Provide the verified SSH known_hosts file for this key.')
    result = subprocess.run(
        ['ssh-keygen', '-y', '-P', '', '-f', str(key)],
        stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=10,
    )
    if result.returncode or not result.stdout.strip():
        raise ValueError('The SSH private key must be readable, restricted to your account and usable noninteractively.')
    write_private(hosts_path, hosts.read_bytes())
    write_private(key_path, key.read_bytes())


def configure_access() -> None:
    ops = Path(os.environ.get('MGMT_OPS_DIR') or env_value('MGMT_OPS_DIR') or './ops')
    profile = input('Your AWS CLI profile (Enter to keep current): ').strip()
    if profile:
        configure_aws(ops, profile)
    registry = optional_file('Approved stacks.json path (Enter to keep current): ')
    if registry is not None:
        data = registry.read_bytes()
        document = json.loads(data)
        if not isinstance(document, dict) or not document.get('stacks'):
            raise ValueError('Expected a stack registry with a nonempty stacks list.')
        write_private(ops / 'inventory' / 'stacks.json', data)
        set_env('MGMT_STACKS_FILE', '/etc/albatross/stacks.json')
    configure_ssh('Your EC2/VMware private key path (Enter to keep current): ',
                  'Verified workload known_hosts path: ',
                  ops / 'ssh' / 'node_key', ops / 'inventory' / 'ssh-known-hosts')
    configure_ssh('Your Git SSH key path for CCE sync (Enter to keep current): ',
                  'Verified Git known_hosts path: ',
                  ops / 'git' / 'deploy_key', ops / 'git' / 'known_hosts')
    print('Access configuration saved on this VM.')


def git_origin(directory: Path) -> re.Match:
    result = subprocess.run(['git', 'config', '--local', '--get', 'remote.origin.url'],
                            cwd=directory, capture_output=True, text=True, check=False)
    match = GIT_ORIGIN.fullmatch(result.stdout.strip())
    if result.returncode or match is None:
        raise ValueError(f'{directory.name}: expected a GitHub.com origin for Albatross-1.')
    return match


def checkout_team_repositories() -> None:
    root = Path.cwd()
    origin = git_origin(root)
    if origin[2].lower() != 'mgmt-docker':
        raise ValueError('Run the installer from the Albatross-1/mgmt-docker checkout.')
    for name, ref in TEAM_REPOS.items():
        destination = root.parent / name
        existing = destination.exists() or destination.is_symlink()
        if existing:
            if destination.is_symlink() or not (destination / '.git').exists():
                raise ValueError(f'{destination} exists. Use a folder with space for the team checkout.')
            if git_origin(destination)[2].lower() != name:
                raise ValueError(f'{destination} is connected to a different repository.')
        else:
            url = f'{origin[1]}Albatross-1/{name}.git'
            subprocess.run(['git', 'clone', '--branch', ref, '--single-branch', url, str(destination)],
                           check=True)
        revision = subprocess.check_output(['git', '-C', str(destination), 'rev-parse', 'HEAD'],
                                           text=True).strip()
        if name == 'mgmt-db':
            if not existing and revision != DB_RELEASE_COMMIT:
                raise ValueError(f'{name} {ref} does not match the approved release commit.')
            if not all((destination / 'sql' / schema).is_file() for schema in
                       ('00_audit_schema.sql', '01_incident_schema.sql')):
                raise ValueError(f'{name} is missing production SQL. Use release {ref} for a new installation.')
        print(f'{name} {revision[:12]}', flush=True)


def login_aws(ops: Path) -> None:
    profile = input('AWS CLI profile name (press Enter for albatross): ').strip() or 'albatross'
    if not re.fullmatch(r'[A-Za-z0-9_.@+-]+', profile):
        raise ValueError('Enter an AWS CLI profile name.')

    identity = ['aws', 'sts', 'get-caller-identity', '--profile', profile, '--no-cli-pager',
                '--cli-connect-timeout', '8', '--cli-read-timeout', '10']
    if subprocess.run(identity, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode:
        def profile_value(key: str) -> bytes:
            return subprocess.run(['aws', 'configure', 'get', key, '--profile', profile],
                                  capture_output=True, check=False).stdout.strip()

        if profile_value('sso_session') or profile_value('sso_start_url'):
            login = ['sso', 'login', '--use-device-code']
        elif profile_value('login_session'):
            login = ['login', '--remote']
        else:
            method = input('AWS login [1: Browser console (default) / 2: Company SSO / 3: Access keys]: ').strip() or '1'
            choices = {'1': ['login', '--remote'], '2': ['configure', 'sso', '--use-device-code'],
                       '3': ['configure']}
            if method not in choices:
                raise ValueError('Choose 1, 2 or 3 and retry.')
            login = choices[method]
        if login[0] == 'login' and not profile_value('region'):
            region = input(f'AWS region [{DEFAULT_AWS_REGION} (Seoul)]: ').strip() or DEFAULT_AWS_REGION
            subprocess.run(['aws', 'configure', 'set', 'region', region, '--profile', profile], check=True)
        subprocess.run(['aws', *login, '--profile', profile], check=True)
        subprocess.run(identity, stdout=subprocess.DEVNULL, check=True)
    configure_aws(ops, profile)


def deploy_verified(docker: list[str], command_env: dict, docker_config: str) -> int:
    checked = subprocess.run([*docker, 'compose', '-f', VERIFIED_RELEASE, 'config', '--format', 'json'],
                             capture_output=True, check=False, env=command_env)
    if checked.returncode:
        raise ValueError('Could not read the verified release. Check GHCR access to mgmt-compose-release.')
    try:
        services = json.loads(checked.stdout)['services']
        frontend = services['gateway']['image']
        api = services['api']['image']
        same_api = all(services[service]['image'] == api for service in
                       ('worker', 'schema', 'monitoring-config', 'db-recovery'))
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError('The verified release is missing its FE or FastAPI image references.') from None
    if (not isinstance(frontend, str) or not isinstance(api, str) or not same_api
            or not re.fullmatch(r'ghcr\.io/albatross-1/mgmt-fe@sha256:[0-9a-f]{64}', frontend)
            or not re.fullmatch(r'ghcr\.io/albatross-1/mgmt-fastapi@sha256:[0-9a-f]{64}', api)):
        raise ValueError('The verified release must contain one pinned FE/FastAPI image pair.')

    images = f'MGMT_FE_IMAGE={frontend}\nMGMT_API_IMAGE={api}\n'.encode()
    pending = Path(docker_config) / 'verified-images.env'
    write_private(pending, images)
    active_env = {**command_env, 'MGMT_IMAGE_ENV_FILE': str(pending)}
    status = subprocess.run(['sh', 'scripts/team-compose.sh', 'deploy'], env=active_env, check=False).returncode
    if status == 0:
        write_private(Path('.env.images'), images)
    return status


def install_team() -> int:
    checkout_team_repositories()
    subprocess.run(['sh', 'scripts/team-compose.sh', 'init'], check=True)
    if not env_value('MGMT_ANSIBLE_DIR'):
        set_env('MGMT_ANSIBLE_DIR', '../mgmt-ansible-private')
    ops = Path(os.environ.get('MGMT_OPS_DIR') or env_value('MGMT_OPS_DIR') or './ops')
    login_aws(ops)
    subprocess.run([sys.executable, 'scripts/prepare-console-auth.py', str(ops / 'secrets'), '--generate'], check=True)
    return registry_interactive('install')


def registry_interactive(command: str) -> int:
    user = input('Your GitHub username: ').strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', user):
        raise ValueError('Enter your GitHub username.')
    with TemporaryDirectory(prefix='albatross-ghcr-') as docker_config:
        command_env = {**os.environ, 'DOCKER_CONFIG': docker_config}
        docker = ['docker']
        if command_env.get('MGMT_DOCKER_SUDO') == '1':
            docker_path = shutil.which('docker')
            if docker_path is None:
                raise ValueError('Docker CLI was not found on this VM.')
            if command == 'install':
                subprocess.run(['sudo', '-v'], check=True)
            docker = ['sudo', '-n', docker_path, '--config', docker_config]
        for _ in range(3):
            with warnings.catch_warnings():
                warnings.simplefilter('error', GetPassWarning)
                token = getpass('GitHub token to download Docker images (classic, read:packages): ').strip()
            if not token:
                print('No token received. Paste the token and press Enter.', file=sys.stderr)
                continue
            login = subprocess.run(
                [*docker, 'login', 'ghcr.io', '--username', user, '--password-stdin'],
                env=command_env, input=token + '\n', text=True, check=False,
            )
            del token
            if login.returncode == 0:
                break
            print('GHCR login failed. Check the token and try again.', file=sys.stderr)
        else:
            raise ValueError('GHCR login did not succeed. Check your GitHub username and package permissions.')
        if command == 'install':
            return deploy_verified(docker, command_env, docker_config)
        action = ['pull', '--policy', 'always', 'gateway', 'api'] if command == 'pull-interactive' else ['deploy']
        return subprocess.run(['sh', 'scripts/team-compose.sh', *action],
                              env=command_env, check=False).returncode


if __name__ == '__main__':
    os.umask(0o077)
    if not sys.stdin.isatty():
        sys.exit('Run this command in a terminal on the VM.')
    try:
        if sys.argv[1] == 'access':
            configure_access()
        elif sys.argv[1] == 'install':
            sys.exit(install_team())
        elif sys.argv[1] in {'pull-interactive', 'deploy-interactive'}:
            sys.exit(registry_interactive(sys.argv[1]))
    except (EOFError, KeyboardInterrupt):
        sys.exit('Cancelled by operator.')
    except json.JSONDecodeError:
        sys.exit('Could not read the expected JSON configuration.')
    except subprocess.TimeoutExpired:
        sys.exit('Credential validation timed out.')
    except GetPassWarning:
        sys.exit('This terminal cannot hide token input. Run the installer in a different terminal.')
    except subprocess.CalledProcessError as error:
        sys.exit(f'Installation stopped after a command failed (exit {error.returncode}). Fix the error above and retry.')
    except (OSError, ValueError) as error:
        sys.exit(str(error))
