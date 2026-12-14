export function inferPath(text) {
    text=String(text ?? '').slice(0,6000);
    // These are illustration topics, never neural activation predictions.
    // Mask quotations without shifting evidence offsets; abstain on obvious reported speech.
    const masked=text.replace(/“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"/g,s=>' '.repeat(s.length));
    const rules=[
        ['hippocampus',/小时候|以前|过去|从前|回忆|想起|记得/g,'回忆主题'],
        ['amygdala',/恐惧|担心|紧张|害怕|焦虑|压抑|压力|难受|委屈|烦躁|不安|沮丧|低落/g,'情绪与压力主题'],
        ['insula',/胸口不舒服|胸闷|心慌|胃紧|胃痛|胸口难受|呼吸急促|喘不过气|透不过气|心里发堵/g,'身体内部感觉主题'],
        ['acc',/左右为难|纠结|两难|内心冲突|矛盾/g,'冲突主题'],
        ['vmPFC',/值得|应该|底线|价值|意义/g,'价值主题'],
        ['dlPFC',/怎么办|怎么做|如何|决定|计划|选择|步骤/g,'规划主题'],
        ['broca',/表达|说出口|讲出来|组织语言|怼回去/g,'语言表达主题'],
        ['wernicke',/没听懂|听懂|话里的意思|理解这句话/g,'听觉语言主题（右侧颞上回仅作示意）'],
        ['precuneus',/我这个人|反思|自我|我是谁|为什么是人|为什么活着/g,'自我参照主题'],
        ['somatosensory',/皮肤|触摸|触觉|发麻|冷热/g,'躯体感觉主题'],
        ['motor',/走路|跑步|动手|抬手|运动|练习动作/g,'动作主题'],
        ['visual',/看见|盯着|屏幕|视觉|刷手机/g,'视觉主题'],
        ['parietal',/分心|专注|走神|注意力|空间方向/g,'注意与空间主题'],
        ['putamen',/习惯|下意识|不知不觉|自动地/g,'习惯主题'],
        ['accumbens',/想要|上瘾|停不下来|奖励|奖赏/g,'奖赏与动机主题'],
        ['thalamus',/睡不好|没睡好|困倦|觉醒|昏昏欲睡|特别累|疲惫|疲倦|累得/g,'疲劳与觉醒主题']
    ];
    const steps=[];
    for(const [id,pattern,topic] of rules){
        for(const match of masked.matchAll(pattern)){
            const prefix=masked.slice(0,match.index).split(/[，。！？；\n]|但是|但|不过|然而/).at(-1);
            if(/(?:朋友|同事|别人|他|她).*(?:说|表示|觉得|认为)|假如|如果|假设/.test(prefix))continue;
            const subject=prefix.match(/朋友|同事|别人|他们|她们|他|她|我/g)?.at(-1);
            const self=/^我/.test(prefix) && !/^我(?:的)?(?:朋友|同事|家人|父母|孩子)/.test(prefix);
            if(subject && subject!=='我' && !self)continue;
            const suffix=masked.slice(match.index+match[0].length).split(/[，。！？；\n]/)[0];
            if(/^(?:不是我的感受|不是我的感觉|并非我的感受)/.test(suffix) || /说不上|谈不上|不确定/.test(prefix))continue;
            if(/(?:不|没|没有|并非|否认|无需|无须)(?:再|很|太|感到|觉得|感觉|有|那么|任何|一点|什么){0,3}$/.test(prefix))continue;
            const evidence=match[0];
            steps.push({id,reason:'措辞「'+evidence+'」匹配'+topic+'；不说明该脑区实际激活。',evidence:[text.slice(match.index,match.index+evidence.length)],provenance:'本地措辞规则 · 非模型判断',offset:match.index});
            break;
        }
    }
    steps.sort((a,b)=>a.offset-b.offset);
    return {source:'措辞到脑区的概念示意 · 非脑测量',steps:steps.map(({offset,...s})=>s),note:steps.length?'按原文首次出现顺序展示；连线表示演示顺序，不是神经通路。':'没有足够明确的主题措辞，本轮不生成脑区路径。'};
}
export function validatePath(value, allowed) {
    if (!value || !Array.isArray(value.steps) || !value.steps.length || value.steps.length > 7) return null;
    if (!value.steps.every(s => allowed.has(s.id) && typeof s.reason === 'string' && s.reason.trim())) return null;
    return {source:'模型推测',steps:value.steps.map(s => ({id:s.id,reason:s.reason.slice(0,160)})),note:'模型依据对话提出的参与假设，时间顺序为动画叙事。'};
}
