#!/usr/bin/env python3
"""Install a versioned pre-job hook. Does not start, enable or stop a runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

ROOT = Path(__file__).resolve().parent.parent
KEY = 'ACTIONS_RUNNER_HOOK_JOB_STARTED'


def install(runner: Path, safety: Path) -> dict:
    runner, safety = runner.expanduser().resolve(), safety.expanduser().resolve()
    if runner == safety or runner in safety.parents:
        raise ValueError('hook must be outside the runner application directory')
    if not (runner / '.runner').is_file():
        raise ValueError('expected an existing dedicated runner installation')
    files = {'tts_resources.py': ROOT/'pipeline/tts_resources.py',
             'tts-job-started.sh': ROOT/'ops/tts-job-started.sh'}
    hashes = {name: hashlib.sha256(source.read_bytes()).hexdigest() for name,source in files.items()}
    version = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    target = safety/version
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, source in files.items():
        destination = target/name
        if destination.exists() and hashlib.sha256(destination.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError('immutable installed version differs')
        if not destination.exists():
            shutil.copyfile(source, destination)
            destination.chmod(0o500 if name.endswith('.sh') else 0o400)
    env = runner/'.env'
    env_existed = env.exists()
    original = env.read_bytes() if env_existed else b''
    lines = original.decode().splitlines(keepends=True)
    prior = [line.partition('=')[2].strip() for line in lines if line.startswith(KEY+'=')]
    backup = safety/'backups'/str(time.time_ns())
    backup.mkdir(parents=True, mode=0o700)
    (backup/'runner.env').write_bytes(original)
    (backup/'runner.env').chmod(0o600)
    previous_hook = None
    if prior and Path(prior[-1]).is_file():
        previous_hook = backup/'previous-hook'
        shutil.copyfile(prior[-1], previous_hook)
        previous_hook.chmod(0o600)
    body = ''.join(line for line in lines if not line.startswith(KEY+'='))
    if body and not body.endswith('\n'):
        body += '\n'
    body += f'{KEY}={target / "tts-job-started.sh"}\n'
    temporary = runner/'.env.resource-hook.tmp'
    temporary.write_text(body)
    temporary.chmod(env.stat().st_mode & 0o777 if env.exists() else 0o600)
    os.replace(temporary, env)
    receipt = {'installed_at': time.time(), 'runner':str(runner), 'hook':str(target/'tts-job-started.sh'),
               'version':version, 'sha256':hashes, 'original_env_existed': env_existed,
               'env_backup':str(backup/'runner.env'), 'previous_hook_backup':str(previous_hook) if previous_hook else None,
               'env_before_sha256':hashlib.sha256(original).hexdigest(),
               'env_after_sha256':hashlib.sha256(env.read_bytes()).hexdigest(), 'runner_started':False}
    path = backup/'receipt.json'
    path.write_text(json.dumps(receipt, indent=2)+'\n');path.chmod(0o600)
    return {'receipt': str(path), 'hook': receipt['hook'], 'version':version, 'runner_started':False}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runner',type=Path,default=Path.home()/'.datahot-tts/runner')
    parser.add_argument('--safety',type=Path,default=Path.home()/'.datahot-tts/safety')
    args=parser.parse_args()
    print(json.dumps(install(args.runner,args.safety),sort_keys=True))
