import type {TextEvent} from './api';
export interface Row{nickname?:string;key:string;session:string;id:string;revision:number;start:number;end:number;startAt?:string;endAt?:string;text:string;speaker:number|null;confirmed:boolean;final:boolean;overlap:string|null;}
export class Transcript{
  rows=new Map<string,Row>();private hidden=new Set<string>();private sessions=new Map<string,number>();
  beginSession(id:string){if(!this.sessions.has(id))this.sessions.set(id,this.sessions.size);this.hidden.clear();}
  apply(event:TextEvent):boolean{
    if(!this.sessions.has(event.session_id))this.sessions.set(event.session_id,this.sessions.size);
    const key=`${event.session_id}:${event.segment_id}`;if(this.hidden.has(key))return false;
    const previous=this.rows.get(key);if(previous&&event.revision<=previous.revision)return false;
    if(event.type==='speaker_update'){if(!previous)return false;this.rows.set(key,{...previous,revision:event.revision,speaker:event.speaker_id,confirmed:event.speaker_status==='confirmed'});return true;}
    if(!event.text?.trim()){if(event.type==='final')return this.rows.delete(key);return false;}
    this.rows.set(key,{key,nickname:event.nickname,session:event.session_id,id:event.segment_id,revision:event.revision,start:event.start??0,end:event.end??0,startAt:event.start_at,endAt:event.end_at,text:event.text,speaker:event.speaker_id,confirmed:event.speaker_status==='confirmed',final:event.type==='final',overlap:event.overlap_group_id??null});return true;
  }
  clear(){for(const key of this.rows.keys())this.hidden.add(key);this.rows.clear();}
  ordered(){return [...this.rows.values()].sort((a,b)=>(this.sessions.get(a.session)!-this.sessions.get(b.session)!)||a.start-b.start||a.key.localeCompare(b.key));}
  plainText(){return this.ordered().map(row=>`${row.nickname?row.nickname:row.speaker===null?'待确认':`说话人 ${row.speaker}`}：${row.text}`).join('\n');}
}
