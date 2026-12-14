/** Geometry consistency checks only; cannot certify an atlas or millimetre error. */
import {readFile,access} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const root=new URL('../../',import.meta.url);
const sha=b=>createHash('sha256').update(b).digest('hex');
const bytes=await readFile(new URL('mine/config/brain-anatomy.json',root));
const cfg=JSON.parse(bytes);
const shells=[];
for(const side of ['lh','rh']){
    const file=`human/models/pial_Full_obj/${side}.pial.obj`;
    const data=await readFile(new URL(file,root));
    const vertices=data.toString().split(/\r?\n/).filter(l=>l.startsWith('v ')).map(l=>l.trim().split(/\s+/).slice(1,4).map(Number));
    assert.ok(vertices.length>0);
    const min=[0,1,2].map(i=>vertices.reduce((a,v)=>Math.min(a,v[i]),Infinity));
    const max=[0,1,2].map(i=>vertices.reduce((a,v)=>Math.max(a,v[i]),-Infinity));
    shells.push({file,sha256:sha(data),vertices:vertices.length,min,max,points:vertices});
}
const min=[0,1,2].map(i=>Math.min(...shells.map(s=>s.min[i])));
const max=[0,1,2].map(i=>Math.max(...shells.map(s=>s.max[i])));
const center=min.map((v,i)=>(v+max[i])/2);
const ids=new Set();
const nodes=[];
for(const n of cfg.nodes){
    assert.ok(!ids.has(n.id));ids.add(n.id);
    assert.ok(n.position.length===3 && n.position.every(Number.isFinite));
    assert.ok(n.position.every((v,i)=>v>=min[i] && v<=max[i]),`${n.id}: outside shell bounding box`);
    const left=/^(lh\.|Left-)/.test(n.anchor.mesh);
    assert.equal(n.position[0]<0,left,`${n.id}: hemisphere mismatch`);
    const dir=n.anchor.mesh.startsWith('Left-')?'subcortical_obj':'pial_DK_obj';
    let roiPresent=true;try{await access(new URL(`human/models/${dir}/${n.anchor.mesh}`,root));}catch{roiPresent=false;}
    const s=shells[left?0:1];
    let nearest=Infinity;
    for(const p of s.points)nearest=Math.min(nearest,Math.hypot(...p.map((v,i)=>v-n.position[i])));
    const [x,y,z]=n.position;
    nodes.push({id:n.id,label:n.label,hemisphere:left?'左':'右',position:n.position,world:[-(x-center[0]),z-center[2],y-center[1]].map(v=>+v.toFixed(3)),roi:n.anchor.mesh,roiPresent,withinShellBounds:true,nearestPialVertexDistance:+nearest.toFixed(3),accuracy:'uncertified',maximumErrorMm:null});
}
console.log(JSON.stringify({scope:'16 anchors: finite coordinates, hemisphere, shell bounds and shared rigid transform only; nearest surface distance is NOT localization error',configSha256:sha(bytes),shells:shells.map(({points,...s})=>s),transform:'X=-(x-cx); Y=z-cz; Z=y-cy; determinant=+1, distance preserved',center,nodes},null,2));
