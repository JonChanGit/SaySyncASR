// Preserve the offset supplied by the server: never use the viewer's clock or timezone.
function timestamp(value:string|undefined){
  if(!value||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value)||!Number.isFinite(Date.parse(value)))return null;
  return {iso:value,date:value.slice(0,10),clock:value.slice(11,19),zone:value.endsWith('Z')?'+00:00':value.slice(-6)};
}
export function serverTimeRange(start:string|undefined,end:string|undefined){
  const a=timestamp(start),b=timestamp(end);
  if(!a||!b||Date.parse(b.iso)<Date.parse(a.iso))return {label:'时间待同步',detail:'服务端尚未提供这段音频的实际起止时间。',start:undefined};
  const dated=a.date!==b.date;
  const detailed=(t:NonNullable<ReturnType<typeof timestamp>>)=>`${t.date} ${t.clock} UTC${t.zone}`;
  return {label:`${dated?`${a.date} `:''}${a.clock} – ${dated?`${b.date} `:''}${b.clock}`,
    detail:`服务端时间：${detailed(a)} – ${detailed(b)}`,start:a.iso};
}
