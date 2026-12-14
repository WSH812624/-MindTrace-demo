"""Owner-led natural conversation, explicit request budget, no network by default."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

class BudgetClient:
    def __init__(self,client,maximum):
        if not isinstance(maximum,int) or maximum<1:raise ValueError('positive request cap required')
        self.client,self.maximum,self.calls=client,maximum,0
    def call(self,*args,**kwargs):
        from src.model_client import ModelUnavailable
        if self.calls>=self.maximum:raise ModelUnavailable('trial_request_budget_exhausted')
        self.calls+=1
        return self.client.call(*args,**kwargs)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--confirm-new-key',action='store_true')
    parser.add_argument('--max-calls',type=int)
    parser.add_argument('--output',type=Path,help='Explicit consent to save local user/reply transcript; no private state or prompts')
    args=parser.parse_args()
    if not args.live:
        print(json.dumps(dict(mode='offline_check',model_calls=0,instruction='真人试用需 --live --confirm-new-key --max-calls N；新 Key 只放本机环境变量。'),ensure_ascii=False))
        return 0
    if not args.confirm_new_key or not os.environ.get('MT_API_KEY','').strip() or not args.max_calls or args.max_calls<1:
        parser.error('需要本机新 MT_API_KEY、--confirm-new-key 和明确的正整数 --max-calls；未发请求。')
    if args.output and args.output.exists():parser.error('输出文件已存在，请换一个新文件名，避免覆盖试用记录。')
    # Isolated baseline: do not read personal archives or change normal app defaults.
    os.environ['MT_WORK_ROOT']=str(ROOT);os.environ['MT_PROMPT_DIR']=str(ROOT/'spec/prompts')
    os.environ['MT_LEXICON']=str(ROOT/'docs/asset-risk-lexicon.yaml');os.environ['LITM_RAG']='0'
    from src.model_client import ModelClient
    from src.experts import build_experts
    from src.orchestrator import Orchestrator
    from src.state_store import StateStore
    client=BudgetClient(ModelClient(),args.max_calls)
    transcript=[]
    print('自然说一件你愿意讨论的具体经历。可随时否认、纠正或说不想谈；/quit 结束。记忆与 RAG 均关闭。')
    print('请求次数上限不等于金额上限；若接口补交工具字段，一轮可能消耗两次请求。')
    try:
        with tempfile.TemporaryDirectory(prefix='mindtrace-trial-') as tmp:
            engine=Orchestrator(StateStore(tmp),build_experts(client))
            while client.calls<client.maximum:
                try:text=input('\n你：').strip()
                except EOFError:break
                if text=='/quit':break
                if not text:continue
                result=engine.run_turn('trial',text)
                print('\nMindTrace：'+result['reply'])
                print(f'（累计请求 {client.calls}/{client.maximum}）')
                transcript.append(dict(user=text,reply=result['reply'],model_calls=client.calls,
                    degraded=bool(result.get('degraded') or result.get('log_code')=='model/unavailable')))
                if client.calls>=client.maximum:print('已到请求上限，停止试用，不再发起请求。')
    except KeyboardInterrupt:
        print('\n已结束试用。')
    finally:
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            # Exclusive create: never overwrite a transcript created during the trial.
            with args.output.open('x',encoding='utf-8') as f:
                json.dump(dict(mode='live',model_calls=client.calls,request_cap=client.maximum,
                    memory=False,rag=False,turns=transcript,human_evaluation='NOT_VERIFIED'),f,ensure_ascii=False,indent=2)
    print('结束后请评价：有没有解释清楚；哪里不贴切；否认后有没有修订；最后能带走什么。')
    return 0

if __name__=='__main__':raise SystemExit(main())
