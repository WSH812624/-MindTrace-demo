"""Per-cycle digest refusal ledger: fingerprints only, never new user evidence."""
import hashlib

def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def prepare(state, text, background, memory=None, user=None):
    from src.personal_memory import BOUNDARIES
    record=state.get('reference_boundaries')
    if record and record.get('cycle') != state.get('cycle'):
        state.pop('reference_boundaries',None);record=None
    if record and any(w in text for w in BOUNDARIES):
        record['muted']=list(dict.fromkeys(record.get('muted',[])+record.get('last',[])))[-32:]
        if memory is not None and user:
            memory.mute_fingerprints(user,record['muted'])
    muted=set((record or {}).get('muted',[]))
    if background is not None and any(fingerprint(q) in muted for q in background.quotes):
        background.payload='';background.quotes=[]

def record_packed(state, background, system):
    if background is None or not background.payload or background.payload not in system or not background.quotes:
        return
    record=state.setdefault('reference_boundaries',dict(cycle=state.get('cycle'),last=[],muted=[]))
    record['last']=list(dict.fromkeys(fingerprint(q) for q in background.quotes))[:16]
