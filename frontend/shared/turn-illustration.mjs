import {inferPath} from '../path-inference.mjs';
/** Product-level approximate illustration, separate from strict theme matching. */
export function turnIllustration(text){
 const path=inferPath(text);
 if(!String(text ?? '').trim())return path;
 const steps=[...path.steps];
 if(!steps.some(s=>s.id==='broca'))steps.push({id:'broca',reason:'这一步仅表示已用语言表达；是固定的通用展示，不是对你实际脑活动的判断。',provenance:'通用表达示意 · 未判断具体主题'});
 return {...path,steps,source:'本地近似示意 · 非脑测量',note:path.steps.length?'主题节点按措辞展示，再以语言表达示意收尾；连线是展示顺序。':'未识别具体主题，仅显示通用语言表达示意。'};
}
