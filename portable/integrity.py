"""Create/verify a clean distribution manifest; only enumerate shipped code, never mutable workdata."""
from __future__ import annotations
import hashlib,json,os,re,sys
from pathlib import Path,PurePosixPath
root=Path(__file__).resolve().parent.parent
manifest=root/'portable/package.sha256.json'
# Mutable areas are never hashed or distributed as payload (empty dirs need not be listed).
excluded={'workdata','.venv','.pytest_cache','__pycache__','.git','.mypy_cache'}
ignored_os_files={'desktop.ini','thumbs.db','.ds_store','ehthumbs.db'}
def sensitive(rel):
    p=PurePosixPath(rel);name=p.name.casefold()
    return (name in {'.env','.env.local','credentials.json','secrets.json'} or name.endswith(('.db','.sqlite','.sqlite3','.db-wal','.db-shm','-wal','-shm','.log','.pem','.key','.pfx','.pyc')) or any(a in {'private','raw','rawlogs'} for a in (s.casefold() for s in p.parts)))
def audit_path(p):
    if p.is_symlink() or getattr(p,'is_junction',lambda:False)() or not p.resolve().is_relative_to(root):
        raise ValueError('Outside path or link: '+str(p.relative_to(root)))
def inputs():
    out=[]
    for base,dirs,files in os.walk(root,topdown=True,followlinks=False):
        b=Path(base);dirs[:]=[x for x in dirs if x.casefold() not in excluded]
        for x in dirs:audit_path(b/x)
        for n in files:
            if n.casefold() in ignored_os_files:continue
            p=b/n;rel=p.relative_to(root).as_posix()
            if p==manifest or rel=='SHA256SUMS.txt':continue
            audit_path(p)
            if rel in {'.env','.env.example'} and p.stat().st_size<4096 and all(not row.strip() or row.lstrip().startswith('#') for row in p.read_text(encoding='utf-8-sig').splitlines()):pass
            elif rel in {'.env','.env.example'} or sensitive(rel):raise ValueError('Private/runtime file excluded from deliverables: '+rel)
            out.append(rel)
    return sorted(out)
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    mode=sys.argv[1] if len(sys.argv)==2 else ''
    if mode not in {'create','verify'}:return 2
    names=inputs()
    if mode=='create':
        if manifest.exists():raise ValueError('Manifest exists: create only in fresh candidate staging, never overwrite.')
        rec={s:{'bytes':(root/s).stat().st_size,'sha256':digest(root/s)} for s in names}
        with manifest.open('x',encoding='utf-8',newline='\n') as f:json.dump({'version':1,'hash':'SHA-256','files':rec},f,ensure_ascii=False,indent=2);f.write('\n')
    else:
        audit_path(manifest)
        stored=json.loads(manifest.read_text(encoding='utf-8'))
        rec=stored['files']
        if set(names)!=set(rec):raise ValueError('Manifest membership differs: '+str(sorted(set(names)^set(rec))[:4]))
        for s in names:
            target=root/s
            if target.stat().st_size!=rec[s]['bytes'] or digest(target)!=rec[s]['sha256']:raise ValueError('SHA/size mismatch: '+s)
    print(json.dumps({'mode':mode,'files':len(names),'status':'PASS'}));return 0
if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,KeyError,ValueError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
