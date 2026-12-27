// 设置页：登录态、Park Studio 连接与配置。
import { S, applyFunnel } from './state.js';
import { api, esc, toast } from './util.js';

const val = id => document.getElementById(id).value.trim();

export function renderSettingsPage() {
  const { chrome: ch, config: cfg, studio } = S.data;
  const plats = S.data.hub.platforms;
  return `
    <section class="card">
      <div class="card-head">
        <div class="row wrap">
          <b>专用浏览器与登录态（共享 Cookies · 零重复扫码）</b>
          <span class="pill ${ch.online ? 'ok' : 'warn'}">${ch.online ? `在线 · CDP :${ch.port}` : `未启动 · 端口 :${ch.port}`}</span>
          ${ch.sharedWithStudio ? '<span class="pill paid">✓ 已自动共享 Park Studio Chrome 登录态</span>' : ''}
        </div>
        <div class="row wrap">
          <button type="button" class="btn sm primary" data-act="loginAll">打开 4 平台登录页</button>
          <button type="button" class="btn sm" data-act="exportCookies">导出 Cookies</button>
          <button type="button" class="btn sm" data-act="migrate">从 Park Studio 导入历史数据</button>
        </div>
      </div>
      <div class="card-body col">
        <div class="sub mono">Chrome Profile: ${esc(ch.profile || cfg.chromeProfile || '')}</div>
        ${plats.map(p => `<div class="row wrap between setting-row">
          <div class="row">
            <span class="dot ${p.loginState === 'ok' ? 'ok' : (p.loginState === 'warn' ? 'warn' : 'idle')}"></span>
            <b>${esc(p.name)}</b>
            <span class="sub">${esc(p.loginDetail || '')}</span>
          </div>
          <div class="row">
            <button type="button" class="btn sm" data-act="open" data-platform="${esc(p.id)}" data-kind="login">打开登录页 ↗</button>
          </div>
        </div>`).join('')}
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div class="row wrap">
          <b>连接 Park Studio</b>
          ${!studio.configured ? '<span class="pill">未连接</span>' : (studio.error ? '<span class="pill bad">同步失败</span>' : '<span class="pill ok">已连接</span>')}
          <span class="sub">${esc(studio.error || (studio.at ? `上次同步 ${studio.at} · ${studio.clients} 位客户` : ''))}</span>
        </div>
        <button type="button" class="btn sm primary" data-act="studioSync">立即同步</button>
      </div>
      <div class="card-body col">
        <div class="sub">把客户线索推给 Park Studio 做归因，并取回已登记凭证的实收。两个应用在同一台电脑时会自动连接；在两台电脑时，先在 Park Studio 那台运行 <code class="mono">park-studio serve --host 0.0.0.0</code> 和 <code class="mono">park-studio link</code>，再把地址和令牌填到这里。</div>
        <div class="grid-2">
          <div class="field"><label for="cfgStudioUrl">Park Studio 地址</label><input class="inp mono" id="cfgStudioUrl" value="${esc(cfg.studioUrl || '')}" placeholder="http://192.168.1.20:8792"></div>
          <div class="field"><label for="cfgStudioToken">连接令牌（同一台电脑可留空）</label><input type="password" class="inp" id="cfgStudioToken" placeholder="${cfg.hasStudioToken ? '已保存在本机（留空不变）' : 'park-studio link 显示的令牌'}"></div>
        </div>
      </div>
    </section>

    <section class="card">
      <div class="card-head"><b>群发与问卷</b></div>
      <div class="card-body grid-2">
        <div class="field"><label>AI 日报 RSS 地址</label><input class="inp mono" id="cfgFeed" value="${esc(cfg.newsletterFeedUrl || '')}"></div>
        <div class="field"><label>AI 日报公开页链接</label><input class="inp mono" id="cfgDailyUrl" value="${esc(cfg.dailyPublicUrl || '')}"></div>
        <div class="field"><label>需求问卷链接</label><input class="inp mono" id="cfgSurveyUrl" value="${esc(cfg.surveyUrl || '')}"></div>
        <div class="field"><label>问卷定期提醒间隔（天）</label><input type="number" min="1" class="inp" id="cfgInterval" value="${Number(cfg.surveyIntervalDays || 3)}"></div>
        <div class="field"><label>开源仓库关键词（回复话术用）</label><input class="inp mono" id="cfgRepo" value="${esc(cfg.repoKeyword || 'zinan92/park-studio')}"></div>
        <div class="field"><label>问卷后台密码（留空则保持不变）</label><input type="password" class="inp" id="cfgPwd" placeholder="${cfg.hasSurveyAdminPassword ? '已保存在本机（留空不变）' : '输入 /consultation-admin 密码'}"></div>
      </div>
      <div class="card-head foot-actions">
        <button type="button" class="btn primary" data-act="saveConfig">保存配置</button>
      </div>
    </section>
  `;
}

export const actions = {
  open: async el => {
    await api('POST', '/api/open-page', { platform: el.dataset.platform, kind: el.dataset.kind || 'comment', url: el.dataset.url || '' });
    toast('已在专用 Chrome 打开页面 ✓');
  },
  loginAll: async () => {
    S.data.chrome = (await api('POST', '/api/platforms/login-all')).chrome;
    toast('已在专用 Chrome 打开 4 个平台的登录页，请扫码 ✓');
    S.render();
  },
  exportCookies: async () => {
    const res = await api('POST', '/api/cookies/export');
    toast(`已导出 ${res.count} 条 Cookies 到\n${res.path}\n里面是登录凭证，传到新电脑后请删除`);
  },
  migrate: async () => {
    const res = await api('POST', '/api/migrate-studio', { window: S.window });
    S.data.hub = res.hub;
    applyFunnel(res.funnel);
    if (!res.migrated) return toast(res.reason, 'warn');
    const added = Object.entries(res.counts).filter(([k]) => !['duplicatesRemoved', 'linksRepaired'].includes(k)).reduce((n, [, v]) => n + v, 0);
    toast(added ? `已导入 ${added} 条历史数据 ✓` : '没有新的历史数据需要导入 ✓');
  },
  studioSync: async () => {
    await save(); // 先存下刚填的地址与令牌
    const res = await api('POST', '/api/studio/sync', { window: S.window });
    S.data.studio = res.studio;
    S.data.works = res.works;
    applyFunnel(res.funnel);
    if (!res.studio.configured) toast('还没有连接令牌：请先在 Park Studio 运行 park-studio link', 'warn');
    else toast(res.studio.ok ? `已同步 ${res.studio.clients} 位客户 ✓` : res.studio.error, res.studio.ok ? 'ok' : 'warn');
  },
  saveConfig: async () => { await save(); toast('配置已保存 ✓'); S.render(); },
};

async function save() {
  const res = await api('POST', '/api/config', {
    newsletterFeedUrl: val('cfgFeed'),
    dailyPublicUrl: val('cfgDailyUrl'),
    surveyUrl: val('cfgSurveyUrl'),
    surveyIntervalDays: Number(val('cfgInterval') || 3),
    repoKeyword: val('cfgRepo'),
    surveyAdminPassword: val('cfgPwd'),
    studioUrl: val('cfgStudioUrl'),
    studioToken: val('cfgStudioToken'),
  });
  S.data.config = res.config;
}
