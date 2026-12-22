import { installFamily, family } from './family';
import { AudioCapture } from './audio';
import { connect, health, type Phase, type TextEvent } from './api';
import { Transcript } from './transcript';
import { serverTimeRange } from './timestamps';
import { BroadcastUI, copyText } from './broadcast';
import { MobileLayout } from './mobile';

const mic =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="8" y="3" width="8" height="12" rx="4"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/></svg>';
const lock =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/></svg>';
document.querySelector<HTMLDivElement>('#app')!.innerHTML = `
<header class="header"><a class="brand" href="#app" aria-label="随声 ASR 首页"><span class="brand-mark"><i></i><i></i><i></i><i></i></span>随声 <span>ASR</span></a><div class="header-right"><span id="mode" role="status"></span><button id="collapse" aria-pressed="false">收起侧栏</button><button id="focus-mode">专注阅读</button><span class="service" id="service"><i></i><span id="service-text">正在连接</span></span></div></header>
<main><section id="http-help" class="http-help" hidden><h2>此浏览器需要安全收音入口</h2><p>iPhone / iPad 的 HTTP 页面无法请求麦克风。安装并信任这台 Mac 的测试证书后，使用 HTTPS 收音。</p><div class="http-help-actions"><a href="/api/v1/lan-ca.mobileconfig">下载 iPhone 测试证书</a><a id="https-link">打开 HTTPS 收音入口</a></div><p class="trust-steps">安装后：设置 → 通用 → 关于本机 → 证书信任设置 → 信任 Qwen ASR LAN Test CA。</p><details><summary>电脑 / 安卓 Chrome、Edge 的 HTTP 收音设置</summary><p>地址栏打开 <code>chrome://flags/#unsafely-treat-insecure-origin-as-secure</code>（Edge 改为 <code>edge://flags/</code>），在该条目中仅添加下方地址，选择 Enabled 并重启浏览器。</p><code id="http-origin"></code><p>iPhone/iPad 不支持这一设置，请使用上面的 HTTPS 入口。</p></details></section><div class="workspace"><aside><section class="capture-card"><div class="card-label"><span class="tiny-dot"></span>音频输入</div><label for="device">麦克风</label><div class="select-wrap"><select id="device" aria-label="麦克风"><option value="">系统默认麦克风</option></select></div><div class="level-label"><span>输入音量</span><span id="input-state">未收音</span></div><div class="meter" role="meter" aria-label="输入音量" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div id="meter-fill"></div><div class="meter-lines"></div></div><p class="capture-hint" id="capture-hint">准备好后，开始说话。</p><button class="primary" id="record" disabled>${mic}<span>开始收音</span></button><button class="cancel" id="cancel" hidden>取消本次</button><div class="capture-footer"><span class="pulse-dot" id="pulse"></span><span id="phase-label">等待开始</span><time id="timer">00:00</time></div></section>
<section class="notes"><p class="note-title">为自然对话而准备</p><p><span>01</span>最多区分 4 位说话人</p><p><span>02</span>两人同时讲话，分别转写</p><p><span>03</span>不保存录音或转写历史</p></section><div class="session-note">文字仅留在当前页面。<br>刷新或关闭后，不会保留。</div></aside>
<section class="transcript-card"><div class="transcript-header"><div><h2>实时转写</h2><p id="transcript-caption">让每一个声音，都有自己的位置。</p></div><div class="transcript-tools"><div class="font-controls" role="group" aria-label="转写字号"><span>字号</span><button type="button" data-font-size="28" aria-label="转写字号 28 像素" aria-pressed="false">28</button><button type="button" data-font-size="36" aria-label="转写字号 36 像素" aria-pressed="true">36</button><button type="button" data-font-size="44" aria-label="转写字号 44 像素" aria-pressed="false">44</button></div><div class="text-actions"><button id="clear" disabled>清空</button><button id="copy" disabled><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>复制</button></div></div></div><div class="notice" id="notice" role="status" hidden></div><div class="transcript-scroll" id="transcripts" aria-label="转写内容"></div><footer class="transcript-footer"><div class="speaker-legend" id="legend"><i></i>等待第一位说话人</div><span id="live-label">本地实时识别</span></footer></section></div>
<footer class="page-footer"><span>QWEN ASR</span><span>音频在 Mac 上识别，不保存历史。</span></footer></main><div class="toast" id="toast" role="status" hidden></div>`;

function el<T extends HTMLElement = HTMLElement>(id: string) {
  return document.getElementById(id)! as T;
}
const record = el<HTMLButtonElement>('record'),
  cancelButton = el<HTMLButtonElement>('cancel'),
  device = el<HTMLSelectElement>('device');
const store = new Transcript();
let phase: Phase = 'idle',
  ready = false,
  busy = false,
  generation = 0;
let capture: AudioCapture | null = null,
  socket: WebSocket | null = null,
  handshake: ReturnType<typeof setTimeout> | undefined;
let started = 0,
  elapsed = 0,
  currentSession = '';
let httpsPort: number | null = null;
let broadcast: BroadcastUI | undefined;
let mobile: MobileLayout | undefined;
const needsSecureInput =
  location.protocol === 'http:' && !window.isSecureContext;
function notify(message: string, error = false) {
  const n = el('notice');
  n.hidden = !message;
  n.textContent = message;
  n.classList.toggle('error', error);
}
function time(value: number) {
  const n = Math.max(0, Math.floor(value));
  return `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`;
}
let locked = false;
function update() {
  const current = broadcast?.viewerMode
    ? broadcast.locked
    : phase === 'idle'
      ? family.locked
      : locked;
  el('mode').textContent = current ? '已锁定' : '开放转写';
  document.body.dataset.locked = String(!!current);

  el('http-help').hidden = !needsSecureInput || !!broadcast?.viewerMode;
  el('http-origin').textContent = location.origin;
  const secureLink = el<HTMLAnchorElement>('https-link');
  secureLink.hidden = !httpsPort;
  if (httpsPort) {
    const url = new URL('/', location.href);
    url.protocol = 'https:';
    url.port = String(httpsPort);
    secureLink.href = url.href;
  }
  record.disabled =
    !!broadcast?.pending ||
    !!broadcast?.viewerMode ||
    (!!broadcast?.otherBroadcast && !broadcast?.owns) ||
    needsSecureInput ||
    (phase === 'idle' && (!ready || busy)) ||
    phase === 'preparing' ||
    phase === 'draining';
  record.querySelector('span')!.textContent =
    phase === 'recording'
      ? '结束收音'
      : phase === 'preparing'
        ? '准备中…'
        : phase === 'draining'
          ? '正在完成…'
          : '开始收音';
  record.classList.toggle('recording', phase === 'recording');
  cancelButton.hidden = phase === 'idle';
  device.disabled = phase !== 'idle';
  el('phase-label').textContent = {
    idle: '等待开始',
    preparing: '准备麦克风',
    recording: '正在收音',
    draining: '正在完成识别',
  }[phase];
  el('pulse').classList.toggle('active', phase === 'recording');
  el('capture-hint').textContent =
    phase === 'recording'
      ? '自然讲话即可，停顿后文字会确定。'
      : phase === 'draining'
        ? '正在处理最后一段声音，请稍候。'
        : '准备好后，开始说话。';
  el('input-state').textContent = phase === 'recording' ? '正在接收' : '未收音';
  el('service').classList.toggle('online', ready);
  el('service-text').textContent = ready
    ? busy && phase === 'idle'
      ? '服务使用中'
      : '服务已就绪'
    : '服务未就绪';
  el('live-label').textContent = broadcast?.viewerMode
    ? '仅接收实时字幕'
    : phase === 'recording'
      ? '● 正在倾听'
      : phase === 'draining'
        ? '正在整理尾音'
        : '本地实时识别';
  mobile?.sync({ phase, ready, busy, needsSecureInput, broadcast });
}
let scrollFrame = 0;
function followLatest() {
  cancelAnimationFrame(scrollFrame);
  scrollFrame = requestAnimationFrame(() => {
    const box = el('transcripts');
    box.scrollTo({ top: box.scrollHeight, behavior: 'instant' });
  });
}
const transcriptCard = document.querySelector<HTMLElement>('.transcript-card')!;
const fontButtons =
  document.querySelectorAll<HTMLButtonElement>('[data-font-size]');
for (const button of fontButtons)
  button.onclick = () => {
    transcriptCard.style.setProperty(
      '--transcript-font-size',
      `${button.dataset.fontSize}px`,
    );
    for (const option of fontButtons)
      option.setAttribute('aria-pressed', String(option === button));
    followLatest();
  };
window.addEventListener('resize', followLatest);
new ResizeObserver(followLatest).observe(el('transcripts'));
function render() {
  const box = el('transcripts');
  const rows = store.ordered();
  box.replaceChildren();
  if (!rows.length && broadcast?.viewerMode) {
    box.innerHTML =
      '<div class="empty"><h3>等待实时字幕</h3><p>仅显示加入后的文字，不补发历史。<br>广播结束后，文字保留至清空或离开。</p></div>';
  } else if (!rows.length) {
    box.innerHTML = `<div class="empty"><div class="empty-wave"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div><h3>从一句话开始</h3><p>点击「开始收音」，让对话自然发生。<br>文字会在这里逐步出现。</p><div class="empty-pill">${lock}不上传到云端</div></div>`;
  }
  for (const row of rows) {
    const item = document.createElement('article');
    item.className = `utterance speaker-${row.speaker ?? 0}${row.final ? '' : ' partial'}`;
    const head = document.createElement('div');
    head.className = 'utterance-meta';
    const avatar = document.createElement('span');
    avatar.className = 'avatar';
    avatar.textContent = row.speaker === null ? '?' : String(row.speaker);
    const name = document.createElement('strong');
    name.textContent = row.nickname
      ? row.nickname
      : row.speaker === null
        ? '待确认说话人'
        : `说话人 ${row.speaker}`;
    head.append(avatar, name);
    if (row.overlap) {
      const badge = document.createElement('span');
      badge.className = 'overlap';
      badge.textContent = '同时讲话';
      head.append(badge);
    }
    const range = serverTimeRange(row.startAt, row.endAt);
    const stamp = document.createElement('time');
    stamp.textContent = range.label;
    stamp.title = range.detail;
    stamp.setAttribute('aria-label', range.detail);
    if (range.start) stamp.dateTime = range.start;
    head.append(stamp);
    const text = document.createElement('p');
    text.textContent = row.text;
    item.append(head, text);
    if (!row.final) {
      const pending = document.createElement('span');
      pending.className = 'pending';
      pending.textContent = '识别中';
      item.append(pending);
    }
    box.append(item);
  }
  followLatest();
  el<HTMLButtonElement>('clear').disabled = !rows.length;
  el<HTMLButtonElement>('copy').disabled = !rows.length;
  const speakers = [
    ...new Set(
      rows.map((r) => r.speaker).filter((n): n is number => n !== null),
    ),
  ].sort();
  const legend = el('legend');
  legend.replaceChildren();
  if (!speakers.length) {
    legend.textContent = rows.length ? '正在确认说话人' : '等待第一位说话人';
  } else
    for (const speaker of speakers) {
      const tag = document.createElement('span');
      tag.className = `legend-tag speaker-${speaker}`;
      const dot = document.createElement('i');
      tag.append(
        dot,
        document.createTextNode(
          rows.find((r) => r.speaker === speaker && r.nickname)?.nickname ||
            `说话人 ${speaker}`,
        ),
      );
      legend.append(tag);
    }
  el('transcript-caption').textContent = rows.length
    ? `${rows.filter((r) => r.final).length} 段已确定 · 当前页面内保留`
    : '让每一个声音，都有自己的位置。';
}
async function devices() {
  if (!navigator.mediaDevices || broadcast?.viewerMode) return;
  const selected = device.value;
  try {
    const inputs = (await navigator.mediaDevices.enumerateDevices()).filter(
      (d) => d.kind === 'audioinput',
    );
    device.replaceChildren(new Option('系统默认麦克风', ''));
    for (const [i, d] of inputs.entries())
      if (d.deviceId)
        device.add(new Option(d.label || `麦克风 ${i + 1}`, d.deviceId));
    if ([...device.options].some((o) => o.value === selected))
      device.value = selected;
  } catch {
    /* Permission prompt belongs to start, not page load. */
  }
}
function level(value: number) {
  const n = Math.min(100, Math.sqrt(Math.max(0, value)) * 180);
  el('meter-fill').style.width = `${n}%`;
  document
    .querySelector('.meter')!
    .setAttribute('aria-valuenow', String(Math.round(n)));
}
async function reset(close = true) {
  generation++;
  clearTimeout(handshake);
  const old = socket;
  socket = null;
  const c = capture;
  capture = null;
  phase = 'idle';
  level(0);
  update();
  await c?.abort();
  broadcast?.refresh();
  if (close) old?.close();
  void poll();
}
async function fail(message: string) {
  notify(message, true);
  await reset();
}
async function begin() {
  if (phase !== 'idle' || broadcast?.viewerMode) return;
  const token = ++generation;
  phase = 'preparing';
  notify('');
  update();
  try {
    if (!navigator.mediaDevices?.getUserMedia)
      throw new DOMException('Unavailable', 'NotSupportedError');
    const c = await AudioCapture.prepare(
      device.value,
      (data) => {
        if (
          token === generation &&
          socket?.readyState === WebSocket.OPEN &&
          (phase === 'recording' || phase === 'draining')
        )
          socket.send(data);
      },
      (value) => {
        if (token === generation) level(value);
      },
      () => {
        if (token === generation)
          void fail('麦克风已断开。请重新选择输入设备。');
      },
    );
    if (token !== generation) {
      await c.abort();
      return;
    }
    capture = c;
    void devices();
    const ws = connect();
    socket = ws;
    handshake = setTimeout(() => {
      if (ws === socket) void fail('连接超时。请确认本机服务已启动。');
    }, 15000);
    ws.onopen = () => {
      if (ws === socket)
        ws.send(
          JSON.stringify({
            type: 'start',
            sample_rate: 16000,
            channels: 1,
            encoding: 'pcm_s16le',
            language: null,
            client_token: broadcast?.clientToken,
            ...broadcast?.credentials(),
          }),
        );
    };
    ws.onmessage = async (message) => {
      if (ws !== socket) return;
      let event;
      try {
        event = JSON.parse(message.data);
      } catch {
        await fail('服务返回了无效消息，请重新开始。');
        return;
      }
      if (event.type === 'mode') {
        locked = event.locked;
        update();
        const toast = el('toast');
        toast.textContent = locked ? '已恢复声纹锁定' : '已开放多人转写';
        toast.hidden = false;
        setTimeout(() => (toast.hidden = true), 2600);
      } else if (event.type === 'ready') {
        locked = event.locked;
        clearTimeout(handshake);
        currentSession = event.session_id;
        store.beginSession(currentSession);
        try {
          await c.start();
          if (ws !== socket) {
            await c.abort();
            return;
          }
          phase = 'recording';
          started = performance.now();
          elapsed = 0;
          update();
          broadcast?.refresh();
        } catch {
          if (ws === socket)
            await fail('无法启动麦克风，请检查浏览器的音频权限。');
        }
      } else if (['partial', 'final', 'speaker_update'].includes(event.type)) {
        if (
          event.session_id === currentSession &&
          store.apply(event as TextEvent)
        )
          render();
      } else if (event.type === 'warning') {
        notify(event.message || '本段声音暂时无法完整识别。');
        if (event.code === 'backlog_limit') {
          phase = 'draining';
          update();
          await capture?.abort();
          capture = null;
          level(0);
        }
      } else if (event.type === 'error') {
        await fail(event.message || '本次识别失败，请重新开始。');
      } else if (event.type === 'completed') {
        if (event.reason !== 'backlog_limit') notify('');
        await reset(false);
        ws.close();
      }
    };
    ws.onerror = () => {
      if (ws === socket) void fail('无法连接本机识别服务，请检查服务状态。');
    };
    ws.onclose = () => {
      if (ws === socket)
        void fail('连接已中断，收音已停止。当前文字仍在页面中。');
    };
  } catch (error) {
    if (token !== generation) return;
    const name = error instanceof DOMException ? error.name : '';
    await fail(
      name === 'NotAllowedError'
        ? '麦克风权限未开启。请在浏览器中允许访问后重试。'
        : name === 'NotFoundError' || name === 'OverconstrainedError'
          ? '没有找到可用麦克风，请连接或重新选择设备。'
          : name === 'NotReadableError'
            ? '麦克风暂时无法使用，请检查是否被其他应用占用。'
            : '无法准备音频输入，请检查浏览器和麦克风设置。',
    );
  }
}
async function stop() {
  if (phase !== 'recording') return;
  const ws = socket,
    c = capture;
  elapsed = (performance.now() - started) / 1000;
  phase = 'draining';
  update();
  broadcast?.refresh();
  try {
    await c?.finish();
    if (ws !== socket) return;
    capture = null;
    level(0);
    if (ws === socket && ws?.readyState === WebSocket.OPEN)
      ws.send(JSON.stringify({ type: 'stop' }));
  } catch {
    if (ws === socket)
      await fail('最后一段音频未能送达，请重新开始。已确定的文字仍在页面中。');
  }
}
record.onclick = () => {
  if (phase === 'recording') void stop();
  else void begin();
};
cancelButton.onclick = () => {
  if (socket?.readyState === WebSocket.OPEN)
    socket.send(JSON.stringify({ type: 'cancel' }));
  notify('本次收音已取消。');
  void reset();
};
el('clear').onclick = () => {
  store.clear();
  render();
  mobile?.finishAction();
};
el('copy').onclick = async () => {
  try {
    if (!(await copyText(store.plainText()))) throw new Error('copy');
    const toast = el('toast');
    toast.textContent = '已复制当前文字';
    toast.hidden = false;
    mobile?.finishAction();
    setTimeout(() => (toast.hidden = true), 1800);
  } catch {
    notify('浏览器无法访问剪贴板，请直接选择文字复制。');
  }
};
async function poll() {
  try {
    const h = await health();
    ready = h.status === 'ready';
    busy = h.busy;
    httpsPort = h.https_port ?? null;
  } catch {
    ready = false;
    busy = false;
  }
  update();
}
setInterval(() => {
  if (phase === 'recording') elapsed = (performance.now() - started) / 1000;
  el('timer').textContent = time(elapsed);
}, 500);
setInterval(() => {
  void poll();
  void broadcast?.poll();
}, 3000);
navigator.mediaDevices?.addEventListener('devicechange', () => void devices());
window.addEventListener('pagehide', () => {
  broadcast?.close();
  if (socket?.readyState === WebSocket.OPEN)
    socket.send(JSON.stringify({ type: 'cancel' }));
  void capture?.abort();
  socket?.close();
});
broadcast = new BroadcastUI({
  phase: () => phase,
  changed: () => update(),
  clear: () => {
    store.clear();
    render();
  },
  text: (event) => {
    if (store.apply(event)) render();
  },
});
mobile = new MobileLayout(followLatest);
render();
update();
if (!broadcast.viewerMode) void devices();
void poll();

installFamily(() => phase !== 'idle');
el('collapse').onclick = () => {
  const collapsed = document.body.classList.toggle('collapsed');
  el('collapse').textContent = collapsed ? '展开侧栏' : '收起侧栏';
  el('collapse').setAttribute('aria-pressed', String(collapsed));
};
function focusMode(enable: boolean) {
  document.body.classList.toggle('reading', enable);
  el('focus-mode').textContent = enable ? '退出专注' : '专注阅读';
  followLatest();
}
el('focus-mode').onclick = () => {
  const enable = !document.body.classList.contains('reading');
  focusMode(enable);
  if (enable)
    void document.documentElement.requestFullscreen?.().catch(() => {});
  else if (document.fullscreenElement) void document.exitFullscreen();
};
document.addEventListener('fullscreenchange', () => {
  if (!document.fullscreenElement) focusMode(false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !document.fullscreenElement) focusMode(false);
});
