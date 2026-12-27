// 收件箱。处理一条只更新这一条，正在编辑的其他回复不受影响。
import { S } from './state.js';
import { api, autoFit, esc, fmtRelTs, toast } from './util.js';

const PLATFORMS = ['xhs', 'douyin', 'channels', 'x'];
const platformTab = () => (PLATFORMS.includes(S.tab) ? S.tab : '');
const isDone = it => !!it.repliedText || ['replied', 'converted', 'ignored'].includes(it.status);
const draftOf = it => S.drafts.get(it.uid) ?? it.draftReply;
const find = uid => S.data.hub.items.find(it => it.uid === uid);
const keyOf = it => ({ kind: it.kind, platform: it.platform, containerId: it.containerId, itemId: it.itemId });

// 数字来自后端对全部记录的统计，不是数页面上有几条。
function totals() {
  const plats = S.data.hub.platforms.filter(p => !platformTab() || p.id === platformTab());
  const sum = k => plats.reduce((n, p) => n + p[k], 0);
  return { need: sum('needsReplyCount'), needDms: sum('needsReplyDms'), all: sum('totalAll'), allDms: sum('totalDms') };
}

function visibleItems() {
  const plat = platformTab();
  return S.data.hub.items.filter(it =>
    (!plat || it.platform === plat) && (S.expandAll || it.needsReply) && (!S.onlyDm || it.kind === 'dm'));
}

function matching() {
  const t = totals();
  if (S.expandAll) return S.onlyDm ? t.allDms : t.all;
  return S.onlyDm ? t.needDms : t.need;
}

function rowHtml(it) {
  const done = isDone(it), warnings = it.warnings || [];
  const label = { replied: '✓ 已回', converted: '✓ 已记为线索', ignored: '已忽略' }[it.status] || '✓ 已回';
  return `<article class="feed-row ${done ? 'done' : ''}" data-uid="${esc(it.uid)}">
    <div class="feed-head">
      <div class="who">
        ${platformTab() ? '' : `<span class="plat-badge ${esc(it.platform)}">${esc(it.platformName)}</span>`}
        <b>${esc(it.authorName)}</b>
        ${it.kind === 'dm' ? '<span class="dm-tag">私信</span>' : ''}
        ${it.bioTag ? `<span class="bio-tag" title="${esc(it.authorBio)}">${esc(it.bioTag)}</span>` : ''}
        ${it.ts ? `<span class="sub" title="${esc(it.sourceTitle)}">${esc(fmtRelTs(it.ts))}</span>` : ''}
      </div>
      <div class="row">
        ${done ? `<span class="pill ${it.status === 'ignored' ? '' : 'ok'}">${label}</span>` : `
          <button type="button" class="btn sm primary" data-act="reply">去回复 ↗</button>
          <button type="button" class="btn sm" data-act="done" title="已在平台上回复，标记完成">✓</button>
          <button type="button" class="btn sm ghost-act" data-act="toClient">+线索</button>
          <button type="button" class="btn sm ghost-act" data-act="ignore" title="忽略">×</button>`}
      </div>
    </div>
    <div class="said" title="${esc(it.sourceTitle)}">${esc(it.text)}</div>
    ${it.repliedText ? `<div class="reply-done">↳ ${esc(it.repliedText)}</div>` : done ? '' : `
      <div class="suggest">
        <span class="suggest-lbl">建议${it.replyHint ? ` · ${esc(it.replyHint.split('+')[0].trim())}` : ''}</span>
        <textarea rows="1" class="suggest-ta" data-input="draft" aria-label="回复 ${esc(it.authorName)}">${esc(draftOf(it))}</textarea>
      </div>
      <div class="draft-note" data-note>${esc(warnings.join('；'))}</div>`}
  </article>`;
}

function syncNote() {
  const plats = S.data.hub.platforms.filter(p => !platformTab() || p.id === platformTab());
  const failed = plats.filter(p => p.lastSyncStatus === 'warn');
  if (failed.length) {
    return `<div class="sync-note bad">上次同步没有完成：${failed.map(p => `${esc(p.name)}（${esc(p.lastSyncError)}${p.lastSyncAt ? `，数据停在 ${esc(p.lastSyncAt)}` : ''}）`).join('；')}</div>`;
  }
  const synced = plats.filter(p => p.lastSyncAt);
  return synced.length ? `<div class="sync-note">上次同步：${synced.map(p => `${platformTab() ? '' : `${esc(p.name)} `}${esc(p.lastSyncAt.slice(5, 16))}`).join(' · ')}</div>` : '';
}

const emptyHtml = t => `<div class="empty">
  <b>${t.all ? '需要回复的都清空了 ✓' : '还没有同步到评论和私信'}</b>
  <span class="sub">${t.all ? `其余 ${t.all} 条普通互动已折叠。` : '点右上角「同步」只读拉取最新互动，或在「设置」里导入 Park Studio 历史数据。'}</span>
  ${!S.expandAll && t.all ? `<button type="button" class="btn sm" data-act="expandAll">展开全部 (${t.all})</button>` : ''}
</div>`;

export function renderInbox() {
  const plat = platformTab(), t = totals(), items = visibleItems();
  const cur = S.data.hub.platforms.find(p => p.id === plat);
  return `<section class="card" id="inbox">
    <div class="card-head">
      <div class="row wrap">
        <b class="head-title">${plat ? `${esc(cur.name)} · ` : ''}${S.expandAll ? '全部留言与私信' : '需要回复'}</b>
        <span class="sub mono" data-total>${matching()}</span>
        ${cur?.loginState === 'warn' ? `<button type="button" class="btn sm" data-act="open" data-platform="${plat}" data-kind="login">需重新扫码 ›</button>` : ''}
      </div>
      <div class="row wrap">
        ${t.needDms || S.onlyDm ? `<button type="button" class="btn sm ${S.onlyDm ? 'on' : ''}" data-act="onlyDm">只看私信</button>` : ''}
        <button type="button" class="btn sm ${S.expandAll ? 'on' : ''}" data-act="expandAll">${S.expandAll ? '只看需要回复' : `展开全部 (${t.all})`}</button>
        ${plat ? `<button type="button" class="btn sm" data-act="open" data-platform="${plat}" data-kind="comment">评论页 ↗</button>
          <button type="button" class="btn sm" data-act="open" data-platform="${plat}" data-kind="dm">私信页 ↗</button>` : ''}
        <button type="button" class="btn sm primary" data-act="sync">${plat ? '同步' : '同步 4 平台'}</button>
      </div>
    </div>
    ${syncNote()}
    <div data-rows>${items.length ? items.map(rowHtml).join('') : emptyHtml(t)}</div>
    ${items.length && items.length < matching() ? '<div class="card-foot"><button type="button" class="btn sm" data-act="more">加载更多</button></div>' : ''}
  </section>`;
}

export const afterRender = () => document.querySelectorAll('.suggest-ta').forEach(autoFit);

// ---------- 草稿：停止输入后自动保存 ----------
const timers = new Map();

async function saveDraft(uid, opts) {
  clearTimeout(timers.get(uid));
  timers.delete(uid);
  const it = find(uid), text = S.drafts.get(uid);
  if (!it || text === undefined) return;
  const { warnings } = await api('POST', '/api/item/draft', { ...keyOf(it), text }, opts);
  Object.assign(it, { warnings });
  if (text.trim()) it.draftReply = text;
  if (S.drafts.get(uid) === text) S.drafts.delete(uid); // 保存期间又改过，就等下一次
  const note = document.querySelector(`[data-uid="${CSS.escape(uid)}"] [data-note]`);
  if (note) note.textContent = warnings.join('；');
}

export const inputs = {
  draft: el => {
    const { uid } = el.closest('[data-uid]').dataset;
    autoFit(el);
    S.drafts.set(uid, el.value);
    clearTimeout(timers.get(uid));
    timers.set(uid, setTimeout(() => saveDraft(uid).catch(err => toast(`草稿没有保存：${err.message}`, 'warn')), 600));
  },
};

// 关页面前把还没保存的草稿发出去
addEventListener('pagehide', () => S.drafts.forEach((_, uid) => saveDraft(uid, { keepalive: true }).catch(() => {})));

// ---------- 处理一条 ----------
async function handle(el, path, extra, message) {
  const row = el.closest('[data-uid]'), it = find(row.dataset.uid);
  clearTimeout(timers.get(it.uid));
  const res = await api('POST', path, { ...keyOf(it), ...extra(it), window: S.window });
  S.drafts.delete(it.uid);
  Object.assign(it, res.item);
  S.data.hub.platforms = res.platforms;
  S.data.hub.summary = res.summary;
  S.data.funnel.stages = res.stages;
  if (S.expandAll) row.outerHTML = rowHtml(it); else row.remove();
  S.renderNumbers();
  document.querySelector('#inbox [data-total]').textContent = matching();
  toast(message(it) + (res.warnings?.length ? `\n提醒：${res.warnings.join('；')}` : ''), res.warnings?.length ? 'warn' : 'ok');
  // 已加载的处理完了、后面还有，就接着取
  if (!visibleItems().length) await (matching() ? reloadHub() : S.render());
}

async function reloadHub() {
  S.data.hub = await api('GET', `/api/hub?limit=${S.limit}`);
  S.render();
}

const describe = r => `${r.name}：${r.ok ? `评论 ${r.commentsScanned} · 私信 ${r.dmsScanned}` : `没有完成（${r.error}）`}`;

export const actions = {
  onlyDm: () => { S.onlyDm = !S.onlyDm; S.render(); },
  expandAll: () => { S.expandAll = !S.expandAll; S.render(); },
  more: async () => { S.limit += 100; await reloadHub(); },
  sync: async el => {
    el.textContent = '同步中…';
    const res = await api('POST', '/api/sync', { platform: platformTab() || 'all', window: S.window });
    S.data.hub = res.hub;
    S.data.funnel = res.funnel;
    S.limit = 60;
    S.render();
    const failed = res.results.filter(r => !r.ok).length;
    const head = !failed ? '同步完成 ✓' : failed === res.results.length ? '同步失败' : `${failed} 个平台没有同步成功`;
    toast([head, ...res.results.map(describe)].join('\n'), failed ? 'warn' : 'ok');
  },
  reply: async el => {
    const it = find(el.closest('[data-uid]').dataset.uid);
    const text = draftOf(it).trim();
    const copied = await navigator.clipboard.writeText(text).then(() => true, () => false);
    await api('POST', '/api/open-page', { platform: it.platform, kind: it.kind, url: it.openUrl });
    const notes = [copied ? `已复制回复并打开${it.platformName} ✓` : `已打开${it.platformName}，但浏览器不允许自动复制，请手动复制`];
    if (it.warnings.length) notes.push(`提醒：${it.warnings.join('；')}`);
    toast(notes.join('\n'), copied && !it.warnings.length ? 'ok' : 'warn');
  },
  done: el => handle(el, '/api/item/mark-replied', it => ({ text: draftOf(it).trim() || '已回复' }), it => `已标记回复 ${it.authorName} ✓`),
  toClient: el => handle(el, '/api/item/to-client', () => ({}), it => `已将 ${it.authorName} 记为客户线索 ✓`),
  ignore: el => handle(el, '/api/item/status', () => ({ status: 'ignored' }), it => `已忽略 ${it.authorName}`),
};
