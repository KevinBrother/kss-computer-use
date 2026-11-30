#!/usr/bin/env python3
"""Reproducible release screenshot fixture; never instantiate a native backend."""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
INPUTS = ['Cargo.toml', 'Cargo.lock', '.cargo', 'crates', 'src']
CACHE = ROOT / 'target/screenshot-fixture'


def cli(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd).decode().strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as f:  # Never overwrite the first run.
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write('\n')


def snapshot(dest, ref):
    if ref == 'working':
        names = subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard','--',*INPUTS],cwd=ROOT).split(b'\0')
        for name in filter(None,names):
            rel = Path(os.fsdecode(name))
            if (ROOT/rel).is_file():
                (dest/rel).parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(ROOT/rel,dest/rel)
    else:
        # Extract a trusted, version-controlled source snapshot, not a checkout/worktree.
        import tarfile
        with tempfile.TemporaryFile() as fd:
            subprocess.run(['git','archive',ref,'--',*INPUTS],cwd=ROOT,stdout=fd,check=True)
            fd.seek(0)
            with tarfile.open(fileobj=fd) as archive:
                archive.extractall(dest,filter='data')
    h=hashlib.sha256()
    for file in sorted(p for p in dest.rglob('*') if p.is_file()):
        h.update(file.relative_to(dest).as_posix().encode() + b'\0' + bytes.fromhex(sha(file)))
    return h.hexdigest()


def build(a):
    if a.bundle.exists(): raise SystemExit('Choose a new --bundle; refusing overwrite')
    CACHE.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as td:
        src=Path(td)
        digest=snapshot(src,a.source)
        example=src/'examples/screenshot_fixture'
        example.mkdir(parents=True)
        shutil.copy2(HERE/'fixture.rs',example/'main.rs')
        shutil.copy2(HERE/'pixels.rs',example/'pixels.rs')
        # Cargo fingerprints can otherwise reuse the other tree's local rlib when
        # copied files have older mtimes. Separate all products by content, not path.
        fixture_ids = {f: sha(HERE/f) for f in ['pixels.rs','fixture.rs']}
        key = hashlib.sha256((digest + ''.join(fixture_ids.values()) + a.arm).encode()).hexdigest()
        target = CACHE/'build'/key
        env={**os.environ,'CARGO_TARGET_DIR':str(target)}
        args=['cargo','rustc','--release','--locked','--example','screenshot_fixture']
        if a.arm=='raw': args += ['--','--cfg','fixture_raw']
        subprocess.run(args,cwd=src,env=env,check=True)
        a.bundle.mkdir(parents=True)
        exe=a.bundle/'fixture'
        shutil.copy2(target/'release/examples/screenshot_fixture',exe)
        # A moving, uncommitted working tree cannot later be recovered from HEAD.
        evidence = {}
        if a.source == 'working':
            archive = shutil.make_archive(str(a.bundle.resolve()/'sources'), 'gztar', root_dir=src)
            evidence['source_archive_sha256'] = sha(Path(archive))
        save(a.bundle/'build.json',{**evidence,'arm':a.arm,'source_selector':a.source,
            'base_commit':cli('git','rev-parse','HEAD' if a.source=='working' else a.source),
            'source_set_sha256':digest,'cargo_lock_sha256':sha(src/'Cargo.lock'),
            'fixture_files_sha256':fixture_ids,
            'executable_sha256':sha(exe),'cargo_command':args,'rustc':cli('rustc','-Vv'),'cargo':cli('cargo','-V'),
            'build_env':{k:v for k,v in os.environ.items() if k in ('RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','MACOSX_DEPLOYMENT_TARGET') or k.startswith('CARGO_PROFILE_RELEASE_')}})


def measure(a):
    if a.output.exists(): raise SystemExit('Choose a new --output; refusing overwrite')
    if a.samples<1 or a.warmups<0: raise SystemExit('invalid sample count')
    exe=a.bundle.resolve()/'fixture'
    metadata=json.loads((a.bundle/'build.json').read_text())
    if sha(exe)!=metadata['executable_sha256']: raise SystemExit('executable digest mismatch')
    env=dict(os.environ); env.pop('KSS_COMPUTER_USE_TIMING',None)
    t=datetime.datetime.now(datetime.timezone.utc).isoformat()
    result=json.loads(subprocess.check_output([exe,str(a.warmups),str(a.samples)],env=env))
    result.update(build=metadata, started_utc=t, platform=platform.platform(), machine=platform.machine(),
                  cpu=cli('sysctl','-n','machdep.cpu.brand_string') if platform.system()=='Darwin' else platform.processor())
    save(a.output,result)


def compare(a):
    old,new=[json.loads(p.read_text()) for p in (a.before,a.after)]
    if (old['backend'],new['backend'])!=('png','raw'): raise ValueError('expected PNG -> raw arms')
    for field in ['warmups_per_case','measured_per_case','max_px','cpu','machine','platform']:
        if old[field]!=new[field]: raise ValueError(f'{field} mismatch')
    for field in ['fixture_files_sha256','cargo_lock_sha256','cargo','rustc','build_env']:
        if old['build'][field]!=new['build'][field]: raise ValueError(f'build {field} mismatch')
    print('| Content | Source → output | Before P50/P95 ms | After P50/P95 ms | P50 speedup |')
    print('|---|---|---:|---:|---:|')
    kinds = ('ui', 'texture', 'table')
    sizes = ((800,600), (1920,1080), (3024,1964))
    matrix = [(k, s) for s in sizes for k in kinds]
    for arm in (old, new):
        if [(c['kind'], tuple(c['source_px'])) for c in arm['cases']] != matrix:
            raise ValueError('expected all 9 distinct cases in the specified order')
    for o,n in zip(old['cases'],new['cases']):
        for field in ['kind','source_px','observation_px','source_rgba_fnv64','observation_rgba_fnv64']:
            if o[field]!=n[field]: raise ValueError(f'{field} mismatch')
        for c in (o,n):
            if not c['all_rgba_channels_exact'] or len(c['samples_ns'])!=old['measured_per_case']: raise ValueError('invalid pixels or count')
            for p in (50,95):
                ns=sorted(c['samples_ns'])[math.ceil(len(c['samples_ns'])*p/100)-1]
                if not math.isclose(c[f'p{p}_ms'],ns/1e6): raise ValueError('incorrect percentile')
        wh=lambda xy:'×'.join(map(str,xy))
        print(f"| {o['kind']} | {wh(o['source_px'])} → {wh(o['observation_px'])} | {o['p50_ms']:.2f}/{o['p95_ms']:.2f} | {n['p50_ms']:.2f}/{n['p95_ms']:.2f} | {o['p50_ms']/n['p50_ms']:.2f}× |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='cmd', required=True)

    build_cmd = commands.add_parser('build', help='freeze an isolated release executable')
    build_cmd.add_argument('--source', required=True, help='Git commit or working')
    build_cmd.add_argument('--arm', choices=['png', 'raw'], required=True)
    build_cmd.add_argument('--bundle', type=Path, required=True)

    measure_cmd = commands.add_parser('measure', help='collect observations without desktop access')
    measure_cmd.add_argument('--bundle', type=Path, required=True)
    measure_cmd.add_argument('--output', type=Path, required=True)
    measure_cmd.add_argument('--warmups', type=int, default=2)
    measure_cmd.add_argument('--samples', type=int, default=21)

    compare_cmd = commands.add_parser('compare', help='validate pairing and summarize per case')
    compare_cmd.add_argument('before', type=Path)
    compare_cmd.add_argument('after', type=Path)
    args = parser.parse_args()
    {'build': build, 'measure': measure, 'compare': compare}[args.cmd](args)


if __name__ == '__main__':
    main()
