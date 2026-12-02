"""Build isolated stdio release hosts from a single committed revision (Python 3.12+)."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
INPUTS = ['.cargo', 'Cargo.toml', 'Cargo.lock', 'crates', 'src']
FILE = Path('src/runtime/session.rs')
DEFAULT = b'pub const SETTLE_DELAY: Duration = Duration::from_millis(300);'
BINARY = 'kss-computer-use'


def early_source(source):
    if source.count(DEFAULT) != 1 or DEFAULT not in source.splitlines():
        raise ValueError('expected exactly one 300 ms SETTLE_DELAY definition; inspect revision')
    return source.replace(DEFAULT, DEFAULT.replace(b'millis(300)', b'millis(0)'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(*cmd):
    return subprocess.check_output(cmd, cwd=ROOT, text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rev', default='HEAD', help='commit, not the dirty working tree')
    parser.add_argument('--out', type=Path, required=True, help='new directory; never overwrites')
    args = parser.parse_args()
    rev = text('git', 'rev-parse', '--verify', '--end-of-options', args.rev + '^{commit}')
    out = args.out.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = {'commit': rev, 'inputs': INPUTS, 'profile': 'release', 'cargo': text('cargo', '-V'),
              'rustc': text('rustc', '-vV'), 'source_delta': str(FILE), 'arms': {}}
    with tempfile.TemporaryDirectory(prefix='settle-build-') as tmp:
        root = Path(tmp)
        source = root / 'source'
        source.mkdir()
        archive = root / 'snapshot.tar'
        subprocess.run(['git', 'archive', '--format=tar', '--output', archive, rev, '--', *INPUTS], cwd=ROOT, check=True)
        report['archive_sha256'] = sha(archive)
        with tarfile.open(archive) as tar:
            tar.extractall(source, filter='data')
        session = source / FILE
        early = early_source(session.read_bytes())
        target = root / 'build'
        report['cargo_lock_sha256'] = sha(source / 'Cargo.lock')
        for ms in (300, 0):
            if ms == 0:
                session.write_bytes(early)
            subprocess.run(['cargo', 'build', '--locked', '--offline', '--release', '--bin', BINARY,
                            '--target-dir', target], cwd=source, check=True)
            dest = out / f'{ms}ms' / BINARY
            dest.parent.mkdir()
            shutil.copy2(target / 'release' / BINARY, dest)
            identity = json.loads(subprocess.check_output([dest, '--mock-backend', '--describe']))
            if identity['backend'] != 'mock' or identity['build']['debug_assertions'] is not False:
                raise ValueError('release mock-only build identity failed')
            report['arms'][str(ms)] = {'binary': str(dest.relative_to(out)), 'sha256': sha(dest),
                                       'session_rs_sha256': sha(session), 'build': identity['build']}
    if report['arms']['0']['sha256'] == report['arms']['300']['sha256']:
        raise ValueError('identical binaries despite source delta; do not run')
    (out / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    print(out / 'manifest.json')


if __name__ == '__main__':
    main()
