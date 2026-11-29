import {Resampler} from './resampler';
declare const sampleRate:number;
declare class AudioWorkletProcessor{readonly port:MessagePort;}
declare function registerProcessor(name:string,processor:unknown):void;
class Capture extends AudioWorkletProcessor{
  private converter=new Resampler(sampleRate);private pending=new Int16Array(1600);
  private used=0;private ended=false;private levelFrames=0;
  constructor(){super();this.port.onmessage=event=>{
    if(event.data?.type==='finish'&&!this.ended){
      this.ended=true;this.emit(this.converter.flush());
      if(this.used)this.port.postMessage({type:'audio',buffer:this.pending.slice(0,this.used).buffer});
      this.port.postMessage({type:'flushed'});
    }
  };}
  private emit(samples:Float32Array){for(const s of samples){
    const x=Math.max(-1,Math.min(1,s));this.pending[this.used++]=Math.round(x*(x<0?32768:32767));
    if(this.used===this.pending.length){const buffer=this.pending.buffer;this.port.postMessage({type:'audio',buffer},[buffer]);this.pending=new Int16Array(1600);this.used=0;}
  }}
  process(inputs:Float32Array[][]){
    if(this.ended)return false;const channels=inputs[0];if(!channels?.length)return true;
    const mono=new Float32Array(channels[0].length);
    for(const channel of channels)for(let i=0;i<mono.length;i++)mono[i]+=channel[i]/channels.length;
    this.emit(this.converter.push(mono));this.levelFrames+=mono.length;
    if(this.levelFrames>=sampleRate/10){let e=0;for(const x of mono)e+=x*x;this.port.postMessage({type:'level',value:Math.sqrt(e/Math.max(1,mono.length))});this.levelFrames=0;}
    return true;
  }
}
registerProcessor('qwen-capture',Capture);
