import sys,json
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'runtime'))
from src import eco_rag_gate as gate, rag_store
size = len(rag_store.chunks())
good = gate.health()
blocked = gate.checked_path(root/'README.md')
bad = gate.health()
print(json.dumps(dict(scope='independent offline check (negative test denial is expected)',chunks=size,allow=good,deny=bad)),flush=True)
if size!=92 or good['lastDecision']!='sdk_allow' or blocked is not None or bad['lastDecision']!='sdk_outside_allowlist':
    sys.exit(1)
