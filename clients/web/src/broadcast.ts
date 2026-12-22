import QRCode from 'qrcode';
import type {Phase,TextEvent} from './api';

interface Status{locked?:boolean;active:boolean;broadcast_id:string|null;state:string;viewers:number;configuration_error?:string|null;}
interface Callbacks{
  phase:()=>Phase;
  changed:()=>void;
  text:(event:TextEvent)=>void;
  clear:()=>void;
}
const label=(state:string)=>({waiting:'广播已连接，等待收音',recording:'正在广播',draining:'正在整理尾音'}[state]||'广播已结束');
const wsUrl=(path:string)=>{const url=new URL(path,location.href);url.protocol=location.protocol==='https:'?'wss:':'ws:';return url;};
function token(){return [...crypto.getRandomValues(new Uint8Array(32))].map(n=>n.toString(16).padStart(2,'0')).join('');}

export class BroadcastUI{
  readonly clientToken=token();
  private ownerSocket:WebSocket|null=null;
  private watchSocket:WebSocket|null=null;
  private owner:{id:string;secret:string;url:string}|null=null;
  private status:Status|null=null;
  private ignored=new Set<string>();
  private requested=new URLSearchParams(location.search).get('watch');
  private watchId:string|null=null;
  private ended=false;
  private joining=false;
  private starting=false;
  private lastSequence=0;
  private reconnect:ReturnType<typeof setTimeout>|undefined;
  private heartbeatTimers=new Map<WebSocket,ReturnType<typeof setInterval>>();
  private closed=false;
  private polling=false;
  private watched=false;
  private reconnecting=false;
  private message='';
  private ownerMessage='';
  private recoveryNotice='';
  private recoveryTimer:ReturnType<typeof setTimeout>|undefined;
  private gap=false;
  private fontMode='';
  private media=matchMedia('(max-width:900px)');
  private node<T extends HTMLElement=HTMLElement>(id:string){return document.getElementById(id)! as T;}

  get locked(){return !!this.status?.locked;}
  get pending(){return this.starting;}
  get owns(){return this.owner!==null;}
  get viewerMode(){return this.watchId!==null||this.requested!==null;}
  get otherBroadcast(){return !!this.status?.active&&this.status.broadcast_id!==this.owner?.id;}
  get invitationDismissed(){return this.otherBroadcast&&!this.watched&&!this.requested&&this.ignored.has(this.status?.broadcast_id||'');}
  get ownerAlert(){return /失败|无法|断开|无效/.test(this.ownerMessage)?this.ownerMessage:'';}
  get viewState(){
    const short=this.ended?'已结束':this.joining?(this.reconnecting?'重连中':'连接中'):!this.watched?'待加入':this.status?.state==='waiting'?'等待收音':this.status?.state==='draining'?'整理中':'已连接';
    return {short,detail:this.recoveryNotice||this.message||(this.ended?'广播已结束':this.watched?label(this.status?.state||'waiting'):'确认加入后接收字幕。'),
      alert:this.recoveryNotice||(!this.ended&&!this.joining?this.message:'')};
  }
  showInvitation(){if(this.status?.broadcast_id)this.ignored.delete(this.status.broadcast_id);this.refresh();}
  private clearRecovery(){clearTimeout(this.recoveryTimer);this.recoveryNotice='';}
  credentials(){return this.owner?{broadcast_id:this.owner.id,publisher_token:this.owner.secret}:{};}

  constructor(private callbacks:Callbacks){
    if(this.requested!==null&&!/^[A-Za-z0-9_-]{16,128}$/.test(this.requested)){this.ended=true;this.message='广播链接无效，请重新扫码。';}
    const panel=document.createElement('section');panel.className='broadcast-panel';
    panel.innerHTML=`<h2>字幕广播</h2><p id="broadcast-owner-state">开启后，局域网设备可观看字幕。</p><button id="broadcast-start" class="broadcast-button">开启字幕广播</button><div id="broadcast-sharing" hidden><p id="broadcast-count">0 人观看</p><details id="sharing-tools" open><summary>观看二维码及链接</summary><canvas id="broadcast-qr" role="img" aria-label="当前广播观看二维码"></canvas><a id="broadcast-link" target="_blank" rel="noopener"></a><div class="broadcast-actions"><button id="broadcast-enlarge">放大二维码</button><button id="broadcast-copy">复制链接</button></div></details><button id="broadcast-end" class="broadcast-button">结束广播</button></div><p id="broadcast-owner-message" role="status"></p>`;
    document.querySelector('.capture-card')!.after(panel);
    const banner=document.createElement('section');banner.className='broadcast-discovery';banner.id='broadcast-discovery';banner.hidden=true;
    banner.innerHTML='<div><strong>发现实时字幕广播</strong><p id="broadcast-invitation">加入后仅接收接下来的字幕。</p></div><div class="broadcast-actions"><button id="broadcast-join">查看广播</button><button id="broadcast-dismiss">暂不查看</button></div>';
    document.querySelector('.workspace')!.before(banner);
    const bar=document.createElement('section');bar.id='broadcast-watchbar';bar.className='broadcast-watchbar';bar.hidden=true;
    bar.innerHTML='<div><h1>字幕广播</h1><p id="broadcast-watch-state" role="status">正在检查广播…</p><p id="broadcast-gap-note" class="broadcast-gap-note" hidden>本次观看曾中断，中断期间的字幕未补发。</p></div><button id="broadcast-exit" class="broadcast-button">退出观看</button>';
    banner.after(bar);
    const dialog=document.createElement('dialog');dialog.className='qr-dialog';dialog.id='broadcast-dialog';
    dialog.innerHTML='<h2>扫码观看实时字幕</h2><canvas id="broadcast-qr-large" role="img" aria-label="放大的当前广播观看二维码"></canvas><p>扫码后确认加入，仅接收之后的字幕。</p><button id="broadcast-dialog-close" class="broadcast-button">关闭</button>';
    document.body.append(dialog);
    this.node('broadcast-start').onclick=()=>this.start();
    this.node('broadcast-end').onclick=()=>this.ownerSocket?.send(JSON.stringify({type:'end'}));
    this.node('broadcast-join').onclick=()=>this.join();
    this.node('broadcast-dismiss').onclick=()=>{if(this.status?.broadcast_id)this.ignored.add(this.status.broadcast_id);this.refresh();};
    this.node('broadcast-exit').onclick=()=>this.exit();
    this.node('broadcast-enlarge').onclick=()=>this.node<HTMLDialogElement>('broadcast-dialog').showModal();
    this.node('broadcast-dialog-close').onclick=()=>this.node<HTMLDialogElement>('broadcast-dialog').close();
    this.node('broadcast-copy').onclick=async()=>{
      if(!this.owner)return;
      const ok=await copyText(this.owner.url);
      this.ownerMessage=ok?'观看链接已复制。':'无法复制，请选择上方链接手动复制。';this.refresh();
    };
    this.media.addEventListener('change',()=>this.refresh());
    window.addEventListener('offline',()=>{this.watchSocket?.close();this.ownerSocket?.close();});
    this.refresh();
    void this.poll();
  }

  refresh(){
    const viewer=this.viewerMode;
    document.body.classList.toggle('watching',viewer);
    this.node('broadcast-watchbar').hidden=!viewer;
    this.node('broadcast-sharing').hidden=!this.owner;
    const start=this.node<HTMLButtonElement>('broadcast-start');
    start.hidden=!!this.owner;
    start.disabled=this.starting||this.callbacks.phase()==='preparing'||this.callbacks.phase()==='draining'||viewer||!!this.status?.configuration_error;
    this.node('broadcast-owner-state').textContent=this.owner?label(this.status?.state||'waiting'):'开启后，局域网设备可观看字幕。';
    this.node('broadcast-owner-message').textContent=this.ownerMessage||this.status?.configuration_error||'';
    this.node('broadcast-count').textContent=`${this.owns?this.status?.viewers??0:0} 人观看`;
    const bid=this.requested!==null?this.requested:this.status?.broadcast_id;
    const available=!!bid&&this.status?.active&&this.status.broadcast_id===bid&&!this.owns;
    const invite=available&&!this.watched&&(!!this.requested||!this.ignored.has(bid!));
    this.node('broadcast-discovery').hidden=!invite;
    this.node('broadcast-invitation').textContent=this.ignored.has(bid||'')?'广播仍在进行，可随时加入。':'加入后仅接收接下来的字幕；当前页面如有文字将清除。';
    this.node<HTMLButtonElement>('broadcast-join').disabled=this.joining;
    this.node('broadcast-join').textContent=this.requested?'加入观看':'查看广播';
    this.node('broadcast-dismiss').hidden=!!this.requested;
    // Keep a manually accessible entry after dismissing the initial invitation.
    if(available&&!this.watched&&this.ignored.has(bid!)&&!this.requested){
      this.node('broadcast-discovery').hidden=false;
      this.node('broadcast-discovery').classList.add('dismissed');
      this.node('broadcast-dismiss').hidden=true;
    }else this.node('broadcast-discovery').classList.remove('dismissed');
    this.node('broadcast-gap-note').hidden=!this.gap;
    this.node('broadcast-watch-state').hidden=false;
    this.node('broadcast-watch-state').textContent=this.recoveryNotice||this.message||(this.ended?'广播已结束':this.watched?label(this.status?.state||'waiting'):this.status&&!available?'广播已结束':'确认加入后开始接收字幕。');
    this.node('http-help').hidden=viewer||(location.protocol!=='http:'||window.isSecureContext);
    if(viewer){
      const mode=this.media.matches?'mobile':'desktop';
      if(mode!==this.fontMode){
        const sizes=mode==='mobile'?[20,28,36]:[28,36,44];
        const card=document.querySelector<HTMLElement>('.transcript-card')!;
        const selected=this.fontMode?parseFloat(card.style.getPropertyValue('--transcript-font-size'))||sizes[1]:sizes[1];
        document.querySelectorAll<HTMLButtonElement>('[data-font-size]').forEach((button,i)=>{
          button.dataset.fontSize=String(sizes[i]);button.textContent=String(sizes[i]);
          button.setAttribute('aria-label',`转写字号 ${sizes[i]} 像素`);button.setAttribute('aria-pressed',String(sizes[i]===selected));
        });
        card.style.setProperty('--transcript-font-size',`${selected}px`);
        this.fontMode=mode;
      }
    }
    this.callbacks.changed();
  }

  async poll(){
    if(this.closed||this.polling||this.owns||this.watched)return;
    this.polling=true;
    try{
      const response=await fetch('/api/v1/broadcast',{cache:'no-store',signal:AbortSignal.timeout(2500)});
      if(!response.ok)return;
      const data:Status=await response.json();
      if(typeof data.active!=='boolean')return;
      this.status=data;
      if(this.requested&&(!data.active||data.broadcast_id!==this.requested)&&!this.watched){this.ended=true;this.message='广播已结束或不存在。';}
      this.refresh();
    }catch{/* Discovery failure must not interrupt microphone capture. */}
    finally{this.polling=false;}
  }

  private heartbeat(ws:WebSocket){
    let seen=performance.now();
    const timer=setInterval(()=>{if(performance.now()-seen>30000)ws.close();},10000);
    this.heartbeatTimers.set(ws,timer);
    return (event:{type:string})=>{seen=performance.now();if(event.type==='ping'){ws.send(JSON.stringify({type:'pong'}));return true;}return false;};
  }
  private clearHeartbeat(ws:WebSocket){clearInterval(this.heartbeatTimers.get(ws));this.heartbeatTimers.delete(ws);}
  start(){
    if(this.starting||this.owns||this.viewerMode||!['idle','recording'].includes(this.callbacks.phase()))return;
    this.starting=true;this.ownerMessage='正在开启广播…';this.refresh();
    const ws=new WebSocket(wsUrl('/api/v1/broadcast/control'));this.ownerSocket=ws;
    const heartbeat=this.heartbeat(ws);
    ws.onopen=()=>ws.send(JSON.stringify({type:'create',client_token:this.clientToken}));
    ws.onmessage=async message=>{
      if(ws!==this.ownerSocket)return;
      let e;try{e=JSON.parse(message.data);}catch{ws.close();return;}
      if(heartbeat(e))return;
      if(e.type==='broadcast_created'){
        this.node<HTMLDetailsElement>('sharing-tools').open=true;this.owner={id:e.broadcast_id,secret:e.publisher_token,url:e.watch_url};this.starting=false;this.ownerMessage='';
        this.status={active:true,broadcast_id:e.broadcast_id,state:e.state,viewers:e.viewers};
        const link=this.node<HTMLAnchorElement>('broadcast-link');link.href=e.watch_url;link.textContent=e.watch_url;
        this.refresh();
        try{
          const options={margin:4,color:{dark:'#0d1414',light:'#ffffff'},errorCorrectionLevel:'M' as const};
          await QRCode.toCanvas(this.node<HTMLCanvasElement>('broadcast-qr'),e.watch_url,{...options,width:192});
          await QRCode.toCanvas(this.node<HTMLCanvasElement>('broadcast-qr-large'),e.watch_url,{...options,width:320});
        }catch{this.ownerMessage='二维码生成失败，请使用观看链接。';this.refresh();}
      }else if(e.type==='broadcast_state'){
        this.status=e;this.refresh();
      }else if(e.type==='broadcast_ended'){
        this.ownerMessage='广播已结束。';this.owner=null;this.starting=false;this.node<HTMLDialogElement>('broadcast-dialog').close();this.refresh();ws.close();
      }else if(e.type==='error'){this.ownerMessage=e.message||'无法开启广播。';this.refresh();ws.close();}
    };
    ws.onclose=()=>{
      this.clearHeartbeat(ws);
      if(this.ownerSocket!==ws)return;
      this.ownerSocket=null;this.owner=null;this.starting=false;
      this.node<HTMLDialogElement>('broadcast-dialog').close();
      if(!this.ownerMessage)this.ownerMessage='广播连接已断开，广播已结束。';
      this.refresh();void this.poll();
    };
    ws.onerror=()=>{this.ownerMessage='无法连接广播服务。';this.refresh();};
  }

  join(){
    if(this.owns||this.joining||this.ended)return;
    const bid=this.requested!==null?this.requested:this.status?.broadcast_id;
    if(!bid)return;
    if(this.callbacks.phase()!=='idle'){
      this.node('broadcast-invitation').textContent='请先结束或取消本机收音，再加入观看。';return;
    }
    this.watchId=bid;this.requested=bid;this.watched=true;this.joining=true;this.message='正在连接广播…';this.callbacks.clear();
    history.replaceState(null,'',`?watch=${encodeURIComponent(bid)}`);
    this.refresh();this.connectWatch();
  }
  private connectWatch(){
    const bid=this.watchId;if(!bid||this.closed||this.ended)return;
    const ws=new WebSocket(wsUrl('/api/v1/broadcast/watch'));this.watchSocket=ws;
    const heartbeat=this.heartbeat(ws);
    ws.onopen=()=>ws.send(JSON.stringify({type:'join',broadcast_id:bid}));
    ws.onmessage=message=>{
      if(ws!==this.watchSocket)return;
      let e;try{e=JSON.parse(message.data);}catch{ws.close();return;}
      if(heartbeat(e))return;
      if(e.broadcast_id&&e.broadcast_id!==bid)return;
      if(e.type==='watch_ready'){
        this.lastSequence=e.sequence;this.joining=false;
        this.status={active:true,broadcast_id:bid,state:e.state,viewers:0};
        this.clearRecovery();this.message='';
        if(this.reconnecting){
          this.gap=true;this.recoveryNotice='已重新连接；中断期间的字幕未补发。';
          this.recoveryTimer=setTimeout(()=>{this.recoveryNotice='';this.refresh();},5000);
        }
        this.reconnecting=false;this.refresh();
      }else if(e.type==='broadcast_state'){
        this.status=e;this.refresh();
      }else if(['partial','final','speaker_update'].includes(e.type)){
        if(typeof e.sequence!=='number'||e.sequence<=this.lastSequence)return;
        this.lastSequence=e.sequence;this.callbacks.text(e as TextEvent);
      }else if(e.type==='broadcast_ended'){
        this.clearRecovery();this.ended=true;this.joining=false;this.message='广播已结束，已收到的文字保留在此页面。';this.refresh();ws.close();
      }else if(e.type==='warning'||e.type==='error'){
        this.clearRecovery();this.message=e.message||'广播暂时不可用。';
        if(e.code==='login_required'||e.code==='viewer_limit'||e.code==='slow_viewer'){this.ended=true;this.joining=false;ws.close();}
        this.refresh();
      }
    };
    ws.onclose=()=>{
      this.clearHeartbeat(ws);
      if(ws!==this.watchSocket)return;
      this.watchSocket=null;
      if(this.ended||this.closed||!this.watchId)return;
      this.clearRecovery();this.joining=true;this.reconnecting=true;this.message='广播连接中断，正在重连；中断期间字幕不会补发。';this.refresh();
      this.reconnect=setTimeout(()=>this.connectWatch(),2000);
    };
    ws.onerror=()=>{/* Close drives the reconnect path. */};
  }
  exit(){
    this.clearRecovery();this.gap=false;clearTimeout(this.reconnect);const old=this.watchSocket;this.watchSocket=null;old?.close();
    if(document.body.dataset.guest==='true'){location.replace('/');return;}
    this.watchId=this.requested=null;this.ended=this.watched=this.joining=this.reconnecting=false;this.message='';
    this.callbacks.clear();history.replaceState(null,'',location.pathname);
    if(this.status?.broadcast_id)this.ignored.add(this.status.broadcast_id);
    this.fontMode='';
    document.querySelector<HTMLElement>('.transcript-card')!.style.removeProperty('--transcript-font-size');
    document.querySelectorAll<HTMLButtonElement>('[data-font-size]').forEach((button,i)=>{
      const size=[28,36,44][i];button.dataset.fontSize=String(size);button.textContent=String(size);button.setAttribute('aria-label',`转写字号 ${size} 像素`);button.setAttribute('aria-pressed',String(i===1));
    });
    this.refresh();
  }
  close(){
    this.clearRecovery();this.closed=true;clearTimeout(this.reconnect);this.ownerSocket?.close();this.watchSocket?.close();
    for(const timer of this.heartbeatTimers.values())clearInterval(timer);
  }
}

export async function copyText(text:string){
  try{if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);return true;}}catch{/* HTTP viewers use a user-initiated fallback below. */}
  const field=document.createElement('textarea');field.value=text;field.style.cssText='position:fixed;left:-9999px';document.body.append(field);field.select();
  let ok=false;try{ok=document.execCommand('copy');}catch{/* Show a readable failure to the user. */}field.remove();return ok;
}
