// Park Studio OPS 前端入口：导航、主题与事件分发。各页面在 js/ 下。
import * as funnel from './js/funnel.js';
import * as inbox from './js/inbox.js';
import * as settings from './js/settings.js';
import { S, loadAll } from './js/state.js';
import { esc, toast } from './js/util.js';

const TABS = ['overview', 'funnel', 'xhs', 'douyin', 'channels', 'x', 'settings'];

function headerHtml() {
  const { hub, funnel: f } = S.data;
  const tabs = [
    { id: 'overview', label: '总览', cnt: hub.summary.needsReplyTotal },
    { id: 'funnel', label: '群与问卷', cnt: f.stages.intake.newCount },
    ...hub.platforms.map(p => ({ id: p.id, label: p.name, cnt: p.needsReplyCount })),
  ];
  return `<header class="topbar" id="topbar"><div class="topbar-in">
    <a class="brand" href="#overview"><span class="brand-mark">P</span><span>Park Studio</span><span class="brand-tag">OPS</span></a>
    <nav class="nav-pill" aria-label="主导航">
      ${tabs.map(t => `<a class="nav-tab ${S.tab === t.id ? 'on' : ''}" href="#${t.id}" ${S.tab === t.id ? 'aria-current="page"' : ''}>
        <span>${esc(t.label)}</span>${t.cnt ? `<span class="nav-cnt">${t.cnt}</span>` : ''}</a>`).join('')}
    </nav>
    <div class="top-acts">
      <a class="btn sm ${S.tab === 'settings' ? 'on' : ''}" href="#settings">设置</a>
      <button type="button" class="btn sm icon" data-act="theme" title="切换深浅色" aria-label="切换深浅色">◐</button>
    </div>
  </div></header>`;
}

function pageHtml() {
  if (S.tab === 'overview') return funnel.renderFunnelCard() + funnel.renderTodayBar() + inbox.renderInbox();
  if (S.tab === 'funnel') return funnel.renderFunnelPage();
  if (S.tab === 'settings') return settings.renderSettingsPage();
  return inbox.renderInbox();
}

// 整页重画。正在输入的文字存在 S.drafts / S.texts 里，这里只需把光标放回去。
S.render = () => {
  const a = document.activeElement;
  const at = a?.dataset?.input && { name: a.dataset.input, uid: a.closest('[data-uid]')?.dataset.uid, from: a.selectionStart, to: a.selectionEnd };
  document.getElementById('app').innerHTML = `${headerHtml()}<main class="page">${pageHtml()}</main>`;
  inbox.afterRender();
  if (at) {
    const el = document.querySelector(`${at.uid ? `[data-uid="${CSS.escape(at.uid)}"] ` : ''}[data-input="${at.name}"]`);
    el?.focus();
    el?.setSelectionRange(at.from, at.to);
  }
};

// 只更新导航和漏斗里的数字，不动列表。
S.renderNumbers = () => {
  document.getElementById('topbar').outerHTML = headerHtml();
  const card = document.getElementById('funnelCard');
  if (card) card.outerHTML = funnel.renderFunnelCard();
};

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem('park_ops_theme', theme); } catch { /* 隐私模式下不记住 */ }
}

const actions = {
  ...funnel.actions, ...inbox.actions, ...settings.actions,
  theme: () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'),
};

// 所有按钮统一在这里执行：进行中禁用，出错时提示。
async function run(fn, el, fallbackHtml) {
  if (!fn || el.disabled) return;
  el.disabled = true;
  try { await fn(el); } catch (err) {
    toast(err.message, 'warn');
    if (fallbackHtml !== undefined) el.innerHTML = fallbackHtml;
    else S.render(); // 输入框恢复成后端里的值
  } finally { el.disabled = false; }
}

const app = document.getElementById('app');
app.addEventListener('click', e => {
  const el = e.target.closest('[data-act]');
  if (el) run(actions[el.dataset.act], el, el.innerHTML);
});
app.addEventListener('change', e => { if (e.target.dataset.change) run(funnel.changes[e.target.dataset.change], e.target); });
app.addEventListener('input', e => { const k = e.target.dataset.input; if (k) (inbox.inputs[k] || funnel.inputs[k])(e.target); });

function syncHash() {
  const raw = location.hash.replace(/^#(ops\/?)?/, ''); // 兼容拆分前的 #ops/… 链接
  S.tab = TABS.includes(raw) ? raw : 'overview';
  S.onlyDm = false;
}
addEventListener('hashchange', () => { syncHash(); if (S.data) { S.render(); scrollTo(0, 0); } });

syncHash();
loadAll().catch(err => {
  app.innerHTML = `<div class="empty"><b>无法连接 Park Studio OPS 后端</b><span class="sub">${esc(err.message)}</span></div>`;
});
