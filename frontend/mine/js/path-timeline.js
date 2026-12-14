/** One simulation clock for arrivals and pulse travel; no uncancellable wall timers. */
export class PathTimeline {
    constructor({activate,travel}){this.activate=activate;this.travel=travel;this.stop();}
    stop(){this.steps=[];this.index=0;this.elapsed=0;}
    play(steps){
        this.stop();this.steps=steps;this.duration=.9;
        if(steps.length){this.activate(0);this.depart();}
    }
    depart(){
        if(this.index+1<this.steps.length)this.travel(this.steps[this.index].id,this.steps[this.index+1].id,this.duration);
    }
    update(dt){
        if(this.index+1>=this.steps.length)return;
        this.elapsed+=Math.max(0,dt);
        while(this.elapsed+1e-9>=this.duration && this.index+1<this.steps.length){
            this.elapsed-=this.duration;this.index++;this.activate(this.index);this.depart();
        }
    }
}
