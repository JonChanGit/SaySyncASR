export type Phase='idle'|'preparing'|'recording'|'draining';
export interface TextEvent{nickname?:string;type:'partial'|'final'|'speaker_update';session_id:string;segment_id:string;revision:number;start?:number;end?:number;start_at?:string;end_at?:string;text?:string;speaker_id:number|null;speaker_status:'provisional'|'confirmed';overlap_group_id?:string|null;}
export async function health(){const response=await fetch('/api/v1/health',{cache:'no-store',signal:AbortSignal.timeout(2500)});return await response.json() as {status:string;busy:boolean;https_port?:number|null};}
export function connect(){const url=new URL('/api/v1/realtime',location.href);url.protocol=location.protocol==='https:'?'wss:':'ws:';return new WebSocket(url);}
