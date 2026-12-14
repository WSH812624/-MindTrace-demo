const $=id=>document.getElementById(id);
export class ReviewPanel {
    constructor(config,actions){
        this.config=config;this.actions=actions;this.previous=null;this.current=null;
        $('j-replay').onclick=actions.replay;
        $('animation-stop').onclick=actions.stop;
        $('review-toggle').onclick=()=>document.body.classList.toggle('review-open');
        for(const name of ['decay','spread','speed','blum']){
            $('s-'+name).oninput=event=>{
                const value=Number(event.target.value);
                $('v-'+name).textContent=name==='speed'?value.toFixed(1)+'×':value.toFixed(3);
                actions.parameter(name,value);
            };
        }
        document.querySelectorAll('[data-toggle]').forEach(button=>{
            if(button.dataset.toggle==='rotate')button.classList.remove('active');
            button.onclick=()=>{
                const on=button.classList.toggle('active');
                if(button.dataset.toggle==='dev'){
                    $('debug-info').hidden=!on;
                    if(on)$('debug-info').textContent=JSON.stringify(this.current,null,2);
                }else actions.toggle(button.dataset.toggle,on);
            };
        });
        $('bridge-state').textContent='正在连接真实事件通道';
        document.querySelector('#panel-right .hint').textContent='事件通道用于核对后端连接；脑区路径为解释性示意，不表示真实神经回路。';
        const presets=[
            ['自我与意义','自我与意义主题的固定示意',['precuneus','vmPFC','dlPFC','broca']],
            ['想起了从前','回忆主题的固定示意',['hippocampus','precuneus','broca']],
            ['情绪与身体','情绪与身体主题的固定示意',['amygdala','insula','acc','dlPFC']]
        ];
        presets.forEach(([name,note,ids])=>{
            const button=document.createElement('button');button.textContent=name;button.title=note;
            button.onclick=()=>actions.play({source:'预设演示 · 无模型调用',note,steps:ids.map(id=>({id,reason:config.nodes.find(n=>n.id===id).anchor.basis}))});
            $('preset-list').append(button);
        });
    }
    reset(){
        this.previous=null;this.current=null;$('journey').replaceChildren();
        $('journey-empty').hidden=false;$('journey-foot').hidden=true;
        $('diff').textContent='还没有上一次可比';
        $('contrast-list').textContent='当前对话还没有已确认的采样。';
    }
    showPath(path){
        this.current=path;
        $('journey-empty').hidden=true;$('journey-foot').hidden=false;
        $('j-meta').textContent=path.source+' · '+path.steps.length+' 步';
        $('journey-empty').hidden=path.steps.length>0;
        $('journey-empty').textContent=path.note || '本轮没有可展示的脑区路径。';
        $('journey-foot').hidden=!path.steps.length;
        $('journey').replaceChildren();
        path.steps.forEach(step=>{
            const item=document.createElement('li');
            item.textContent=this.config.nodes.find(n=>n.id===step.id)?.label||step.id;
            const reason=document.createElement('small');reason.textContent=step.reason;
            if(step.provenance){const origin=document.createElement('small');origin.textContent=step.provenance;item.append(origin);}
            for(const quote of step.evidence || []){const evidence=document.createElement('blockquote');evidence.textContent=quote;item.append(evidence);}
            item.append(reason);$('journey').append(item);
        });
        if(this.previous){
            const before=new Set(this.previous.steps.map(s=>s.id)),after=new Set(path.steps.map(s=>s.id));
            const added=[...after].filter(id=>!before.has(id)).map(id=>this.config.nodes.find(n=>n.id===id)?.label||id);
            $('diff').textContent=added.length?'本次新增展示站点：'+added.join('、'):'两次展示站点相同；这不代表心理变化结论。';
        }
        if(document.querySelector('[data-toggle=dev]').classList.contains('active')){
            $('debug-info').textContent=JSON.stringify(path,null,2);
        }
    }
    beginTurn(){if(this.current)this.previous=this.current;}
    highlight(index){$('journey').children[index]?.classList.add('active');}
    contrast(data){
        this.currentContrast=data;
        $('contrast-list').replaceChildren();
        const records=(data?.records||[]).filter(r=>r.confirmed);
        if(!records.length){$('contrast-list').textContent='当前对话还没有已确认的采样。';return;}
        records.forEach(r=>{const row=document.createElement('p');row.textContent=[r.period,r.trigger,r.reaction].filter(Boolean).join(' · ');$('contrast-list').append(row);});
    }
}
