import type {Phase} from './api';
import type {BroadcastUI} from './broadcast';

interface State{phase:Phase;ready:boolean;busy:boolean;needsSecureInput:boolean;broadcast?:BroadcastUI;}

/** Relocate existing controls, never clone them or recreate capture/connections. */
export class MobileLayout{
  private media=matchMedia('(max-width:900px)');
  private homes=new Map<HTMLElement,Comment>();
  private active=false;
  private state:State|null=null;
  private lastViewer=false;
  private header:HTMLElement;
  private dialog:HTMLDialogElement;
  private button:HTMLButtonElement;
  private node<T extends HTMLElement=HTMLElement>(id:string){return document.getElementById(id)! as T;}

  constructor(private resized:()=>void){
    this.header=document.createElement('header');this.header.className='mobile-header';
    this.header.innerHTML='<div class="mobile-heading"><h1 id="mobile-title">实时转写</h1><button id="mobile-state" type="button" aria-label="查看连接与服务详情">连接中</button><span id="mobile-timer-slot"></span></div><div id="mobile-record-slot"><button id="mobile-invitation" type="button" aria-label="查看可用广播" hidden>广播</button></div><button id="mobile-menu" type="button" aria-label="打开工具菜单" aria-haspopup="dialog" aria-controls="mobile-tools" aria-expanded="false">•••</button>';
    document.getElementById('app')!.prepend(this.header);
    this.dialog=document.createElement('dialog');this.dialog.id='mobile-tools';this.dialog.className='mobile-tools';
    this.dialog.setAttribute('aria-labelledby','mobile-tools-title');
    this.dialog.innerHTML='<div class="mobile-tools-header"><h2 id="mobile-tools-title">工具与设置</h2><button id="mobile-close" type="button" aria-label="关闭工具菜单" autofocus>关闭</button></div><div class="mobile-tools-body"><section id="mobile-text-tools" aria-label="字幕工具"></section><section id="mobile-capture-tools" aria-label="收音设置"></section><section id="mobile-broadcast-tools" aria-label="广播设置"></section><section id="mobile-details" aria-labelledby="mobile-details-title"><h3 id="mobile-details-title">连接与服务</h3></section><section id="mobile-viewer-tools" aria-label="观看操作"></section><section id="mobile-help" aria-labelledby="mobile-help-title"><h3 id="mobile-help-title">帮助与隐私</h3><p>文字仅保留在当前页面，刷新或关闭后不恢复。观看广播无需麦克风权限。</p></section></div>';
    document.body.append(this.dialog);
    const alert=document.createElement('div');alert.id='mobile-alert';alert.setAttribute('role','status');alert.hidden=true;
    document.querySelector('main')!.prepend(alert);
    this.button=this.node<HTMLButtonElement>('mobile-menu');
    this.button.onclick=()=>this.open();
    this.node('mobile-close').onclick=()=>this.dialog.close();
    this.node('mobile-state').onclick=()=>this.open(this.state?.needsSecureInput&&!this.state.broadcast?.viewerMode?'mobile-help':'mobile-details');
    this.node('mobile-invitation').onclick=()=>this.state?.broadcast?.showInvitation();
    this.dialog.addEventListener('click',event=>{
      const r=this.dialog.getBoundingClientRect();
      if(event.target===this.dialog&&(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom))this.dialog.close();
    });
    this.dialog.addEventListener('close',()=>{
      this.button.setAttribute('aria-expanded','false');
      if(this.media.matches)this.button.focus({preventScroll:true});
      this.resized();
    });
    for(const selector of ['#record','#timer','.transcript-tools','.capture-card','.broadcast-panel','#service','#broadcast-watch-state','#broadcast-gap-note','#broadcast-exit','#http-help']){
      const node=document.querySelector<HTMLElement>(selector)!;
      const home=document.createComment(`home ${selector}`);node.before(home);this.homes.set(node,home);
    }
    this.media.addEventListener('change',()=>this.layout());
    window.addEventListener('resize',()=>{if(this.state)this.sync(this.state);});
    window.visualViewport?.addEventListener('resize',()=>this.resized());
    this.layout();
  }

  private layout(){
    if(this.media.matches&&!this.active){
      this.node('mobile-record-slot').prepend(this.node('record'));
      this.node('mobile-timer-slot').append(this.node('timer'));
      for(const [target,selector] of [['mobile-text-tools','.transcript-tools'],['mobile-capture-tools','.capture-card'],['mobile-broadcast-tools','.broadcast-panel'],['mobile-details','#service'],['mobile-details','#broadcast-watch-state'],['mobile-details','#broadcast-gap-note'],['mobile-viewer-tools','#broadcast-exit'],['mobile-help','#http-help']]){
        this.node(target).append(document.querySelector(selector)!);
      }
      this.active=true;
    }else if(!this.media.matches&&this.active){
      if(this.dialog.open)this.dialog.close();
      for(const [node,home] of this.homes)home.after(node);
      this.active=false;
    }
    if(this.state)this.sync(this.state);
    this.resized();
  }

  open(section?:string){
    if(!this.active)return;
    if(!this.dialog.open){this.dialog.showModal();this.button.setAttribute('aria-expanded','true');}
    if(section)requestAnimationFrame(()=>this.node(section).scrollIntoView({block:'start',behavior:'instant'}));
  }

  finishAction(){if(this.active&&this.dialog.open)this.dialog.close();}

  sync(state:State){
    this.state=state;
    if(!this.active)return;
    const b=state.broadcast,viewer=!!b?.viewerMode;
    if(viewer!==this.lastViewer&&this.dialog.open)this.dialog.close();
    this.lastViewer=viewer;
    this.header.dataset.phase=state.phase;this.header.dataset.viewer=String(viewer);
    const title=viewer?'字幕广播':'实时转写';
    this.node('mobile-title').textContent=document.body.dataset.locked==='true'?'已锁定':viewer?'字幕广播':innerWidth<=360?'开放':'开放转写';
    this.node('mobile-title').setAttribute('aria-label',title+(document.body.dataset.locked==='true'?'，已锁定':'，开放转写'));
    let short:string,detail:string;
    if(viewer){short=b!.viewState.short;detail=b!.viewState.detail;}
    else{
      short=state.phase==='recording'?(b?.owns?'广播中':'收音中'):state.phase==='draining'?'整理中':state.phase==='preparing'?'准备中':state.needsSecureInput?'需安全收音':!state.ready?'未就绪':state.busy?'使用中':b?.owns?'等待收音':'已就绪';
      detail=state.needsSecureInput?'此浏览器需要HTTPS或安全收音设置。':this.node('service-text').textContent||short;
    }
    this.node('mobile-state').textContent=short;
    this.node('mobile-state').title=detail;
    this.node('mobile-state').setAttribute('aria-label',`${detail}，查看详情`);
    this.node('mobile-capture-tools').hidden=viewer;
    this.node('mobile-broadcast-tools').hidden=viewer;
    this.node('mobile-viewer-tools').hidden=!viewer;
    this.node('broadcast-watch-state').hidden=!viewer;
    this.node('mobile-invitation').hidden=!b?.invitationDismissed;
    this.header.dataset.invitation=String(!!b?.invitationDismissed&&!viewer);
    this.node('broadcast-discovery').dataset.requiresStop=String(state.phase!=='idle');
    const alert=viewer?b!.viewState.alert:b?.ownerAlert||'';
    this.node('mobile-alert').hidden=!alert;
    this.node('mobile-alert').textContent=alert;
  }
}
