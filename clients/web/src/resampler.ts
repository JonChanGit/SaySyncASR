/** Stateful band-limited resampling; preserves filter history between callbacks. */
export class Resampler {
  private data:number[]=Array(32).fill(0);
  private base=-32;private total=0;private count=0;private ended=false;
  private ratio:number;private cutoff:number;
  constructor(sourceRate:number,targetRate=16000){
    if(!(sourceRate>0&&targetRate>0))throw new Error('Invalid sample rate');
    this.ratio=sourceRate/targetRate;this.cutoff=.45*Math.min(1,targetRate/sourceRate);
  }
  push(input:Float32Array):Float32Array{
    if(this.ended)throw new Error('Resampler closed');
    for(const x of input)this.data.push(Number.isFinite(x)?x:0);
    this.total+=input.length;return this.produce(false);
  }
  flush():Float32Array{
    if(this.ended)return new Float32Array();
    this.ended=true;this.data.push(...Array(33).fill(0));return this.produce(true);
  }
  private produce(final:boolean):Float32Array{
    const result:number[]=[];const last=this.base+this.data.length-1;
    while(true){
      const position=this.count*this.ratio;
      if(position>=this.total||(!final&&Math.floor(position)+32>last))break;
      let sum=0,weights=0;const center=Math.floor(position);
      for(let j=-31;j<=32;j++){
        const d=center+j-position,z=2*this.cutoff*d;
        const sinc=Math.abs(z)<1e-10?1:Math.sin(Math.PI*z)/(Math.PI*z);
        const w=2*this.cutoff*sinc*(.54+.46*Math.cos(Math.PI*d/32));
        sum+=(this.data[center+j-this.base]||0)*w;weights+=w;
      }
      result.push(sum/weights);this.count++;
    }
    const discard=Math.max(0,Math.min(this.data.length,Math.floor(this.count*this.ratio)-32-this.base));
    if(discard){this.data.splice(0,discard);this.base+=discard;}
    return Float32Array.from(result);
  }
}
