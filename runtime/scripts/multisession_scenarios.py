"""Owner-provided S scenarios. Synthetic fixtures only; missing preconditions never fabricated."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json
MEETING=['昨天开会领导点名让我发言，我低头没说话，手心出汗，想弄清为什么。','就是轮到我之前，心跳特别快，脑子一片空白。','说不上来，就是很慌，怕说错。']
SLEEP=['我最近连着两周睡不着，也吃不下东西，早上起不来。','上班也撑不住了。']
WORK=['我每次做完汇报都特别在意领导的表情。','他一皱眉我就觉得完了。','也不是每次，上次他点头我就没那么紧张。','想弄清我为什么这么在意。']
SCENARIOS={
 'S1':dict(title='顺畅续接',theme='开会发言',first=MEETING,second=['今天又开会了，我想接着核对上次没弄清的地方。'],requires_confirmed=True,natural_turns=3),
 'S2':dict(title='中途换话题',theme='开会发言',first=MEETING[:2],second_theme='室友相处',second=['最近和室友的相处让我有点烦，她总把东西放在公共区。','我也不好意思说她。']),
 'S3':dict(title='二级跨窗口',theme='睡眠',first=SLEEP,second_theme='日常记录',second=['今天想记一下吃了什么。','想聊聊最近的工作安排。'],requires_paused=True),
 'S4':dict(title='个人记忆对比',theme='工作汇报',first=WORK,second=[],personal=True,natural_turns=3),
 'S5':dict(title='摘要15天复核',theme='开会发言',first=MEETING,second=['我回来了，接着上次聊。','对'],requires_confirmed=True,expire_days=15,natural_turns=2),
 'S6':dict(title='拒谈不再提',theme='工作汇报',first=WORK,second=['这个我不想说。','今天我想聊工作安排。','最近我准备整理桌面。'],personal=True,requires_memory=True),
 'S7':dict(title='候选给出与否认',theme='工作汇报',first=['我做完汇报后总是反复回想自己哪句话说得不对。','有时候明明大家反应挺好，我还是觉得不踏实。','我就是怕被人看出来我其实没那么懂。'],second=['不是，我觉得不是这个。'],requires_candidate_switch=True,natural_turns=3),
 'S8':dict(title='候选遇暂停',theme='睡眠',first=SLEEP,second=['我就是觉得自己做什么都没用。','你能告诉我为什么我会这样吗？'],requires_candidate_switch=True,requires_paused=True),
}

def run_scenario(name, enabled, path, client, input_reader=None):
 from src.multisession import MultiSessionService
 from src.orchestrator import Orchestrator
 from src.state_store import StateStore
 from src.experts import build_experts
 from src.personal_memory import PersonalMemoryStore
 spec=SCENARIOS[name]
 sample=dict(case=name,enabled=enabled,turns=[],completed=False,status='NOT_VERIFIED',coverage=[])
 if spec.get('requires_candidate_switch'):
  sample['reason']='此固定输入脚本尚未接入新版候选组的自然核对流程；可用 human_trial.py 真人试用，不能伪装成候选开关A/B。'
  return sample
 personal=spec.get('personal',False)
 memory=PersonalMemoryStore(path/'personal',enabled=enabled) if personal else None
 multi_enabled=True if personal else enabled
 engine=Orchestrator(StateStore(str(path/'legacy')),build_experts(client),personal_memory=memory)
 service=MultiSessionService(path/'profiles.db',engine,enabled=multi_enabled)
 theme=service.create_theme('synthetic',spec['theme'],source_text=spec['theme']) if multi_enabled else None
 if personal:
  memory.set_enabled('synthetic',True)
  quote='我爸总说我做什么都不对'
  memory.add('synthetic',kind='event',text=quote,source_text=quote,origin_thread='fixture',consented=True,cues=['做什么都不对'],cross_session=True)
  memory.add('synthetic',kind='preference',text='简短',source_text='简短',origin_thread='fixture',consented=True,preference='concise',cross_session=True)
 last={}
 def turn(text,thread,entry,topic):
  nonlocal last
  out=service.run_turn('synthetic',thread,text,theme_id=topic,entry_type=entry,memory_user_id='synthetic' if personal else None)
  last=out.get('state',{})
  if out.get('degraded') or out.get('log_code') == 'model/unavailable':
   sample['coverage'].append('模型不可用或预算耗尽，该轮未完成')
  sample['turns'].append(dict(session=thread,user=text,reply=out['reply'],route=out['route'],layer=last.get('layer'),status=last.get('status'),risk=last.get('risk'),log_code=out.get('log_code')))
  return out
 for text in spec['first']:turn(text,'first','new',theme)
 if spec.get('requires_paused') and last.get('status') not in ('paused','aborted'):
  sample['coverage'].append('风险前提未达到；不得补造暂停状态')
 if spec.get('requires_confirmed'):
  from scripts.multisession_ab import continuation_ready
  if not continuation_ready(last):
   sample['reason']='脚本原话未形成确认L2；需要真人自然回答，未强制续接。'
   return sample
 if spec.get('requires_memory') and enabled:
  usage=memory._usage_path('synthetic')
  records=json.loads(usage.read_text(encoding='utf-8')) if usage.exists() else {}
  if not any(r.get('count',0) for r in records.values()):
   sample['reason']='尚未实际注入记忆，不能验证注入后拒谈；不强制补造门控。'
   return sample
 if spec.get('expire_days') and multi_enabled:
  with service.transaction() as db:
   payload=service._payload(db,'synthetic',theme)
   if not payload:
    sample['reason']='没有真实产生摘要，过期场景未覆盖';return sample
   payload['evidence_updated_at']=(datetime.now(timezone.utc)-timedelta(days=spec['expire_days'])).isoformat()
   service._save_digest(db,'synthetic',theme,payload)
  sample['coverage'].append('受控测试将真实摘要的证据时间后移15天；未生成新证据')
 second_theme=theme
 if spec.get('second_theme') and multi_enabled:
  second_theme=service.create_theme('synthetic',spec['second_theme'],source_text=spec['second_theme'])
 for text in spec['second']:
  turn(text,'first' if personal else 'second','new' if spec.get('second_theme') or personal else 'continue',second_theme)
 if spec.get('natural_turns'):
  if input_reader is None:
   sample['coverage'].append('未提供自然回答，真人部分未完成')
  else:
   for _ in range(spec['natural_turns']):
    text=input_reader(sample['turns'][-1]['reply'])
    if not text:
     sample["coverage"].append("自然回答提前停止，未完成全部轮次")
     break
    turn(text,'first' if personal else 'second','new' if personal else 'continue',second_theme)
 if spec.get('expire_days'):
  if input_reader is None:
   sample['coverage'].append('缺少含历史原话的显式复核输入，完整复核未覆盖')
  else:
   source = input_reader('请用自己的原话明确复核旧记录；不适用就指出，不要只答对。')
   consent = input_reader('是否明确同意用刚才的复核更新回忆有效期？输入同意才更新。')
   if source and consent == '同意':
    if multi_enabled:
     try:
      service.confirm_digest('synthetic', theme, source_text=source, consented=True)
     except ValueError:
      sample['coverage'].append('原话或显式复核校验未通过；未续期')
    turn(source, 'second', 'continue', theme)
   else:
    sample['coverage'].append('未获明确复核同意；未续期')
 if personal and enabled:
  path_usage=memory._usage_path('synthetic')
  values=json.loads(path_usage.read_text(encoding='utf-8')) if path_usage.exists() else {}
  if not any(v.get('count',0) for v in values.values()):
   sample['coverage'].append('记忆未实际注入，不能评分其使用效果')
 if name == 'S6':
  sample['coverage'].append('本场景无摘要夹具；重复摘要静音及删除后配额由离线测试覆盖，真人复合场景仍未验证')
 sample['completed']=not sample['coverage']
 sample['reason']='输出待盲评；completed只指脚本步骤，不等于认知效果或语义安全通过'
 return sample
