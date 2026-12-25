"""Windows judge bootstrap. No installs outside workdata; no model calls."""
from pathlib import Path
import os
import shutil
import subprocess as sp
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT / 'portable'
LOCAL = Path(os.environ.get('LOCALAPPDATA') or Path.home())
PROGRAMS = LOCAL / 'Programs' / 'Python'
PROGRAM_FILES = Path(os.environ.get('ProgramFiles') or r'C:\Program Files')
TOOLS = ROOT / 'workdata' / 'judge-tools'

def find(candidates, probe):
    for cmd in candidates:
        if not cmd[0]:
            continue
        try:
            result = sp.run([*cmd, *probe], text=True, capture_output=True, timeout=12)
            if result.returncode == 0:
                return result.stdout.strip()
        except (OSError, sp.TimeoutExpired):
            continue
    return None

def inside_directory(path):
    if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(ROOT):
        raise RuntimeError('Use a fresh ZIP extraction. The local runtime directory must not be redirected.')

def main():
    import msvcrt
    args = sys.argv[1:]
    extras = args[3:]
    prepared = (len(args) >= 3 and args[0] == "--prepared"
                and len(set(extras)) == len(extras)
                and set(extras) <= {"--smoke", "--warm-eco"})
    offline_smoke = args == ["--offline-smoke"]
    if args and not prepared and not offline_smoke:
        raise RuntimeError("Invalid Windows launch arguments.")
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError('Python 3.14 is required. See README.md.')
    node = args[1] if prepared else find([[shutil.which('node')], [str(PROGRAM_FILES / 'nodejs' / 'node.exe')]],
                ['-p', "process.versions.node.split('.')[0]==='24'?process.execPath:(process.exit(1))"])
    if not node:
        raise RuntimeError('Node.js 24.x is required. See README.md.')
    if not prepared:
        sp.run([sys.executable, '-I', '-B', str(PORTABLE / 'integrity.py'), 'verify'], check=True)
    for directory in (TOOLS.parent, TOOLS, TOOLS / 'py314', ROOT / 'workdata' / 'judge'):
        inside_directory(directory)
    TOOLS.mkdir(parents=True, exist_ok=True)
    lock_path = TOOLS / 'running.lock'
    inside_directory(lock_path)
    with lock_path.open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError('This copy already has a running demo. Use its browser window.') from None
        flags = extras if prepared else ["--smoke"] if offline_smoke else []
        return launch(node, args[2] if prepared else None, flags)

def launch(node, prepared_eco, flags):
    env_dir = TOOLS / 'py314'
    python = env_dir / 'Scripts' / 'python.exe'
    probe_args = ['-I', '-B', '-c', 'import sys;assert sys.version_info[:2]==(3,14);print(sys.executable)']
    actual = find([[str(python)]], probe_args) if python.is_file() else None
    if not actual:
        if env_dir.exists():
            stale = TOOLS / 'py314.stale'
            if stale.exists():
                shutil.rmtree(stale, ignore_errors=True)
            env_dir.rename(stale)
        sp.run([sys.executable, '-I', '-B', '-m', 'venv', '--without-pip', str(env_dir)], check=True)
        actual = find([[str(python)]], probe_args)
    if not actual:
        raise RuntimeError('Local Python could not start. Extract the ZIP into a new directory.')
    yaml_zip = PORTABLE / 'eco' / 'pyyaml-6.0.3-pure.zip'
    site = env_dir / 'Lib' / 'site-packages'
    for directory in (site.parent, site, site / 'yaml'):
        inside_directory(directory)
    # The exact bundled dependency was already verified by the distribution manifest.
    with zipfile.ZipFile(yaml_zip) as bundled:
        for name in bundled.namelist():
            if not name.startswith('yaml/') or not name.endswith('.py') or name.count('/') != 1 or '\\' in name:
                continue
            out = site / name
            inside_directory(out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(bundled.read(name))
    py312 = prepared_eco if prepared_eco is not None else find([[shutil.which('py'), '-3.12'], [shutil.which('python3.12')],
                  [str(LOCAL / 'Python' / 'pythoncore-3.12-64' / 'python.exe')],
                  [str(PROGRAMS / 'Python312' / 'python.exe')],
                  [str(Path.home() / 'AppData' / 'Roaming' / 'uv' / 'python' / 'cpython-3.12.16-windows-x86_64-none' / 'python.exe')]],
                 ['-I', '-B', '-c', 'import sys;assert sys.version_info[:2]==(3,12);print(sys.executable)'])
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('MT_', 'LITM_')) and k.upper() != 'NODE_OPTIONS'}
    env['MT_PORTABLE_PYTHON'] = str(python)
    if py312:
        env['MT_ECO_PYTHON'] = py312
        if '--warm-eco' in flags:
            warm_fresh_eco_runtime(py312)
    else:
        print('Python 3.12 not found. The demo can open, but B may fall back. See README.md.', flush=True)
    check = sp.run([str(python), '-I', '-B', str(PORTABLE / 'judge_check.py')], cwd=ROOT, env={**env, 'MT_ECO_MODULE':'rag_guard','LITM_RAG':'1'})
    if check.returncode:
        if '--smoke' in flags:
            return 1
        print('WARNING: independent permission test failed. See README.md.', flush=True)
    forward = ['--smoke'] if '--smoke' in flags else []
    return sp.call([node, str(PORTABLE / 'launch.mjs'), '--judge', *forward], env=env, cwd=ROOT)


def warm_fresh_eco_runtime(python):
    # First launch of the freshly extracted Python may be slow on Windows.
    # This only primes disk caches. The application must still check the actual
    # read independently, with its unchanged timeout and degradation rules.
    safe_env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'SystemRoot', 'PATH')
                if k in os.environ}
    try:
        sp.run([python, '-I', '-S', '-B', str(PORTABLE / 'eco' / 'permission_worker.py')],
               input=b'{"relative":"runtime/data/rag_chunks.jsonl"}\n',
               stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=6, cwd=ROOT, env=safe_env)
    except (OSError, sp.TimeoutExpired):
        pass

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, sp.SubprocessError, zipfile.BadZipFile) as error:
        print('MindTrace could not start:', error, file=sys.stderr)
        sys.exit(1)
