import QRCode from 'qrcode';
import { AudioCapture } from './audio';
import { copyText } from './broadcast';

type Member = {
  id: number;
  login: string;
  nick: string;
  admin: boolean;
  active: boolean;
  registered: boolean;
  listen: boolean;
  control: boolean;
};
type State = {
  setup: boolean;
  local: boolean;
  secure: boolean;
  user: Member | null;
  guests: boolean;
  locked: boolean;
  httpsPort: number | null;
  publicURL: string | null;
  members: Member[];
  invites: { id: number; expires: number }[];
  settings: { locked: boolean; guests: boolean; open: string; restore: string };
};
const root = document.documentElement;
const api = '/api/v1/family';
const by = <T extends HTMLElement = HTMLElement>(id: string) =>
  document.getElementById(id) as T;
const safe = (s: string) =>
  s
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const brand =
  '<div class="brand"><span class="brand-mark"><i></i><i></i><i></i><i></i></span>随声 ASR</div>';
const nick =
  '<label>昵称<input required name="nick" maxlength="20" autocomplete="nickname"></label>';
const credentials = (login = false) =>
  '<label>登录账号<input name="login" required minlength="2" maxlength="32" autocomplete="username" placeholder="字母、数字或 . _ -"></label>' +
  pass('password', login ? '密码' : '设置密码', login);
function pass(name: string, label: string, current = false) {
  return (
    '<label>' +
    label +
    '<input name="' +
    name +
    '" required type="password" minlength="8" maxlength="128" placeholder="至少 8 个字符" autocomplete="' +
    (current ? 'current' : 'new') +
    '-password"></label>'
  );
}
function theme() {
  const light = root.dataset.theme === 'light';
  document.querySelectorAll<HTMLButtonElement>('.theme').forEach((b) => {
    b.textContent = light ? '☾ 夜蓝' : '☼ 暖白';
    b.title = '切换为' + (light ? '夜蓝' : '暖白');
    b.onclick = () => {
      root.dataset.theme = light ? 'dark' : 'light';
      try {
        localStorage.setItem('saysync-theme', root.dataset.theme);
      } catch {}
      theme();
    };
  });
}
try {
  root.dataset.theme =
    localStorage.getItem('saysync-theme') === 'light' ? 'light' : 'dark';
} catch {}
export let family: State;
async function status() {
  const response = await fetch(api, {
    cache: 'no-store',
    signal: AbortSignal.timeout(6000),
  });
  if (!response.ok) throw Error('无法读取家庭设置');
  return (await response.json()) as State;
}
async function send(action: string, data: object = {}) {
  const raw = data instanceof Blob;
  const response = await fetch(api + '/' + action, {
    method: 'POST',
    headers: {
      'X-SaySync': '1',
      'Content-Type': raw ? 'application/octet-stream' : 'application/json',
    },
    body: raw ? data : JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || '操作失败');
  return result;
}
const values = (f: HTMLFormElement) => Object.fromEntries(new FormData(f));
const error = (e: unknown) =>
  e instanceof Error ? e.message : '操作失败，请重试';
function tls(url: URL) {
  if (url.protocol === 'http:' && family.httpsPort) {
    url.protocol = 'https:';
    url.port = String(family.httpsPort);
  }
  return url;
}
export async function boot() {
  const app = by('app');
  const invite = new URLSearchParams(location.hash.slice(1)).get('invite');
  const watch = new URLSearchParams(location.search).has('watch');
  try {
    family = await status();
  } catch {
    app.innerHTML =
      '<div class="gate">服务暂不可用，请稍后重试。<button onclick="location.reload()">重新连接</button></div>';
    return false;
  }
  if (!invite && (family.user || (family.guests && watch && !family.setup)))
    return true;
  const action = family.setup ? 'setup' : invite ? 'register' : 'login';
  const allowed = family.secure && (!family.setup || family['local']);
  const title = family.setup
    ? '创建家庭管理员'
    : invite
      ? '加入家庭'
      : watch
        ? '登录后观看字幕'
        : '登录随声';
  const help = family.setup
    ? '请在服务端本机使用 localhost 创建管理员。'
    : '请通过 HTTPS 登录。首次访问请先向管理员确认证书。';
  app.innerHTML =
    '<div class="gate"><div class="gate-top">' +
    brand +
    '<button class="theme"></button></div><small>SaySync ASR</small><h1>' +
    title +
    '</h1>' +
    (allowed
      ? '<form id="signin">' +
        (action === 'login' ? '' : nick) +
        credentials(action === 'login') +
        '<button class="primary">' +
        (action === 'login' ? '登录' : title) +
        '</button></form>'
      : '<p>' +
        help +
        '</p>' +
        (family.httpsPort && !family.secure
          ? '<a class="link" href="' +
            safe(tls(new URL(location.href)).href) +
            '">打开 HTTPS 入口</a><a class="link" href="/api/v1/lan-ca.mobileconfig">下载 iPhone 证书</a>'
          : '')) +
    '<p id="gate-msg" role="alert"></p><div id="guest-link"></div>' +
    (invite || watch ? '<a class="link" href="/">返回首页</a>' : '') +
    '<small>家庭服务 · 音频在本机处理</small></div>';
  theme();
  if (allowed)
    by<HTMLFormElement>('signin').onsubmit = async (e) => {
      e.preventDefault();
      const btn = by('signin').querySelector('button')!;
      btn.disabled = true;
      try {
        await send(action, { ...values(by('signin')), invite });
        location.replace(location.pathname + location.search);
      } catch (ex) {
        by('gate-msg').textContent = error(ex);
        btn.disabled = false;
      }
    };
  if (!invite && !watch && !family.setup) {
    const poll = async () => {
      try {
        const state = await (await fetch('/api/v1/broadcast')).json();
        by('guest-link').innerHTML =
          state.active && state.guests
            ? '<a class="link" href="?watch=' +
              encodeURIComponent(state.broadcast_id) +
              '">免登录观看当前广播 →</a>'
            : '';
      } catch {}
    };
    void poll();
    setInterval(poll, 3000);
  }
  return false;
}

async function pcm(file: File) {
  if (!file.size || file.size > 24 * 1024 * 1024)
    throw Error('请选择 24 MB 以内的录音。');
  const context = new OfflineAudioContext(1, 1, 16000);
  const decoded = await context.decodeAudioData(await file.arrayBuffer());
  if (decoded.duration > 90) throw Error('音频不能超过 90 秒。');
  const out = new Int16Array(decoded.length);
  const samples = decoded.getChannelData(0);
  for (let i = 0; i < out.length; i++)
    out[i] = Math.max(-32768, Math.min(32767, samples[i] * 32767));
  return new Blob([out]);
}

export function installFamily(busy: () => boolean) {
  const dialog = document.createElement('dialog');
  dialog.className = 'family';
  dialog.setAttribute('aria-label', '账号和家庭设置');
  document.body.append(dialog);
  const user = family.user;
  document.body.dataset.guest = String(!user);
  let capture: AudioCapture | null = null,
    timer = 0,
    generation = 0,
    saving = false;
  const stop = () => {
    generation++;
    clearTimeout(timer);
    void capture?.abort();
    capture = null;
  };
  dialog.onclose = () => {
    stop();
    dialog.replaceChildren();
  };
  dialog.onclick = (e) => {
    if (e.target === dialog && e.clientX < dialog.getBoundingClientRect().left)
      dialog.close();
  };
  const initial = family.user?.id;
  setInterval(async () => {
    try {
      const next = await status();
      if (initial !== next.user?.id) {
        location.reload();
        return;
      }
      if (!next.user && !next.guests) return;
      if (!dialog.open && !busy()) family = next;
    } catch {}
  }, 15000);
  const account =
    '<button class="theme"></button>' +
    (user
      ? '<button class="profile">' +
        safe(user.nick) +
        ' · 我的</button>' +
        (user.admin ? '<button class="manage">家庭设置</button>' : '')
      : '');
  for (const parent of [
    document.querySelector('.header-right')!,
    by('mobile-text-tools'),
  ]) {
    const div = document.createElement('div');
    div.className = 'account-actions';
    div.innerHTML = account;
    parent.append(div);
  }
  theme();
  document.querySelectorAll<HTMLButtonElement>('.profile,.manage').forEach(
    (btn) =>
      (btn.onclick = () => {
        if (!dialog.open) dialog.showModal();
        dialog.textContent = '正在读取设置…';
        void status()
          .then((next) => {
            if (!dialog.open) return;
            if (!next.user || next.user.id !== initial) {
              location.reload();
              return;
            }
            family = next;
            render(btn.classList.contains('manage') ? 'settings' : 'profile');
          })
          .catch(() => {
            dialog.close();
          });
      }),
  );
  function render(page: string, msg = '') {
    stop();
    const u = family.user!;
    const form = (action: string, body: string, label: string) =>
      '<form data-action="' +
      action +
      '">' +
      body +
      '<button class="primary">' +
      label +
      '</button></form>';
    const button = (id: string, label: string) =>
      '<button type="button" id="' + id + '">' + label + '</button>';
    const checked = (v: boolean) => (v ? ' checked' : '');
    const tabs = [
      ['profile', '我的账号'],
      ...(u.admin
        ? [
            ['members', '家庭成员'],
            ['settings', '家庭设置'],
          ]
        : []),
    ];
    let content = '';
    if (page === 'profile') {
      content =
        '<h2>' +
        safe(u.nick) +
        '</h2><small>' +
        safe(u.login) +
        ' · ' +
        (u.admin ? '管理员' : '家庭成员') +
        '</small><h3>我的声纹 · ' +
        (u.registered ? '已登记' : '未登记') +
        '</h3><p>请在安静处录入。只保留声纹特征，录音在提取后丢弃。</p>' +
        `<section class="reading" aria-labelledby="reading-title">
          <h4 id="reading-title">朗读参考 · 朱自清《春》节选</h4>
          <p>盼望着，盼望着，东风来了，春天的脚步近了。</p>
          <p>一切都像刚睡醒的样子，欣欣然张开了眼。山朗润起来了，水长起来了，太阳的脸红起来了。</p>
          <p>小草偷偷地从土里钻出来，嫩嫩的，绿绿的。园子里，田野里，瞧去，一大片一大片满是的。</p>
          <small id="reading-tip">录音约 30 秒。请用平常说话的语速朗读正文，提前读完可以从头再读。</small>
        </section>` +
        '<div class="family-row">' +
        button('enroll', '麦克风录入') +
        '<label class="file">上传样本<input id="sample" type="file" accept="audio/*"></label>' +
        (u.registered ? button('delete_voice', '删除声纹') : '') +
        '</div><progress id="progress" aria-label="录音进度" max="30" value="0" hidden></progress><p id="record-info" role="status"></p>' +
        '<details><summary>修改昵称</summary>' +
        form('profile', nick, '更新昵称') +
        '</details><details><summary>修改密码</summary>' +
        form(
          'password',
          pass('current', '当前密码', true) + pass('password', '新密码'),
          '更新密码',
        ) +
        '</details>' +
        button('logout', '退出登录');
    } else if (page === 'members') {
      content =
        '<h2>家庭成员</h2>' +
        family.members
          .map(
            (m) =>
              '<div class="member"><div><b>' +
              safe(m.nick) +
              '</b> · ' +
              safe(m.login) +
              '<br><small>' +
              (m.admin ? '管理员 · ' : '') +
              (m.active ? (m.registered ? '已登记' : '未登记') : '已停用') +
              '</small></div>' +
              (m.admin
                ? ''
                : '<button data-toggle="' +
                  m.id +
                  '">' +
                  (m.active ? '停用' : '启用') +
                  '</button>') +
              '</div>' +
              (m.admin
                ? ''
                : '<details><summary>重置密码</summary>' +
                  form(
                    'reset',
                    '<input type="hidden" name="id" value="' +
                      m.id +
                      '">' +
                      pass('password', '临时密码'),
                    '确认重置',
                  ) +
                  '</details>'),
          )
          .join('') +
        '<details><summary>＋ 创建账号</summary>' +
        form('create', nick + credentials(), '创建成员') +
        '</details><h3>邀请注册</h3><p>仅限一次，30 分钟后失效。请只分享给要加入的家人。</p>' +
        button('invite', '生成邀请二维码') +
        '<div id="invite-preview"></div>' +
        family.invites
          .map(
            (i) =>
              '<div class="member">邀请 #' +
              i.id +
              ' · ' +
              new Date(i.expires * 1000).toLocaleTimeString() +
              ' 过期<button data-revoke="' +
              i.id +
              '">撤销</button></div>',
          )
          .join('');
    } else {
      const o = family.settings;
      content =
        '<h2>全家共用设置</h2>' +
        form(
          'settings',
          '<label class="check"><input type="checkbox" name="locked"' +
            checked(o.locked) +
            '>每次收音默认锁定声纹</label><p>关闭时开放多人转写。控制权限独立于转写权限。</p><div class="matrix"><b>成员</b><b>转写</b><b>控制</b>' +
            family.members
              .map(
                (m) =>
                  '<span>' +
                  safe(m.nick) +
                  (m.active ? (m.registered ? '' : ' · 未登记') : ' · 已停用') +
                  '</span>' +
                  (['listen', 'control'] as const)
                    .map(
                      (k) =>
                        '<label><input type="checkbox" name="' +
                        k +
                        m.id +
                        '" aria-label="' +
                        safe(m.nick) +
                        (k === 'listen' ? '转写' : '控制') +
                        '"' +
                        checked(m[k]) +
                        (m.registered && m.active ? '' : ' disabled') +
                        '></label>',
                    )
                    .join(''),
              )
              .join('') +
            '</div>' +
            '<label>开放口令<input required name="open" value="' +
            safe(o.open) +
            '"></label><label>锁定口令<input required name="restore" value="' +
            safe(o.restore) +
            '"></label><label class="check"><input name="guests" type="checkbox"' +
            checked(o.guests) +
            '>允许免登录观看广播</label><small>访客只看到匿名编号。关闭将断开现有访客。</small>',
          '保存家庭设置',
        );
    }
    dialog.innerHTML =
      '<div class="drawer-head">' +
      tabs
        .map(
          ([id, label]) =>
            '<button data-page="' +
            id +
            '" aria-pressed="' +
            (id === page) +
            '">' +
            label +
            '</button>',
        )
        .join('') +
      button('back', '关闭') +
      '</div><div class="drawer-content"><div role="status" id="feedback">' +
      safe(msg) +
      '</div>' +
      content +
      '</div>';
    dialog.scrollTop = 0;
    by('back').focus({ preventScroll: true });
    by('back').onclick = () => dialog.close();
    const feedback = (s: string) => {
      by('feedback').textContent = s;
      dialog.scrollTop = 0;
    };
    dialog.querySelectorAll<HTMLButtonElement>('[data-page]').forEach(
      (b) =>
        (b.onclick = () => {
          if (!saving) render(b.dataset.page!);
        }),
    );
    async function run(action: string, data: object = {}, message = '已保存') {
      if (saving) return;
      saving = true;
      try {
        feedback('正在处理…');
        const result = await send(action, data);
        if (action === 'logout') {
          location.replace('/');
          return;
        }
        family = await status();
        if (action === 'profile')
          document
            .querySelectorAll('.profile')
            .forEach((b) => (b.textContent = family.user!.nick + ' · 我的'));
        if (!dialog.open) return;
        render(page, message);
        if (result.invite) {
          const url = tls(new URL(family.publicURL || location.origin));
          url.hash = 'invite=' + result.invite;
          const box = by('invite-preview');
          const canvas = document.createElement('canvas');
          const copy = document.createElement('button');
          copy.textContent = '复制邀请链接';
          copy.onclick = async () => {
            copy.textContent = (await copyText(url.href))
              ? '已复制'
              : '复制失败';
          };
          box.append(canvas, copy);
          await QRCode.toCanvas(canvas, url.href, { margin: 4, width: 220 });
        }
      } catch (ex) {
        if (dialog.open) feedback(error(ex));
      } finally {
        saving = false;
      }
    }
    dialog.querySelectorAll('form').forEach(
      (f) =>
        (f.onsubmit = (e) => {
          e.preventDefault();
          const data = values(f),
            action = f.dataset.action!;
          if (action === 'settings') {
            const members = family.members.map((m) => ({
              id: m.id,
              listen: !!data['listen' + m.id],
              control: !!data['control' + m.id],
            }));
            if (
              data.locked &&
              !members.some((m) => m.control) &&
              !confirm(
                '未授权控制人，只能由管理员在停止收音后修改设置。继续吗？',
              )
            )
              return;
            if (!confirm('将更新全家共用的权限和口令，确认保存？')) return;
            void run(action, {
              members,
              open: data.open,
              restore: data.restore,
              locked: !!data.locked,
              guests: !!data.guests,
            });
          } else void run(action, { ...data, id: Number(data.id) });
        }),
    );
    if (page === 'members') {
      by('invite').onclick = () => {
        const url = tls(new URL(family.publicURL || location.origin));
        if (
          url.protocol !== 'https:' ||
          ['localhost', '127.0.0.1'].includes(url.hostname)
        ) {
          feedback(
            '请先配置局域网可访问的广播地址并启用 HTTPS，再生成注册邀请。',
          );
          return;
        }
        void run('invite', {}, '邀请已生成');
      };
      dialog
        .querySelectorAll<HTMLButtonElement>('[data-revoke]')
        .forEach(
          (b) =>
            (b.onclick = () =>
              void run(
                'revoke',
                { id: Number(b.dataset.revoke) },
                '邀请已撤销',
              )),
        );
      dialog.querySelectorAll<HTMLButtonElement>('[data-toggle]').forEach(
        (b) =>
          (b.onclick = () => {
            if (confirm('切换成员状态并清除其名单权限？'))
              void run('toggle', { id: Number(b.dataset.toggle) });
          }),
      );
    }
    if (page !== 'profile') return;
    by('logout').onclick = () => {
      if (!busy() || confirm('退出将断开当前连接，确认退出？'))
        void run('logout');
    };
    if (u.registered)
      by('delete_voice').onclick = () => {
        if (confirm('删除声纹并移出两份名单？'))
          void run('delete_voice', {}, '声纹已删除');
      };
    const upload = async (audio: Blob) => {
      if (!u.registered || confirm('确认替换现有声纹？'))
        await run('voice', audio, '声纹登记成功');
    };
    const file = by<HTMLInputElement>('sample');
    file.onchange = async () => {
      const selected = file.files?.[0];
      file.value = '';
      if (!selected) return;
      if (busy()) return feedback('请先结束收音。');
      if (capture) {
        feedback('请先取消正在进行的录入');
        return;
      }
      stop();
      const id = generation;
      try {
        const blob = await pcm(selected);
        if (id === generation) await upload(blob);
      } catch {
        if (id === generation)
          feedback('无法解码，请上传 90 秒以内的单人录音。');
      }
    };
    const record = by<HTMLButtonElement>('enroll');
    record.setAttribute('aria-describedby', 'reading-tip');
    record.onclick = async () => {
      if (capture) {
        render(page, '已取消录入');
        return;
      }
      if (busy()) return feedback('请先结束收音。');
      const id = ++generation,
        parts: ArrayBuffer[] = [];
      let bytes = 0,
        level = 0;
      const progress = by<HTMLProgressElement>('progress');
      record.disabled = true;
      try {
        const c = await AudioCapture.prepare(
          '',
          (part) => {
            parts.push(part);
            bytes += part.byteLength;
            progress.value = bytes / 32000;
            if (id === generation)
              by('record-info').textContent =
                Math.floor(progress.value) +
                ' / 30 秒 · 音量 ' +
                Math.round(100 * Math.sqrt(level)) +
                '%';
          },
          (v) => (level = v),
          () => {
            if (id === generation) render(page, '麦克风断开，请重试');
          },
        );
        if (id !== generation) {
          await c.abort();
          return;
        }
        capture = c;
        await c.start();
        progress.hidden = false;
        record.textContent = '取消录入';
        by('reading-title').scrollIntoView({ block: 'start' });
        record.disabled = false;
        timer = window.setTimeout(async () => {
          try {
            await c.finish();
            capture = null;
            if (id === generation) await upload(new Blob(parts));
          } catch {
            if (id === generation) render(page, '录入失败，请重试');
          } finally {
            if (id === generation)
              render(page, by('feedback').textContent || '未更改声纹');
          }
        }, 30000);
      } catch {
        if (id === generation)
          render(page, '请允许麦克风访问，并使用安全连接。');
      }
    };
  }
}
