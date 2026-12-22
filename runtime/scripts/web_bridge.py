"""Loopback-only adapter for the existing webpage and the maintained agent runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import urllib.request
from urllib.parse import urlparse, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['MT_WORK_ROOT'] = str(ROOT)
os.environ['MT_PROMPT_DIR'] = str(ROOT / 'spec/prompts')
os.environ['MT_LEXICON'] = str(ROOT / 'docs/asset-risk-lexicon.yaml')
from src.orchestrator import Orchestrator
from src.experts import build_experts
from src.model_client import ModelClient, kimi_all_turns_low_enabled, turn_deadline
from src.state_store import StateStore, effective_confirmed_layers
from src import trace_notes as tn


_SEMANTIC_TOPIC_RULES = (
    ('amygdala', '情绪与压力主题', r'紧张|害怕|恐惧|担心|焦虑|压抑|压力|难受|委屈|烦躁|不安|沮丧|低落|发慌|心虚|发怵|怕出错|怕被看不起|怕丢人|崩溃|压力大|心里沉'),
    ('insula', '躯体与内在感受主题', r'胸口|胸闷|心慌|胃紧|胃痛|发紧|发堵|喘不过气|透不过气|压了块石头|喉咙发紧|心跳快|出汗|手抖'),
    ('hippocampus', '情境与经历线索主题', r'开会|汇报|当众|昨天|上次|那次|以前|小时候|回忆|想起|记得|每次一到|当时'),
    ('acc', '内心冲突与纠结主题', r'纠结|两难|左右为难|矛盾|又想.{0,8}又怕|不知道该不该|挣扎|拿不定主意'),
    ('precuneus', '自我评价与自动念头主题', r'看不起我|不够好|我不行|我这个人|自我|反思|怀疑自己|觉得自己|配不上|没用|脑中冒出|脑子里'),
    ('vmPFC', '规则与价值预期主题', r'必须|应该|一定不能|底线|值得|意义|只要.{0,8}就会|规则|标准'),
    ('dlPFC', '应对与行动规划主题', r'怎么办|怎么做|计划|打算|试一下|下一步|选择|决定|步骤|准备|练习'),
    ('putamen', '习惯与自动反应主题', r'习惯|下意识|不知不觉|总是|每次都|忍不住|控制不住|自动地'),
)

_LAYER_VISUAL_NODE = {
    'L1': ('motor', '行为表现线索'),
    'L2': ('hippocampus', '触发情境线索'),
    'L3': ('amygdala', '情绪感受线索'),
    'L4': ('precuneus', '自动念头线索'),
    'L5': ('vmPFC', '中间规则线索'),
    'L6': ('precuneus', '核心信念线索'),
}


def _layer_cue_flags(state):
    confirmed = effective_confirmed_layers(state)
    evidence = state.get('layer_evidence', {})
    controls = tn.controls(state)
    out = []
    for number in range(1, 7):
        layer = f'L{number}'
        quotes = [q for q in (evidence.get(layer) or []) if isinstance(q, str) and q.strip() and not tn.blocked(state, q)]
        from src.deep_inference import receipt_active as inference_active
        inferred=any(row.get('layer')==layer and inference_active(state,row.get('confirmation') or {}) for row in state.get('layer_history',[]))
        has_ev = bool(quotes) or inferred
        is_confirmed = bool(layer in confirmed and has_ev)
        has_material = bool(tn._materials_for_layer(state, layer, include_exploration_only=True))
        has_cue = bool(has_material or has_ev)
        if is_confirmed:
            st = 'confirmed'
        elif layer == state.get('layer') and state.get('status') == 'overturned':
            st = 'overturned'
        elif has_cue:
            st = 'cue'
        else:
            st = 'unseen'
        out.append({'id': layer, 'confirmed': is_confirmed, 'hasCue': has_cue, 'state': st})
    return out, controls


def _build_visual_hints(state, out, user_text, prev_controls):
    """Build honest, zero-extra-call semantic visual hints strictly consistent with backend state."""
    import re
    layers, controls = _layer_cue_flags(state)
    prev_denied = len((prev_controls or {}).get('denied') or {}) + len((prev_controls or {}).get('blocked_sources') or [])
    now_denied = len(controls.get('denied') or {}) + len(controls.get('blocked_sources') or [])
    prev_revoked = len((prev_controls or {}).get('revoked') or [])
    now_revoked = len(controls.get('revoked') or [])
    prev_limits = sum(len(v) for v in ((prev_controls or {}).get('source_limits') or {}).values())
    now_limits = sum(len(v) for v in (controls.get('source_limits') or {}).values())

    route_name = out.get('route') or 'unknown'
    public_stage = {'root_ask': 'opening', 'heal': 'support', 'narrate': 'summary', 'plan': 'action'}.get(route_name, 'exploring')
    confirmed_layers = [x['id'] for x in layers if x['confirmed']]
    cue_layers = [x['id'] for x in layers if x['hasCue'] and not x['confirmed']]

    suppressed = None
    if now_denied > prev_denied or now_limits > prev_limits:
        suppressed = 'refused'
    elif now_revoked > prev_revoked:
        suppressed = 'withdrawn'
    elif state.get('status') == 'overturned':
        suppressed = 'overturned'
    elif state.get('risk') in ('low', 'high') or state.get('status') in ('paused', 'aborted'):
        suppressed = 'safety_pause'

    if suppressed:
        return {
            'stage': public_stage,
            'suppressedReason': suppressed,
            'confirmedLayers': confirmed_layers,
            'cueLayers': cue_layers,
            'topics': [],
        }

    if route_name == 'root_ask':
        return {
            'stage': 'opening',
            'suppressedReason': None,
            'confirmedLayers': confirmed_layers,
            'cueLayers': cue_layers,
            'topics': [],
        }

    topics = []
    seen_nodes = set()

    # 1. Confirmed layers (highest visual tier)
    for lid in confirmed_layers:
        node_id, label = _LAYER_VISUAL_NODE[lid]
        if node_id not in seen_nodes:
            seen_nodes.add(node_id)
            topics.append({'id': node_id, 'tier': 'confirmed', 'label': f'{lid} {label}', 'reason': f'对应{label}已获用户核对确认（概念示意，非脑测量）。'})

    # 2. Active cue layers (retained, pending confirmation)
    for lid in cue_layers:
        node_id, label = _LAYER_VISUAL_NODE[lid]
        if node_id not in seen_nodes:
            seen_nodes.add(node_id)
            topics.append({'id': node_id, 'tier': 'cue', 'label': f'{lid} {label}', 'reason': f'已留存{label}原话待后续核对（尚未确认，非脑测量）。'})

    # 3. Semantic topics from non-refused current user text + route context (0 extra LLM calls)
    safe_text = '' if tn.blocked(state, user_text or '') else (user_text or '')
    for node_id, topic_name, pattern in _SEMANTIC_TOPIC_RULES:
        if node_id in seen_nodes or len(topics) >= 5:
            continue
        m = re.search(pattern, safe_text)
        if m:
            prefix = safe_text[:m.start()].split('，')[-1].split('。')[-1]
            if re.search(r'(?:不|没|没有|并非|不是)(?:感到|觉得|感觉|那么|太|很)?$', prefix):
                continue
            seen_nodes.add(node_id)
            topics.append({'id': node_id, 'tier': 'semantic', 'label': topic_name, 'reason': f'本轮表达涉及{topic_name}（语义主题概念示意，非脑测量）。'})

    return {
        'stage': public_stage,
        'suppressedReason': None,
        'confirmedLayers': confirmed_layers,
        'cueLayers': cue_layers,
        'topics': topics,
    }
from scripts.human_trial import BudgetClient
from src.personal_memory import PersonalMemoryStore, PREFERENCES, MemoryInputError
from src import entry_diagnostics as diag

class CountingClient:
    def __init__(self, client):
        self.client, self.calls, self.maximum = client, 0, None
    def call(self, *args, **kwargs):
        self.calls += 1
        return self.client.call(*args, **kwargs)

def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value)

def contrast(state):
    # Keep the existing display contract, expose only confirmed sampling.
    records = [{k: r.get(k, '') for k in ('trigger', 'reaction', 'period', 'confirmed')}
               for r in state.get('reaction_log', []) if r.get('confirmed')]
    return {'records': records, 'pending': False, 'hits': [], 'cue': False, 'mode': 'none'}

class Application:
    def __init__(self, storage, maximum, memory_root=None, *, offer_object_ids=False):
        self.offer_object_ids = offer_object_ids
        self.store = StateStore(storage)
        model = ModelClient(api_key='not-configured')
        self.client = CountingClient(model) if maximum is None else BudgetClient(model, maximum)
        self.memory = PersonalMemoryStore(memory_root or Path(storage).parent / (Path(storage).name + '_memory'), enabled=True, allow_cross_session=False, allow_edit=False)
        from src.multisession import MultiSessionService
        self.multi = MultiSessionService(Path(storage).parent / "preview.sqlite3", None, allow_theme_recall=False, scope_risk_by_thread=True)
        self.owner = 'local-web-user'  # Local single-user service; never accept a caller-selected owner.
        if os.getenv("MT_PERSONAL_MEMORY")=="1" and not self.memory._path(self.owner).exists():
            self.memory.set_enabled(self.owner,True)
        self.has_key = False
        self.backend_mode = 'live'
        self.engine = None
        self.lock = threading.Lock()
        self._flight_lock = threading.Lock()
        self.in_flight = 0
        self.diagnostics = diag.from_env()

    def read_state(self, thread):
        if self.multi.feature_enabled:
            from src.state_store import empty_state
            with self.multi.transaction() as db:
                row=db.execute("SELECT state_json FROM sessions WHERE user_id=? AND thread_id=?",(self.owner,thread)).fetchone()
            return json.loads(row[0]) if row else empty_state()
        return self.store.load(thread)

    def features(self):
        from src import preview_cards,rag_store
        return dict(crossTurn=preview_cards.enabled(), combined=preview_cards.enabled(),
                    independentDeep=preview_cards.deep_enabled(),deepInference=__import__('src.deep_inference',fromlist=['enabled']).enabled(),rag=rag_store.enabled(),
                    personalMemory=self.memory.feature_enabled,
                    userMemoryEnabled=bool((self.memory._read(self.owner) or {}).get("enabled")),
                    crossSessionMemory=self.memory.allow_cross_session, memoryEdit=self.memory.allow_edit,
                    multiSession=self.multi.feature_enabled, storage="sqlite" if self.multi.feature_enabled else "json")

    def configure(self, body):
        key, url, model = body.get('key'), body.get('url'), body.get('model')
        if not all(isinstance(v, str) for v in (key, url, model)):
            raise ValueError('模型设置格式无效')
        clean_url = url.strip().rstrip('/')
        clean_model = model.strip()
        if clean_url != 'https://api.moonshot.cn/anthropic/v1/messages' or clean_model != 'kimi-k3.1-pro-highspeed': 
            raise ValueError('Only Kimi Highspeed is allowed')
        parsed = urlparse(clean_url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('模型接口必须为 HTTPS')
        if len(key) > 4000 or not clean_model or len(clean_model) > 200:
            raise ValueError('模型设置格式无效')
        stripped_key = key.strip()
        if stripped_key and not all(33 <= ord(ch) <= 126 for ch in stripped_key):
            raise ValueError('API Key 只能包含可见英文、数字或符号，请检查是否误粘了中文或不可见字符')
        with self.lock:
            self.has_key = bool(stripped_key)
            self.client.client = ModelClient(api_key=stripped_key or 'not-configured', url=clean_url, model=clean_model)
            self.engine = Orchestrator(self.store, build_experts(self.client, offer_object_ids=self.offer_object_ids), personal_memory=self.memory) if self.has_key else None

            self.multi.orchestrator=self.engine

    def memory_action(self, body):
        with self.lock, self.memory.scope(self.owner):
            action = body.get('action')
            if action == 'cross' and not self.memory.allow_cross_session:
                raise MemoryInputError('跨会话读取暂时关闭。')
            if action == 'save' and ('id' in body or 'expectedItem' in body) and not self.memory.allow_edit:
                raise MemoryInputError('编辑记忆暂时关闭。')
            if action == 'save':
                kind, text = body.get('kind'), body.get('text')
                if body.get('consented') is not True:
                    raise MemoryInputError('请先确认是否同意保存这条记忆。')
                if not valid_id(body.get('threadId')):
                    raise MemoryInputError('当前会话无法使用，请返回有效会话后重试。')
                if kind not in ('event','preference'):
                    raise ValueError('invalid kind')
                preference = body.get('preference') if kind == 'preference' else None
                if kind == 'preference' and PREFERENCES.get(preference) != text:
                    raise ValueError('请选择支持的表达偏好')
                # UI event content is explicitly attested as the user's own words.
                if body.get('id'):
                    old=next((x for x in self.memory.items(self.owner) if x['id']==body['id']),None)
                    if not old or old['kind'] != kind: raise ValueError('编辑不能转换记忆类别')
                    if body.get('expectedItem') is not None and body['expectedItem'] != old:
                        raise MemoryInputError('这条记忆已在其他窗口更新，请刷新记忆后重新编辑。')
                    saved = self.memory.edit(self.owner,body['id'],text=text,source_text=text,consented=True,
                                     cues=body.get('cues',[]) if kind=='event' else None,preference=preference)
                else:
                    saved = self.memory.add(self.owner,kind=kind,text=text,source_text=text,origin_thread=body['threadId'],
                                    consented=True,cues=body.get('cues',[]),preference=preference)
            elif action in ('enabled','cross','mute'):
                if not isinstance(body.get('enabled'),bool): raise ValueError('开关必须为布尔值')
                if action=='enabled': self.memory.set_enabled(self.owner,body['enabled'])
                elif action=='cross': self.memory.set_cross_session(self.owner,body.get('id'),body['enabled'])
                else:
                    if not self.memory.allow_cross_session and valid_id(body.get('threadId')):
                        target=next((x for x in self.memory.items(self.owner) if x['id']==body.get('id')),None)
                        if target and target.get('origin_thread')!=body.get('threadId'):
                            raise MemoryInputError('只能操作当前会话的记忆条目。')
                    self.memory.set_muted(self.owner,body.get('id'),body['enabled'])
            elif action=='delete':
                if not isinstance(body.get('id'),str): raise ValueError('记忆标识无效')
                if not self.memory.allow_cross_session and valid_id(body.get('threadId')):
                    target=next((x for x in self.memory.items(self.owner) if x['id']==body.get('id')),None)
                    if target and target.get('origin_thread')!=body.get('threadId'):
                        raise MemoryInputError('只能删除当前会话的记忆条目。')
                self.memory.delete(self.owner,body['id'])
            elif action!='list': raise ValueError('不支持的记忆操作')
            doc = self.memory._read(self.owner)
            if doc is None or (action == 'save' and saved not in doc['items']):
                raise OSError('readback unavailable')
            items = doc['items']
            if not self.memory.allow_cross_session and valid_id(body.get('threadId')):
                tid_filter = body.get('threadId')
                items = [x for x in items if x.get('origin_thread') == tid_filter]
            return {'ok':True,'enabled':doc['enabled'],'items':items,
                    'capabilities':{'crossSessionMemory':self.memory.allow_cross_session,'memoryEdit':self.memory.allow_edit}}

    def contrast_for(self, thread_id):
        if not valid_id(thread_id):
            raise ValueError('会话标识无效')
        return {'ok': True, **contrast(self.read_state(thread_id))}

    def progress(self, thread_id):
        if not valid_id(thread_id):
            raise ValueError('会话标识无效')
        state = self.read_state(thread_id)
        layers, controls = _layer_cue_flags(state)
        from src import material_flow
        return {'ok': True, 'threadId': thread_id, 'current': state['layer'],
                'explorationCurrent': material_flow.exploration_layer(state),
                'deferredLayers': material_flow.budget(state, "")["deferred"],
                'status': state['status'], 'cycle': state['cycle'], 'layers': layers,
                'confirmedCount': sum(1 for x in layers if x['confirmed']),
                'cueCount': sum(1 for x in layers if x['hasCue'] and not x['confirmed']),
                'refusedCount': len(controls.get('denied') or {}) + len(controls.get('blocked_sources') or {}),
                'revokedCount': len(controls.get('revoked') or [])}

    def turn(self, body):
        with diag.turn(self.diagnostics,body.get("runId"),body.get("threadId"),body.get("text")):
            return self._turn(body)

    def _turn(self, body):
        text, tid, rid = body.get('text'), body.get('threadId'), body.get('runId')
        if not valid_id(tid) or not valid_id(rid) or not isinstance(text, str) or not text.strip() or len(text) > 6000:
            raise ValueError('消息或会话标识无效')
        raw_deadline = body.get('deadlineMs')
        deadline_ms = raw_deadline if isinstance(raw_deadline, int) and 10000 <= raw_deadline <= 145000 else 135000
        with self._flight_lock:
            self.in_flight += 1
        try:
            with self.lock:
                if not self.has_key:
                    return {'ok': False, 'error': '请先在网页设置中输入本机新 Key；当前没有调用模型，也没有模拟回复。'}
                if self.client.maximum is not None and self.client.calls >= self.client.maximum:
                    return {'ok': False, 'error': '已达到本次服务的模型请求上限，请停止试用。'}
                prev_state = self.read_state(tid)
                prev_controls = tn.controls(prev_state)
                before = self.client.calls
                with turn_deadline(deadline_ms / 1000.0):
                    out = (self.multi.run_turn(self.owner,tid,text,memory_user_id=self.owner) if self.multi.feature_enabled
                           else self.engine.run_turn(tid, text, memory_user_id=self.owner))
                state = out.get('state') or {}
                diag.outcome(prev_state.get("layer"),state.get("layer"),out)
                degraded = bool(out.get('degraded') or out.get('log_code') == 'model/unavailable' or out.get('route') == 'degraded')
                events = [{'type': 'event', 'node': 'hear', 'intensity': .5, 'note': '已接收本轮表达'}]
                names = {'L1':'act', 'L2':'scene', 'L3':'feel', 'L4':'thought', 'L5':'rule', 'L6':'core'}
                layer = state.get('layer')
                if state.get('risk') == 'none' and state.get('status') not in ('paused','aborted') and layer in effective_confirmed_layers(state):
                    events.append({'type':'event', 'node':names[layer], 'intensity':.65, 'note':'本轮状态已有用户确认材料'})
                for i, event in enumerate(events):
                    event.update(threadId=tid, runId=rid, eventId=f'{rid}-{i}', source='mindtrace-runtime')
                visual_hints = _build_visual_hints(state, out, text, prev_controls)
                public_info = bool(
                    state.get('risk') == 'none'
                    and state.get('status') not in ('paused', 'aborted')
                    and re.search(r'镜像师|溯源师|愈疗师|叙事师|规划师|五(?:位)?专家|角色分工|怎么分工|你是谁|怎么工作|工作流程', text)
                )
                return {'ok':True, 'mode':self.backend_mode, 'route':'degraded' if degraded else 'agent',
                        'reply':out.get('reply', ''), 'publicInfo':public_info, 'state':{'status':state.get('status')},
                        'events':events, 'visualHints':visual_hints, 'contrast':contrast(state),
                        'modelCalls':self.client.calls-before,
                        'requestUsage':{'used':self.client.calls,'limit':self.client.maximum},
                        **({'confirmation_check_fault':out['confirmation_check_fault']}
                           if out.get('confirmation_check_fault') else {})}
        finally:
            with self._flight_lock:
                self.in_flight -= 1

def main():
    token = os.environ['MT_BRIDGE_TOKEN']
    port = int(os.environ.get('MT_BRIDGE_PORT', '8172'))
    ui = os.environ.get('MT_UI', 'http://127.0.0.1:8136')
    maximum = os.environ.get('MT_WEB_MAX_CALLS', 'unlimited')
    app = Application(Path(os.environ.get('MT_WEB_STORAGE', str(ROOT / 'workspace/web_sessions'))), None if maximum == 'unlimited' else int(maximum), offer_object_ids=True)
    fingerprint = hashlib.sha256()
    for folder in ('src', 'spec/prompts', 'knowledge'):
        for p in sorted((ROOT / folder).rglob('*')):
            if p.is_file() and p.suffix in ('.py', '.md', '.json', '.yaml'):
                fingerprint.update(str(p.relative_to(ROOT)).encode()); fingerprint.update(p.read_bytes())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def reply(self, status, obj):
            data=json.dumps(obj,ensure_ascii=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store')
            self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            if self.path in ('/health','/health?eco=1'):
                from src.trace_cue_extract import enabled_layers
                eco = {}
                if self.path == '/health?eco=1' or os.getenv('MT_ECO_MODULE') == 'rag_guard':
                    from src import eco_rag_gate
                    eco = {'ecosystem': {'ragGuard': eco_rag_gate.health()}}
                return self.reply(200, {'ok':True,'mode':app.backend_mode,'hasKey':app.has_key,'busy':app.in_flight > 0,'runtime':str(ROOT),
                                       'version':fingerprint.hexdigest(),
                                       'traceFirstHandoff':os.environ.get('MT_TRACE_FIRST_HANDOFF') == '1',
                                       'kimiAllTurnsLow':kimi_all_turns_low_enabled(),
                                       'l0EntryExtract':os.environ.get('MT_L0_ENTRY_EXTRACT') == '1', 'stageSummary':os.environ.get('MT_STAGE_SUMMARY_CONFIRM') == '1', 'entryDiagnosticEnabled':app.diagnostics is not None, 'entryRawEnabled':bool(app.diagnostics and app.diagnostics.raw_thread), 'naturalSix':os.environ.get('MT_NATURAL_SIX') == '1', 'l5EntryExtract':os.environ.get('MT_L5_ENTRY_EXTRACT') == '1', 'l6EntryExtract':os.environ.get('MT_L6_ENTRY_EXTRACT') == '1',
                                       'features':app.features(),'traceCueExtractLayers':enabled_layers(),
                                       'requestUsage':{'used':app.client.calls,'limit':app.client.maximum},**eco})
            # Node does not send a token on GET. Session data is never exposed here.
            if self.path.startswith('/contrast?'):
                return self.reply(200, {'ok':True,**contrast({})})
            self.reply(404, {'ok':False})
        def do_POST(self):
            if self.headers.get('X-Local-Token') != token:
                return self.reply(403, {'ok':False})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if length < 1 or length > 40000: raise ValueError()
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict): raise ValueError()
                if self.path == '/settings':
                    app.configure(body); return self.reply(200, {'ok':True})
                if self.path == '/memory':
                    try: return self.reply(200,app.memory_action(body))
                    except MemoryInputError as error:
                        return self.reply(400,{'ok':False,'error':str(error)})
                    except ValueError:
                        return self.reply(400,{'ok':False,'error':'这条内容暂时无法保存或修改。'})
                    except OSError:
                        return self.reply(503,{'ok':False,'error':'暂时无法确认操作结果，请先刷新记忆列表。'})
                if self.path == '/progress':
                    return self.reply(200, app.progress(body.get('threadId')))
                if self.path == '/contrast':
                    return self.reply(200, app.contrast_for(body.get('threadId')))
                if self.path == '/turn':
                    out=app.turn(body)
                    for event in out.get('events',[]):
                        try:
                            req=urllib.request.Request(ui+'/api/mine/event',data=json.dumps(event).encode(),headers={'Content-Type':'application/json','X-Local-Token':token})
                            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                            with opener.open(req,timeout=3) as response:
                                event['delivered']=json.load(response).get('accepted',0)>0
                        except Exception: event['delivered']=False
                    return self.reply(200,out)
                self.reply(404, {'ok':False})
            except (ValueError,TypeError): self.reply(400, {'ok':False,'error':'请求格式或设置无效'})
            except Exception: self.reply(500, {'ok':False,'error':'智能体运行异常，未补造结果'})
    ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()

if __name__ == '__main__': main()
