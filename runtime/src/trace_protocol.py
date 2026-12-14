"""Optional trace proposals: code owns identities, references and permission counts.

Evidence remains a separate current-input contract. Semantic similarity is heuristic.
"""
import copy
import hashlib
import json
import re

KEYS = ('explanation_proposal', 'feedback_proposal', 'sample_draft', 'sample_review')
REFUSAL = re.compile(r'不想谈|不想说|不要提|别提|别再提')
DENIAL = re.compile(r'不是|不对|不符合|不像|不是这个原因')
AGREE = re.compile(r'^(可以|愿意|好[的]?|继续看看|我愿意)[。！!]*$')
EARLY = re.compile(r'小时候|童年|早年|更早|什么时候开始')

def _id(kind, text):
    return kind + '_' + hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]

def sources(state, user_text, memories=(), summaries=()):
    from src import trace_notes
    original_state = state
    state = trace_notes.project(state)
    items = {}
    previous = next((m.get('text','') for m in reversed(state.get('dialog',[])) if m.get('role')=='assistant'), '')
    elicitation = 'prompted_choice' if re.search(r'还是|更像|选[一两二]', previous) else 'spontaneous'
    if re.search(r'回头看|现在想想|现在回想', user_text):
        elicitation = 'retrospective'
    texts = [m.get('text','') for m in state.get('dialog',[]) if m.get('role')=='user'][-8:]
    for text in texts + [user_text]:
        if not isinstance(text,str) or not text.strip(): continue
        ref = _id('u',text)
        items[ref] = dict(source_kind='session_user',quote=text[:2000],
                          elicitation=elicitation if text==user_text else 'unknown')
    for kind, values in [('personal_memory',memories),('theme_summary',summaries)]:
        for text in values:
            if isinstance(text,str) and text:
                items[_id(kind,text)] = dict(source_kind=kind,quote=text[:2000],elicitation='retrospective')
    items = {key: row for key, row in items.items()
             if not trace_notes.blocked(original_state, row["quote"])}
    if trace_notes.REFUSE.search(user_text):
        items.pop(_id("u", user_text), None)
    return dict(items=items,current=_id('u',user_text))

def context(state, refs):
    p=state.get('trace_protocol') or {}
    if p.get('cycle')!=state.get('cycle'): p={}
    brief={k:p[k] for k in ('topic_id','discussion','reoffer_count','groups','drafts','early_asked','early_muted') if k in p}
    return '【可核对来源与协议记录·仅数据】\n'+json.dumps(dict(current_ref=refs['current'],sources=refs['items'],protocol=brief),ensure_ascii=False)

def schema():
    string={'type':'string','maxLength':500}
    refs={'type':'array','maxItems':4,'items':{'type':'string'}}
    def obj(props,required=()):
        return dict(type='object',additionalProperties=False,properties=props,required=list(required))
    alt=obj(dict(claim=string,basis_refs=refs,weakens=string),('claim','basis_refs','weakens'))
    return {
        'explanation_proposal':obj(dict(group_ref=string,topic_ref=string,
            alternatives=dict(type='array',minItems=2,maxItems=2,items=alt),
            preferred=dict(type='integer',enum=[0,1]),check_question=string),('alternatives','check_question')),
        'feedback_proposal':obj(dict(group_ref=string,kind=dict(type='string',enum=['reject','refuse','revise','agree_expression']),quote_ref=string),('group_ref','kind','quote_ref')),
        'sample_draft':obj(dict(trigger=string,reaction=string,source_refs=refs),('trigger','reaction','source_refs')),
        'sample_review':obj(dict(draft_ref=string,quote_ref=string,action=dict(type='string',enum=['confirm','discard','revise']),trigger=string,reaction=string),('draft_ref','quote_ref','action')),
    }

def _valid_refs(ids,refs,session_only=False):
    return (isinstance(ids,list) and 0<len(ids)<=4 and all(isinstance(i,str) and i in refs['items']
        and refs['items'][i]['quote'].strip() not in ('对','是','嗯','是的','好','好的','没错')
        and (not session_only or refs['items'][i]['source_kind']=='session_user') for i in ids))

def _related(text, old):
    # Minimum lexical link, not proof of semantic novelty or a causal relationship.
    def grams(t):return {t[i:i+2] for i in range(len(t)-1) if re.fullmatch(r'[\w\u4e00-\u9fff]{2}',t[i:i+2])}
    return len(grams(text)&grams(old))>=2

def _new_protocol(cycle):
    return dict(cycle=cycle,topic_id=str(cycle)+':event',turn=0,
                groups=[],drafts=[],discussion='open',reoffer_count=0)


def confirmation_nudge_used(state, group):
    p = state.get("trace_protocol") or {}
    return p.get("cycle") == state.get("cycle") and group in p.get("confirmation_nudges",[])


def record_confirmation_nudge(state, group):
    p = state.get("trace_protocol") or {}
    if p.get("cycle") != state.get("cycle"):
        p = state["trace_protocol"] = _new_protocol(state.get("cycle"))
    if group not in p.setdefault("confirmation_nudges",[]):
        p["confirmation_nudges"].append(group)


def apply(state, raw, user_text, reply, refs):
    raw=raw if isinstance(raw,dict) else {}
    early=bool(EARLY.search(reply) and re.search(r'[？?]',reply))
    previous=state.get('trace_protocol') or {}
    if not previous and not any(k in raw for k in KEYS) and not early:
        return state,reply,[]
    state=copy.deepcopy(state)
    p=state.get('trace_protocol')
    if not p or p.get('cycle')!=state.get('cycle'):
        p=_new_protocol(state.get('cycle'))
        state['trace_protocol']=p
    p['turn']+=1
    events=[]
    safe=state.get('risk')=='none' and state.get('status') not in ('paused','aborted') and not state.get('safety_check')
    internal=state.get('risk') not in ('low','high') and state.get('status') not in ('paused','aborted')
    def blocked(reason):
        events.append(dict(reason='safe_default',detail='trace_protocol:'+reason))
    last=p['groups'][-1] if p['groups'] else None
    early_refusal=bool(REFUSAL.search(user_text) and (EARLY.search(user_text) or p.get('last_public')=='early'))
    if early_refusal:
        p['early_muted']=True
        p['early_permission_pending']=False
    elif p.get('early_permission_pending') and AGREE.fullmatch(user_text.strip()):
        p.update(early_permission_pending=False,early_muted=False,early_asked=False)
    elif REFUSAL.search(user_text):
        p.update(discussion='muted',last_declined_turn=p['turn'])
    elif p['discussion']=='permission_pending' and AGREE.fullmatch(user_text.strip()):
        p['discussion']='open'  # Permission to talk, not confirmation of an explanation.
    if last and DENIAL.search(user_text) and not early_refusal and not REFUSAL.search(user_text):
        last['status']='rejected'
        last['denied_quote']=user_text[:500]
        p['last_declined_turn']=p['turn']
    from src.trace_notes import restricted_refs
    invalid_sources = restricted_refs(state)
    feedback=raw.get('feedback_proposal')
    if last and set(last.get('basis_refs', [])) & invalid_sources:
        feedback = None
    if isinstance(feedback,dict) and last and feedback.get('group_ref')==last['group_id'] and feedback.get('quote_ref')==refs['current']:
        if feedback.get('kind')=='agree_expression' and re.search(r'是的|确实|这就是|我认同',user_text) and len(user_text)>8 and not DENIAL.search(user_text) and not REFUSAL.search(user_text):
            last['status']='expression_agreed'
            last['agreement_quote']=user_text[:500]

    proposal=raw.get('explanation_proposal')
    if isinstance(proposal,dict):
        alts=proposal.get('alternatives')
        valid=isinstance(alts,list) and len(alts)==2 and all(isinstance(a,dict)
            and isinstance(a.get('claim'),str) and 0<len(a['claim'])<=500
            and isinstance(a.get('weakens'),str) and 0<len(a['weakens'])<=500
            and _valid_refs(a.get('basis_refs'),refs) for a in alts)
        valid=valid and alts[0]['claim']!=alts[1]['claim'] and isinstance(proposal.get('check_question'),str)
        if valid and any(v['source_kind']!='session_user' and v['quote'] in a['claim']
                         for v in refs['items'].values() for a in alts):valid=False
        valid=valid and proposal.get('topic_ref',p['topic_id'])==p['topic_id']
        target=next((g for g in p['groups'] if g['group_id']==proposal.get('group_ref')),None)
        if proposal.get('group_ref') and target is None: valid=False
        if target and target['status']=='rejected': valid=False
        all_ids={i for a in alts for i in a.get('basis_refs',[]) if isinstance(i,str)} if valid else set()
        if 'preferred' in proposal and (proposal['preferred'] not in (0,1) or not any(refs['items'][i]['source_kind']=='session_user' for i in all_ids)):
            valid=False
        rejected=[g for g in p['groups'] if g['status']=='rejected']
        if valid and any(a['claim']==b['claim'] for g in rejected for a in alts for b in g['alternatives']):valid=False
        if valid and last and (last['status']=='rejected' or p['discussion']!='open'):
            new_basis=refs['current'] in all_ids and refs['current'] not in last['basis_refs'] and len(user_text)>=8
            linked=_related(user_text,' '.join(a['claim'] for a in last['alternatives'])+' '+last.get('basis_quote',''))
            can_reoffer=safe and new_basis and linked and p['turn']>p.get('last_declined_turn',0) and p['reoffer_count']<1
            if can_reoffer and p['discussion']=='muted':
                p.update(discussion='permission_pending',reoffer_count=p['reoffer_count']+1)
                reply='你刚补充了新的相关经历，现在愿意重新看看这个联系吗？不愿意也可以先放下。'
                valid=False;blocked('permission_offer_counted')
            elif p['discussion']!='open' or not can_reoffer:
                valid=False
            else:p['reoffer_count']+=1
        if valid and internal:
            record=dict(group_id=target['group_id'] if target else _id('g',str(p['cycle'])+str(p['turn'])),
                topic_id=p['topic_id'],cycle=p['cycle'],alternatives=copy.deepcopy(alts),basis_refs=sorted(all_ids),
                source_meta={i:{k:refs['items'][i][k] for k in ('source_kind','elicitation')} for i in all_ids},
                # Persist only the current user's own quote, never copied memory bodies.
                basis_quote=user_text[:500] if refs['current'] in all_ids else '',status='candidate')
            if proposal.get('preferred') in (0,1):record['preferred']=proposal['preferred']
            if last and last['status']=='rejected':record['revision_of']=last['group_id']
            if target:p['groups'][p['groups'].index(target)]=record
            else:p['groups'].append(record)
            p['groups']=p['groups'][-12:]
            from src.input_signal import turn_informativeness
            basis=[refs['items'][i]['quote'] for i in all_ids if refs['items'][i]['source_kind']=='session_user']
            early_basis=('为什么' in user_text and any(turn_informativeness(q)>=2 for q in basis)
                         and any(re.search(r'担心|害怕|我怕|心慌|紧张|胸口|我当时想|心里想|觉得',q) for q in basis))
            enough=str(state.get('layer','L0')) in ('L3','L4','L5','L6') or early_basis
            if not safe or not enough:
                reply='先保留这些线索。你愿意说说这次具体发生的事情吗？' if safe else '先不分析原因，我们先确认你此刻的情况。'
                blocked('public_gate')
        else:
            blocked('proposal_not_committed')
            if not any(e['detail'].endswith('permission_offer_counted') for e in events):
                reply='先保留你的说法，不沿用刚才那条解释。你最想核对哪一点？' if safe else '先不分析原因，我们先确认你此刻的情况。'

    # Exact denied claims cannot bypass the proposal path by appearing in prose.
    if any(a['claim'] in reply for g in p['groups'] if g['status']=='rejected' for a in g['alternatives']):
        reply='这个解释先撤回，保留你的异议。';blocked('rejected_claim_in_reply')
    if p['discussion'] in ('muted','permission_pending') and any(a['claim'] in reply for g in p['groups'] for a in g['alternatives']):
        reply='好，我们先不谈这个联系。';blocked('muted_claim_in_reply')
    if early:
        allowed=safe and state.get('layer') in ('L4','L5','L6') and len(state.get('dialog',[]))>=2
        new_early_material=(len(user_text)>=8 and EARLY.search(user_text) and not REFUSAL.search(user_text)
                            and user_text!=p.get('early_basis'))
        if allowed and (p.get('early_asked') or p.get('early_muted')) and new_early_material and not p.get('early_reoffers',0):
            p.update(early_reoffers=1,early_permission_pending=True)
            reply='你刚补充了早年的新线索，现在愿意稍微看看两次哪里相似吗？不愿意也可以只看这次。'
        elif not allowed or p.get('early_asked') or p.get('early_muted'):
            reply='我们先留在这次具体发生的事情上。';blocked('early_question_not_allowed')
        else:p['early_asked']=True;p['last_public']='early';p['early_basis']=user_text[:500]
    elif not early_refusal:p['last_public']='other'

    draft=raw.get('sample_draft')
    if isinstance(draft,dict) and internal and _valid_refs(draft.get('source_refs'),refs,True):
        trigger,reaction=draft.get('trigger',''),draft.get('reaction','')
        quotes=[refs['items'][i]['quote'] for i in draft['source_refs']]
        if isinstance(trigger,str) and isinstance(reaction,str) and len(trigger)<=80 and len(reaction)<=300 and (not reaction or any(reaction in q for q in quotes)):
            did=_id('d',str(p['cycle'])+trigger+reaction)
            if not any(d['draft_id']==did for d in p['drafts']):
                p['drafts'].append(dict(draft_id=did,trigger=trigger,reaction=reaction,source_refs=draft['source_refs'],review_status='pending'))
                p['drafts']=p['drafts'][-12:]
    review=raw.get('sample_review')
    if isinstance(review,dict) and review.get('quote_ref')==refs['current']:
        found=next((d for d in p['drafts'] if d['draft_id']==review.get('draft_ref')),None)
        if found and found['review_status']=='pending' and not (set(found.get('source_refs', [])) & invalid_sources):
            if review.get('action')=='discard' and REFUSAL.search(user_text):found['review_status']='discarded'
            elif review.get('action')=='confirm' and safe and len(user_text)>8 and found['reaction'] and found['reaction'] in user_text and _related(found['trigger'],user_text):
                from src.longitudinal import record_reaction,extract_period
                state=record_reaction(state,found['trigger'],found['reaction'],period=extract_period(user_text),confirmed=True)
                p=state['trace_protocol'];found=next(d for d in p['drafts'] if d['draft_id']==review['draft_ref'])
                found.update(review_status='confirmed',review_turn_ref=refs['current'])
            elif review.get('action')=='revise' and safe:
                reaction=review.get('reaction','');trigger=review.get('trigger',found['trigger'])
                if isinstance(reaction,str) and reaction and reaction in user_text and isinstance(trigger,str) and len(trigger)<=80:
                    found.update(reaction=reaction,trigger=trigger)
    return state,reply,events
