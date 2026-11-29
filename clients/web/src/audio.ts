import workletUrl from './capture.worklet.ts?worker&url';
export class AudioCapture{
  private context:AudioContext;private stream:MediaStream;private source:MediaStreamAudioSourceNode;
  private node:AudioWorkletNode;private gain:GainNode;private closed=false;private flushResolve:(()=>void)|null=null;
  private constructor(context:AudioContext,stream:MediaStream,node:AudioWorkletNode){
    this.context=context;this.stream=stream;this.node=node;this.source=context.createMediaStreamSource(stream);this.gain=context.createGain();this.gain.gain.value=0;
  }
  static async prepare(device:string,onAudio:(data:ArrayBuffer)=>void,onLevel:(level:number)=>void,onEnded:()=>void){
    const stream=await navigator.mediaDevices.getUserMedia({audio:{deviceId:device?{exact:device}:undefined,channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:false}});
    let context:AudioContext|undefined;
    try{
      context=new AudioContext();await context.audioWorklet.addModule(workletUrl);
      const capture=new AudioCapture(context,stream,new AudioWorkletNode(context,'qwen-capture'));
      capture.node.port.onmessage=event=>{if(capture.closed)return;if(event.data.type==='audio')onAudio(event.data.buffer);else if(event.data.type==='level')onLevel(event.data.value);else if(event.data.type==='flushed')capture.flushResolve?.();};
      for(const track of stream.getAudioTracks())track.onended=()=>{if(!capture.closed)onEnded();};
      return capture;
    }catch(error){stream.getTracks().forEach(t=>t.stop());await context?.close();throw error;}
  }
  async start(){await this.context.resume();this.source.connect(this.node);this.node.connect(this.gain);this.gain.connect(this.context.destination);}
  async finish(){if(this.closed)return;try{await new Promise<void>((resolve,reject)=>{const timer=setTimeout(()=>reject(new Error('Audio flush timeout')),2500);this.flushResolve=()=>{clearTimeout(timer);resolve();};this.node.port.postMessage({type:'finish'});});}finally{await this.abort();}}
  async abort(){if(this.closed)return;this.closed=true;this.stream.getTracks().forEach(t=>t.stop());this.source.disconnect();this.node.disconnect();this.gain.disconnect();this.node.port.close();await this.context.close();}
}
