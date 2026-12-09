/**
 * 用系统 Edge/Chrome 的 DevTools Protocol 给「需要登录」的页面截图（无头）。
 *
 * 为什么要走 CDP 而不是 `chrome --headless --screenshot`：
 *   Cesium 有常驻的 requestAnimationFrame 渲染循环，`--virtual-time-budget` 永远等不到
 *   "空闲"，进程会一直挂着不返回。走 CDP 就能自己控制"睡够再截"。
 *
 * 为什么不在脚本里模拟登录表单：
 *   大屏页的登录态来自 localStorage（waternet_access_token / waternet_user_info），
 *   用 addScriptToEvaluateOnNewDocument 在页面脚本之前写好，比点表单稳得多。
 *
 * 用法：
 *   node tools/screen_shot.mjs <url> <out.png> <accessToken|auto> <userInfoJson文件|-> [等待毫秒=22000] [宽=1920] [高=1080]
 *
 *   userInfoJson 传文件路径（含中文/引号，走命令行参数容易转义出错），- 表示不注入用户信息。
 *
 *   token 传 **auto** 时脚本自己调 /api/auth/login 登录（管理员账号见下），
 *   这是推荐用法：不用在 Git Bash 和 Windows Python 之间来回传 token 文件 ——
 *   两边对 `/tmp` 的解析不是同一个目录，曾因此读到过期 token 而误判成"401 后端坏了"。
 *
 * ⚠ 后端是**单设备登录**（JwtAuthenticationFilter 校验 jti 必须等于
 *   sys_user_session 里唯一的活跃行），所以本脚本登录后，用户浏览器里的会话会失效，
 *   需要重新登录一次。截图完提醒用户即可。
 */
import { spawn } from 'node:child_process';
import { writeFileSync, readFileSync, mkdtempSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [, , url, out, token, userArg, waitMsArg, wArg, hArg] = process.argv;
if (!url || !out) {
  console.error('用法: node tools/screen_shot.mjs <url> <out.png> <accessToken> <userInfoJson文件|-/> [等待毫秒] [宽] [高]');
  process.exit(1);
}
const waitMs = Number(waitMsArg || 22000);
const W = Number(wArg || 1920);
const H = Number(hArg || 1080);

/** 登录态：token 传 auto 就现场登录，否则用外部传入的 */
let accessToken = token;
let userJsonText =
  userArg && userArg !== '-' && existsSync(userArg) ? readFileSync(userArg, 'utf8') : 'null';

if (token === 'auto') {
  const api = process.env.WN_API_BASE || 'http://localhost:8081';
  const body = {
    username: process.env.WN_USER || 'admin',
    password: process.env.WN_PASS || 'Admin@12345',
  };
  const res = await fetch(`${api}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const json = await res.json();
  if (json.code !== 0 || !json.data?.token?.accessToken) {
    console.error('自动登录失败:', JSON.stringify(json).slice(0, 300));
    process.exit(1);
  }
  accessToken = json.data.token.accessToken;
  userJsonText = JSON.stringify(json.data.user ?? null);
  const jti = JSON.parse(
    Buffer.from(accessToken.split('.')[1], 'base64url').toString('utf8'),
  ).jti;
  console.log(`已自动登录：${body.username}  jti=${jti}`);
}

const BROWSERS = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
];
const exe = BROWSERS.find((p) => existsSync(p));
if (!exe) {
  console.error('找不到 Chrome/Edge');
  process.exit(1);
}

const PORT = 9334;
const profile = mkdtempSync(join(tmpdir(), 'wbshot-'));
const proc = spawn(
  exe,
  [
    '--headless=new',
    '--disable-gpu',
    '--use-gl=angle',
    '--use-angle=swiftshader',
    '--enable-unsafe-swiftshader',
    '--no-sandbox',
    '--no-first-run',
    '--disable-extensions',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${profile}`,
    `--window-size=${W},${H}`,
    'about:blank',
  ],
  { stdio: 'ignore' },
);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForDevtools() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return await r.json();
    } catch {
      /* 还没起来 */
    }
    await sleep(500);
  }
  throw new Error('DevTools 端口没起来');
}

let ws;
try {
  await waitForDevtools();
  const r = await fetch(`http://127.0.0.1:${PORT}/json/new?${encodeURIComponent('about:blank')}`, {
    method: 'PUT',
  });
  const target = await r.json();

  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.onopen = res;
    ws.onerror = rej;
  });

  let id = 0;
  const pending = new Map();
  const logs = [];
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg.result);
      pending.delete(msg.id);
      return;
    }
    if (msg.method === 'Runtime.consoleAPICalled') {
      const txt = (msg.params.args || [])
        .map((a) => a.value ?? a.description ?? a.type)
        .join(' ');
      logs.push(`[${msg.params.type}] ${txt}`);
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      logs.push(`[exception] ${msg.params.exceptionDetails?.exception?.description ?? ''}`);
    }
  };
  const send = (method, params = {}) =>
    new Promise((res) => {
      const myId = ++id;
      pending.set(myId, res);
      ws.send(JSON.stringify({ id: myId, method, params }));
    });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: W,
    height: H,
    deviceScaleFactor: 1,
    mobile: false,
  });

  if (accessToken) {
    await send('Page.addScriptToEvaluateOnNewDocument', {
      source:
        `try{localStorage.setItem('waternet_access_token',${JSON.stringify(accessToken)});` +
        `localStorage.setItem('waternet_user_info',${JSON.stringify(userJsonText || 'null')});}catch(e){}`,
    });
  }

  await send('Page.navigate', { url });
  console.log(`等待 ${waitMs} ms 让 Cesium 初始化 + 模型加载 + 相机飞行完成 ...`);
  await sleep(waitMs);

  // 落哪儿了？路由守卫可能把页面重定向走了，先报出来，免得对着错误的页面调样式
  const probe = await send('Runtime.evaluate', {
    expression:
      `JSON.stringify({href:location.href,title:document.title,` +
      `h1:(document.querySelector('h1')||{}).textContent||'',` +
      `hasScene:!!document.querySelector('.pipe-scene'),` +
      `canvas:document.querySelectorAll('canvas').length})`,
    returnByValue: true,
  });
  console.log('落地页诊断:', probe?.result?.value);

  const shot = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log('输出:', out);

  if (logs.length) {
    console.log('--- 浏览器 console ---');
    for (const l of logs.slice(0, 40)) console.log(l);
  } else {
    console.log('（浏览器 console 无输出）');
  }
} finally {
  try {
    ws?.close();
  } catch {
    /* ignore */
  }
  proc.kill();
  await sleep(500);
}
