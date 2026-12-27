(function () {
  'use strict';

  const S = {
    tab: 'overview', // overview | funnel | xhs | douyin | channels | x | settings
    window: '7d',
    onlyDm: false,
    expandAll: false,
    surveyTone: 'regular',
    data: null,
  };

  const esc = s => String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

  function toast(msg, kind = 'ok') {
    const host = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = `toast ${kind}`;
    el.textContent = msg;
    host.appendChild(el);
    setTimeout(() => el.remove(), 3000);
  }

  async function api(method, url, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || `请求失败 (${r.status})`);
    return d;
  }

  function initTheme() {
    const saved = localStorage.getItem('park_ops_theme');
    const dark = saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  }

  function toggleTheme() {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('park_ops_theme', next);
  }

  function fmtRelTs(ts) {
    if (!ts) return '';
    const ms = ts > 1e12 ? ts : ts * 1000;
    const diff = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (diff < 60) return '刚刚';
    if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`;
    return `${Math.floor(diff / 86400)}天前`;
  }

  function autoFit(ta) {
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.max(22, ta.scrollHeight)}px`;
  }

  function openModal({ title, body, foot, onOpen }) {
    const root = document.getElementById('modalRoot');
    root.innerHTML = `<div class="modal-bg" id="mBg">
      <div class="modal-box" role="dialog" aria-modal="true">
        <div class="modal-h"><span>${esc(title)}</span><button type="button" class="btn sm" data-close>×</button></div>
        <div class="modal-b">${body}</div>
        <div class="modal-f">${foot}</div>
      </div>
    </div>`;
    const close = () => { root.innerHTML = ''; };
    root.querySelector('#mBg').addEventListener('click', e => { if (e.target.id === 'mBg') close(); });
    root.querySelectorAll('[data-close]').forEach(b => b.onclick = close);
    if (onOpen) onOpen(root, close);
  }

  async function loadBootstrap() {
    S.data = await api('GET', `/api/bootstrap?window=${encodeURIComponent(S.window)}`);
    render();
  }

  async function switchWindow(win) {
    S.window = win;
    const f = await api('GET', `/api/funnel?window=${encodeURIComponent(win)}`);
    S.data.funnel = f;
    render();
  }

  function renderHeader() {
    const hub = S.data?.hub || { platforms: [], summary: {} };
    const funnel = S.data?.funnel || { stages: {} };
    const byId = Object.fromEntries((hub.platforms || []).map(p => [p.id, p]));
    const totNeed = Number(hub.summary?.needsReplyTotal || 0);
    const newIntake = Number(funnel.stages?.intake?.newCount || 0);
    const tabs = [
      { id: 'overview', label: '总览', cnt: totNeed },
      { id: 'funnel', label: '群与问卷', cnt: newIntake },
      { id: 'xhs', label: '小红书', cnt: byId.xhs?.needsReplyCount || 0 },
      { id: 'douyin', label: '抖音', cnt: byId.douyin?.needsReplyCount || 0 },
      { id: 'channels', label: '视频号', cnt: byId.channels?.needsReplyCount || 0 },
      { id: 'x', label: 'X', cnt: byId.x?.needsReplyCount || 0 },
    ];
    return `<header class="topbar">
      <div class="topbar-in">
        <a class="brand" href="#overview" data-nav="overview">
          <span class="brand-mark">P</span>
          <span>Park Studio</span>
          <span class="brand-tag">OPS</span>
        </a>
        <nav class="nav-pill" role="tablist" aria-label="主导航">
          ${tabs.map(t => `<a class="nav-tab ${S.tab === t.id ? 'on' : ''}" href="#${t.id}" data-nav="${t.id}">
            <span>${esc(t.label)}</span>${t.cnt ? `<span class="nav-cnt">${t.cnt}</span>` : ''}
          </a>`).join('')}
        </nav>
        <div class="top-acts">
          <button type="button" class="btn sm ${S.tab === 'settings' ? 'on' : ''}" data-nav="settings">设置</button>
          <button type="button" class="btn sm icon" id="btnTheme" title="切换深浅色">◐</button>
        </div>
      </div>
    </header>`;
  }

  function renderFunnelCard() {
    const f = S.data?.funnel || { stages: {} };
    const st = f.stages || {};
    const recv = st.received || { total: 0, comments: 0, dms: 0, needsReply: 0 };
    const hnd = st.handled || { total: 0, replyRate: 0 };
    const grp = st.groups || { localGroups: 0, localMembers: 0, joinedDelta: 0, joinRate: 0 };
    const cad = st.cadence || { dailyDone: false, dailySentToday: 0, dailyTargetGroups: 0, surveyDue: true, surveyDaysSince: null };
    const ink = st.intake || { windowCount: 0, totalCount: 0, newCount: 0, paidTotal: 0, revenueTotal: 0 };
    const dailyLabel = cad.dailyDone ? '今日已发 ✓' : (cad.dailyTargetGroups ? `${cad.dailySentToday}/${cad.dailyTargetGroups} 群` : '今日待发');
    const surveyLabel = cad.surveyDaysSince === null ? '问卷未发' : (cad.surveyDue ? `距上次 ${cad.surveyDaysSince} 天 · 该发了` : `${cad.surveyDaysSince} 天前发过`);
    const wins = [['today', '今天'], ['yesterday', '昨天'], ['7d', '近 7 天'], ['all', '累计']];

    return `<section class="funnel-card">
      <div class="row wrap" style="justify-content:space-between">
        <div class="row wrap">
          <b style="font-size:14px">全链路转化</b>
          <span class="sub">短视频互动 → 承接回复 → 进本地群 → 日报/问卷 → 微信变现</span>
        </div>
        <div class="win-seg">
          ${wins.map(([k, lab]) => `<button type="button" class="win-btn ${S.window === k ? 'on' : ''}" data-win="${k}">${lab}</button>`).join('')}
        </div>
      </div>
      <div class="funnel-steps">
        <a class="fstep" href="#overview" data-nav="overview">
          <div class="fstep-k">① 收到互动</div>
          <div class="fstep-v">${recv.total}</div>
          <div class="fstep-sub">评论 ${recv.comments} · 私信 ${recv.dms}</div>
        </a>
        <span class="farr">→</span>
        <a class="fstep" href="#overview" data-nav="overview">
          <div class="fstep-k">② 已回复承接</div>
          <div class="fstep-v">${hnd.total}<small>${hnd.replyRate ? ` ${hnd.replyRate}%` : ''}</small></div>
          <div class="fstep-sub">待回 ${recv.needsReply} 条</div>
        </a>
        <span class="farr">→</span>
        <a class="fstep" href="#funnel" data-nav="funnel">
          <div class="fstep-k">③ 粉丝群</div>
          <div class="fstep-v">${grp.localMembers}${grp.joinedDelta > 0 ? `<small class="good"> +${grp.joinedDelta}</small>` : ''}</div>
          <div class="fstep-sub">${grp.localGroups ? `${grp.localGroups} 个本地群${grp.joinRate ? ` · 进群率 ${grp.joinRate}%` : ''}` : '点此录入/发现群 ›'}</div>
        </a>
        <span class="farr">→</span>
        <a class="fstep" href="#funnel" data-nav="funnel">
          <div class="fstep-k">④ 群内推送</div>
          <div class="fstep-v ${cad.dailyDone ? 'ok' : 'wait'}">${dailyLabel}</div>
          <div class="fstep-sub ${cad.surveyDue ? 'warn' : ''}">${esc(surveyLabel)}</div>
        </a>
        <span class="farr">→</span>
        <a class="fstep accent" href="#funnel" data-nav="funnel">
          <div class="fstep-k">⑤ 问卷回流 / 变现</div>
          <div class="fstep-v">${ink.windowCount}<small>${ink.revenueTotal ? ` · ¥${Number(ink.revenueTotal).toLocaleString()}` : ''}</small></div>
          <div class="fstep-sub">${ink.newCount ? `待加微信 ${ink.newCount} 人` : `累计 ${ink.totalCount} 份 · 成交 ${ink.paidTotal}`}</div>
        </a>
      </div>
    </section>`;
  }

  function renderTodayBar() {
    const cad = S.data?.funnel?.stages?.cadence || {};
    const surveyHint = cad.surveyDaysSince === null
      ? '尚未记录问卷投放，建议今天发一次'
      : (cad.surveyDue ? `距上次已过 ${cad.surveyDaysSince} 天，该发了` : `${cad.surveyDaysSince} 天前发过`);
    return `<section class="today-bar">
      <div class="today-item">
        <div class="row min0">
          <span class="dot ${cad.dailyDone ? 'ok' : 'warn'}"></span>
          <b>每日 AI 日报</b>
          <span class="sub">${esc(cad.dailyDate || '')} · ${cad.dailyDone ? '今日已发群 ✓' : '待发给本地群'}</span>
        </div>
        <div class="row">
          <button type="button" class="btn sm" id="btnQuickCopyDaily">复制群发日报</button>
          ${cad.dailyDone ? '<span class="pill ok">✓ 已打卡</span>' : '<button type="button" class="btn sm primary" id="btnQuickMarkDaily">标记已发 ✓</button>'}
        </div>
      </div>
      <div class="today-sep"></div>
      <div class="today-item">
        <div class="row min0">
          <span class="dot ${cad.surveyDue ? 'warn' : 'ok'}"></span>
          <b>定期发需求问卷</b>
          <span class="sub">${esc(surveyHint)}</span>
        </div>
        <div class="row">
          <button type="button" class="btn sm" id="btnQuickCopySurvey">复制问卷文案</button>
          <button type="button" class="btn sm" id="btnQuickMarkSurvey">标记已发 ✓</button>
          <a class="btn sm" href="#funnel" data-nav="funnel">群与问卷 ›</a>
        </div>
      </div>
    </section>`;
  }

  function renderInbox(platKey) {
    const hub = S.data?.hub || { platforms: [], items: [] };
    const allItems = hub.items || [];
    const scoped = platKey ? allItems.filter(it => it.platform === platKey) : allItems;
    const curPlat = platKey ? (hub.platforms || []).find(p => p.id === platKey) : null;
    const base = S.expandAll ? scoped : scoped.filter(it => it.needsReply);
    const visible = S.onlyDm ? base.filter(it => it.kind === 'dm') : base;
    const needsN = scoped.filter(it => it.needsReply).length;
    const dmN = scoped.filter(it => it.needsReply && it.kind === 'dm').length;

    return `<section class="card">
      <div class="card-head">
        <div class="row wrap">
          <b style="font-size:15px">${platKey ? `${esc(curPlat?.name || platKey)} · ` : ''}${S.expandAll ? '全部留言与私信' : '需要回复'}</b>
          <span class="sub mono">${S.expandAll ? `${visible.length} / ${scoped.length}` : needsN}</span>
          ${curPlat?.loginState === 'warn' ? `<button type="button" class="pill warn" style="border:0;cursor:pointer" data-open-plat="${platKey}" data-open-kind="login">需重新扫码 ›</button>` : ''}
        </div>
        <div class="row wrap">
          ${(dmN > 0 || S.onlyDm) ? `<button type="button" class="btn sm ${S.onlyDm ? 'on' : ''}" id="btnOnlyDm">只看私信${dmN ? ` (${dmN})` : ''}</button>` : ''}
          <button type="button" class="btn sm ${S.expandAll ? 'on' : ''}" id="btnExpandAll">${S.expandAll ? '只看需要回复' : `展开全部 (${scoped.length})`}</button>
          ${platKey ? `
            <button type="button" class="btn sm" data-open-plat="${platKey}" data-open-kind="comment">评论页 ↗</button>
            <button type="button" class="btn sm" data-open-plat="${platKey}" data-open-kind="dm">私信页 ↗</button>
            <button type="button" class="btn sm primary" id="btnSyncPlat">同步</button>
          ` : `<button type="button" class="btn sm primary" id="btnSyncAll">同步 4 平台</button>`}
        </div>
      </div>

      ${!visible.length ? `<div class="empty">
        <b>${!scoped.length ? '还没有同步到评论和私信' : '需要回复的都清空了 ✓'}</b>
        <span class="sub">${!scoped.length ? '点右上角「同步」只读拉取最新互动，或在「设置」中一键导入 Park Studio 历史数据。' : `其余 ${scoped.length} 条普通互动已折叠。`}</span>
        ${!S.expandAll && scoped.length ? `<button type="button" class="btn sm" id="btnEmptyExpand">展开全部 (${scoped.length})</button>` : ''}
      </div>` : visible.slice(0, S.expandAll ? 120 : 60).map((it, idx) => {
        const isDm = it.kind === 'dm';
        const isDone = !!(it.repliedText || ['replied', 'converted'].includes(it.status));
        return `<article class="feed-row ${isDone ? 'done' : ''}">
          <div class="feed-head">
            <div class="who">
              ${!platKey ? `<span class="plat-badge ${esc(it.platform)}">${esc(it.platformName)}</span>` : ''}
              <b>${esc(it.authorName)}</b>
              ${isDm ? '<span class="dm-tag">私信</span>' : ''}
              ${it.bioTag ? `<span class="bio-tag" title="${esc(it.authorBio)}">${esc(it.bioTag)}</span>` : ''}
              ${it.ts ? `<span class="sub" title="${esc(it.sourceTitle)}">${esc(fmtRelTs(it.ts))}</span>` : ''}
            </div>
            <div class="row">
              ${isDone ? '<span class="pill ok">✓ 已回</span>' : `
                <button type="button" class="btn sm primary" data-copy-open="${idx}">去回复 ↗</button>
                <button type="button" class="btn sm" data-mark-done="${idx}" title="标记已回复">✓</button>
                <button type="button" class="btn sm ghost-act" data-to-client="${idx}">+线索</button>
                <button type="button" class="btn sm ghost-act" data-ignore="${idx}" title="忽略">×</button>
              `}
            </div>
          </div>
          <div class="said" title="${esc(it.sourceTitle)}">${esc(it.text)}</div>
          ${it.repliedText ? `<div class="reply-done">↳ ${esc(it.repliedText)}</div>` : `
            <div class="suggest">
              <span class="suggest-lbl">建议${it.replyHint ? ` · ${esc(it.replyHint.split('+')[0].trim())}` : ''}</span>
              <textarea rows="1" class="suggest-ta" data-draft="${idx}">${esc(it.draftReply)}</textarea>
            </div>
          `}
        </article>`;
      }).join('')}
    </section>`;
  }

  function renderFunnelPage() {
    const f = S.data?.funnel || { stages: {}, groups: [], leads: [], stageOptions: [], config: {} };
    const groups = f.groups || [];
    const leads = f.leads || [];
    const cad = f.stages?.cadence || {};
    const ink = f.stages?.intake || {};
    const stageOpts = f.stageOptions || [];
    const surveyDrafts = cad.surveyDrafts || [];
    const curDraft = surveyDrafts.find(x => x.id === S.surveyTone) || surveyDrafts[0] || { id: 'regular', label: '日常提醒', text: cad.surveyUrl || '' };

    return `
      ${renderFunnelCard()}

      <section class="card">
        <div class="card-head">
          <div class="row wrap">
            <b style="font-size:15px">粉丝群与进群追踪</b>
            <span class="sub">更新人数自动记录今日快照，算出每日进群新增</span>
          </div>
          <div class="row wrap">
            <button type="button" class="btn sm" id="btnDiscoverGroups">从浏览器发现群</button>
            <button type="button" class="btn sm primary" id="btnAddGroup">+ 添加群</button>
          </div>
        </div>
        ${!groups.length ? `<div class="empty">
          <b>还没有登记粉丝群</b>
          <span class="sub">点「从浏览器发现群」扫描抖音/小红书里建好的群，或「+ 添加群」手动录入各平台群与 ¥199 微信群。</span>
        </div>` : groups.map(g => `<div class="group-row">
          <div class="row min0 grow">
            <span class="plat-badge ${esc(g.platform)}">${esc(g.platformName)}</span>
            <div class="min0">
              <div class="row wrap">
                <b>${esc(g.name)}</b>
                <span class="pill ${g.tier === 'paid_199' ? 'paid' : ''}">${g.tier === 'paid_199' ? '¥199 微信群' : '站内免费群'}</span>
              </div>
              <div class="sub">日报：${g.dailySentToday ? '<span style="color:var(--good)">今日已发 ✓</span>' : '今日未发'} · 问卷：${g.daysSinceSurvey === null ? '未发过' : `${g.daysSinceSurvey} 天前`}</div>
            </div>
          </div>
          <div class="row">
            <input type="number" min="0" class="count-in" data-group-count="${esc(g.id)}" value="${Number(g.memberCount || 0)}">
            <span class="sub">人</span>
            ${g.windowDelta > 0 ? `<span class="pill ok">+${g.windowDelta}</span>` : '<span class="sub">±0</span>'}
          </div>
          <div class="row">
            ${g.openUrl ? `<button type="button" class="btn sm" data-open-url="${esc(g.openUrl)}" data-open-plat="${esc(g.platform)}">进群 ↗</button>` : ''}
            <button type="button" class="btn sm ${g.dailySentToday ? 'on' : ''}" data-daily-one="${esc(g.id)}">${g.dailySentToday ? '日报✓' : '打卡日报'}</button>
            <button type="button" class="btn sm" data-survey-one="${esc(g.id)}">打卡问卷</button>
            <button type="button" class="btn sm ghost-act" data-del-group="${esc(g.id)}">×</button>
          </div>
        </div>`).join('')}
      </section>

      <section class="grid-2">
        <div class="card">
          <div class="card-head">
            <div class="row"><b>每日 AI 日报 · 群发包</b><span class="sub mono">${esc(cad.dailyDate || '')}</span></div>
            <span class="pill ${cad.dailyDone ? 'ok' : ''}">${cad.dailyDone ? '今日已发 ✓' : '待发群'}</span>
          </div>
          <div class="card-body" style="display:flex;flex-direction:column;gap:10px">
            <textarea id="dailyDraftTa" rows="7" class="draft-box">${esc(cad.dailyDraft || '')}</textarea>
            <div class="row wrap">
              <button type="button" class="btn sm primary" id="btnCopyDaily">复制日报去发群</button>
              <button type="button" class="btn sm" id="btnMarkAllDaily">全部群标记已发 ✓</button>
              <a class="btn sm" href="${esc(cad.dailyUrl || 'https://park-ai-intel.com/newsletter/')}" target="_blank" rel="noopener">日报原文 ↗</a>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div class="row"><b>需求问卷 · 定期投放</b><span class="sub">每 ${cad.surveyIntervalDays || 3} 天</span></div>
            <span class="pill ${cad.surveyDue ? 'warn' : 'ok'}">${cad.surveyDaysSince === null ? '未投放' : (cad.surveyDue ? `已过 ${cad.surveyDaysSince} 天 · 该发了` : `${cad.surveyDaysSince} 天前发过`)}</span>
          </div>
          <div class="card-body" style="display:flex;flex-direction:column;gap:10px">
            <div class="row wrap">
              ${surveyDrafts.map(d => `<button type="button" class="btn sm ${curDraft.id === d.id ? 'on' : ''}" data-tone="${esc(d.id)}">${esc(d.label)}</button>`).join('')}
            </div>
            <textarea id="surveyDraftTa" rows="6" class="draft-box">${esc(curDraft.text || '')}</textarea>
            <div class="row wrap">
              <button type="button" class="btn sm primary" id="btnCopySurvey">复制问卷文案</button>
              <button type="button" class="btn sm" id="btnMarkAllSurvey">记录今日已投问卷 ✓</button>
              <a class="btn sm" href="${esc(cad.surveyUrl || 'https://park-ai-intel.com/consultation')}" target="_blank" rel="noopener">预览问卷 ↗</a>
            </div>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div class="row wrap">
            <b style="font-size:15px">需求问卷回流（带着需求与微信号来找你）</b>
            <span class="sub">待加微信 ${ink.newCount || 0} · ¥199 群 ${ink.paid199Count || 0} · 1v1 诊断 ${ink.consultCount || 0} · 陪跑 ${ink.coachingCount || 0}${ink.revenueTotal ? ` · 累计 ¥${Number(ink.revenueTotal).toLocaleString()}` : ''}</span>
          </div>
          <div class="row wrap">
            <button type="button" class="btn sm" id="btnAddLead">+ 手动登记</button>
            <button type="button" class="btn sm primary" id="btnSyncIntake">同步线上问卷</button>
          </div>
        </div>
        ${!leads.length ? `<div class="empty">
          <b>还没有同步到问卷答卷</b>
          <span class="sub">点右上角「同步线上问卷」直连 <code class="mono">park-ai-intel.com/consultation</code> 后台拉取真实答卷。</span>
        </div>` : leads.map(ld => {
          const paid = ['paid_199', 'consult_booked', 'coaching_closed'].includes(ld.stage);
          return `<article class="feed-row ${ld.stage === 'archived' ? 'done' : ''}">
            <div class="feed-head">
              <div class="who">
                <b>${esc(ld.name || '匿名')}</b>
                ${ld.wechat ? `<button type="button" class="wx-chip" data-copy-wx="${esc(ld.wechat)}">微信：${esc(ld.wechat)} ⎘</button>` : ''}
                ${(ld.topics || []).map(t => `<span class="pill">${esc(t)}</span>`).join('')}
                ${ld.budgetLabel ? `<span class="pill ${ld.serviceMode === 'consultation' ? 'paid' : ''}">${esc(ld.budgetLabel)}</span>` : ''}
                <span class="sub">${esc((ld.submittedAt || '').slice(0, 10))}</span>
              </div>
              <div class="row">
                <select class="stage-sel ${paid ? 'paid' : ''}" data-lead-stage="${esc(ld.id)}">
                  ${stageOpts.map(so => `<option value="${esc(so.id)}" ${ld.stage === so.id ? 'selected' : ''}>${esc(so.label)}</option>`).join('')}
                </select>
                ${paid ? `<input type="number" min="0" class="amt-in" data-lead-amt="${esc(ld.id)}" value="${Number(ld.amount || 0)}" title="成交金额（元）">` : ''}
              </div>
            </div>
            ${ld.message ? `<div class="said" style="font-size:13.5px">${esc(ld.message)}</div>` : ''}
          </article>`;
        }).join('')}
      </section>
    `;
  }

  function renderSettingsPage() {
    const ch = S.data?.chrome || {};
    const cfg = S.data?.config || {};
    const plats = S.data?.hub?.platforms || [];
    return `
      <section class="card">
        <div class="card-head">
          <div class="row wrap">
            <b>专用浏览器与登录态（共享 Cookies · 零重复扫码）</b>
            <span class="pill ${ch.online ? 'ok' : 'warn'}">${ch.online ? `在线 · CDP :${ch.port}` : `未启动 · 端口 :${ch.port}`}</span>
            ${ch.sharedWithStudio ? '<span class="pill paid">✓ 已自动共享 Park Studio Chrome 登录态</span>' : ''}
          </div>
          <div class="row wrap">
            <button type="button" class="btn sm primary" id="btnLoginAll">打开 4 平台登录页</button>
            <button type="button" class="btn sm" id="btnExportCk">导出 Cookies</button>
            <button type="button" class="btn sm" id="btnMigrateStudio">从 Park Studio 导入历史数据</button>
          </div>
        </div>
        <div class="card-body" style="display:flex;flex-direction:column;gap:8px">
          <div class="sub mono">Chrome Profile: ${esc(ch.profile || cfg.chromeProfile || '')}</div>
          ${plats.map(p => `<div class="row wrap" style="justify-content:space-between;padding:8px 0;border-top:1px solid var(--line-soft)">
            <div class="row">
              <span class="dot ${p.loginState === 'ok' ? 'ok' : (p.loginState === 'warn' ? 'warn' : 'idle')}"></span>
              <b>${esc(p.name)}</b>
              <span class="sub">${esc(p.loginDetail || '')}</span>
            </div>
            <div class="row">
              <button type="button" class="btn sm" data-open-plat="${esc(p.id)}" data-open-kind="login">打开登录页 ↗</button>
            </div>
          </div>`).join('')}
        </div>
      </section>

      <section class="card">
        <div class="card-head"><b>运营漏斗与同步配置</b></div>
        <div class="card-body grid-2">
          <div class="field"><label>AI 日报 RSS 地址</label><input class="inp mono" id="cfgFeed" value="${esc(cfg.newsletterFeedUrl || '')}"></div>
          <div class="field"><label>AI 日报公开页链接</label><input class="inp mono" id="cfgDailyUrl" value="${esc(cfg.dailyPublicUrl || '')}"></div>
          <div class="field"><label>需求问卷链接</label><input class="inp mono" id="cfgSurveyUrl" value="${esc(cfg.surveyUrl || '')}"></div>
          <div class="field"><label>问卷定期提醒间隔（天）</label><input type="number" min="1" class="inp" id="cfgInterval" value="${Number(cfg.surveyIntervalDays || 3)}"></div>
          <div class="field"><label>开源仓库关键词（回复话术用）</label><input class="inp mono" id="cfgRepo" value="${esc(cfg.repoKeyword || 'zinan92/park-studio')}"></div>
          <div class="field"><label>问卷后台密码（留空则保持不变）</label><input type="password" class="inp" id="cfgPwd" placeholder="${cfg.hasSurveyAdminPassword ? '已保存在本机（留空不变）' : '输入 /consultation-admin 密码'}"></div>
        </div>
        <div class="card-head" style="border-top:1px solid var(--line-soft);border-bottom:0;justify-content:flex-end">
          <button type="button" class="btn primary" id="btnSaveCfg">保存配置</button>
        </div>
      </section>
    `;
  }

  function render() {
    if (!S.data) return;
    let body = '';
    if (S.tab === 'overview') {
      body = renderFunnelCard() + renderTodayBar() + renderInbox('');
    } else if (S.tab === 'funnel') {
      body = renderFunnelPage();
    } else if (S.tab === 'settings') {
      body = renderSettingsPage();
    } else {
      body = renderInbox(S.tab);
    }

    document.getElementById('app').innerHTML = `${renderHeader()}<main class="page">${body}</main>`;
    bindEvents();
  }

  function bindEvents() {
    document.querySelectorAll('[data-nav]').forEach(el => {
      el.onclick = e => {
        e.preventDefault();
        const next = el.dataset.nav;
        S.tab = next;
        S.onlyDm = false;
        location.hash = `#${next}`;
        render();
      };
    });
    document.getElementById('btnTheme')?.addEventListener('click', toggleTheme);
    document.querySelectorAll('[data-win]').forEach(b => b.onclick = () => switchWindow(b.dataset.win).catch(err => toast(err.message, 'warn')));

    // Today quick actions
    document.getElementById('btnQuickCopyDaily')?.addEventListener('click', async () => {
      const txt = S.data?.funnel?.stages?.cadence?.dailyDraft || '';
      await navigator.clipboard.writeText(txt);
      toast('已复制今日 AI 日报（群发版） ✓');
    });
    document.getElementById('btnQuickMarkDaily')?.addEventListener('click', async e => {
      e.currentTarget.disabled = true;
      const cad = S.data?.funnel?.stages?.cadence || {};
      const res = await api('POST', '/api/groups/broadcast', { kind: 'daily', title: cad.dailyTitle || '', content: cad.dailyDraft || '', window: S.window });
      S.data.funnel = res.funnel;
      toast('已打卡：今日 AI 日报已发群 ✓');
      render();
    });
    document.getElementById('btnQuickCopySurvey')?.addEventListener('click', async () => {
      const txt = S.data?.funnel?.stages?.cadence?.surveyDrafts?.[0]?.text || '';
      await navigator.clipboard.writeText(txt);
      toast('已复制需求问卷群发文案 ✓');
    });
    document.getElementById('btnQuickMarkSurvey')?.addEventListener('click', async e => {
      e.currentTarget.disabled = true;
      const txt = S.data?.funnel?.stages?.cadence?.surveyDrafts?.[0]?.text || '';
      const res = await api('POST', '/api/groups/broadcast', { kind: 'survey', title: '需求问卷投放', content: txt, window: S.window });
      S.data.funnel = res.funnel;
      toast('已记录本次需求问卷投放 ✓');
      render();
    });

    // Inbox controls
    const platKey = ['xhs', 'douyin', 'channels', 'x'].includes(S.tab) ? S.tab : '';
    const allItems = S.data?.hub?.items || [];
    const scoped = platKey ? allItems.filter(it => it.platform === platKey) : allItems;
    const base = S.expandAll ? scoped : scoped.filter(it => it.needsReply);
    const visible = S.onlyDm ? base.filter(it => it.kind === 'dm') : base;

    document.querySelectorAll('.suggest-ta').forEach(ta => {
      autoFit(ta);
      ta.oninput = () => autoFit(ta);
    });
    document.getElementById('btnOnlyDm')?.addEventListener('click', () => { S.onlyDm = !S.onlyDm; render(); });
    document.getElementById('btnExpandAll')?.addEventListener('click', () => { S.expandAll = !S.expandAll; render(); });
    document.getElementById('btnEmptyExpand')?.addEventListener('click', () => { S.expandAll = true; render(); });

    const runSync = async (target, btn) => {
      const old = btn.textContent;
      btn.disabled = true;
      btn.textContent = '同步中…';
      try {
        const res = await api('POST', '/api/sync', { platform: target, window: S.window });
        if (res.hub) S.data.hub = res.hub;
        if (res.funnel) S.data.funnel = res.funnel;
        toast(target === 'all' ? '4 平台同步完成 ✓' : `已同步：评论 ${res.commentsScanned || 0} · 私信 ${res.dmsScanned || 0} ✓`, res.authExpired ? 'warn' : 'ok');
        render();
      } catch (err) {
        btn.disabled = false;
        btn.textContent = old;
        toast(err.message, 'warn');
      }
    };
    document.getElementById('btnSyncAll')?.addEventListener('click', e => runSync('all', e.currentTarget));
    document.getElementById('btnSyncPlat')?.addEventListener('click', e => runSync(platKey, e.currentTarget));

    document.querySelectorAll('[data-open-plat]').forEach(b => b.onclick = async () => {
      try {
        await api('POST', '/api/open-page', { platform: b.dataset.openPlat, kind: b.dataset.openKind || 'comment', url: b.dataset.openUrl || '' });
        toast('已在专用 Chrome 打开页面 ✓');
      } catch (err) { toast(err.message, 'warn'); }
    });

    document.querySelectorAll('[data-copy-open]').forEach(b => b.onclick = async () => {
      const idx = +b.dataset.copyOpen;
      const it = visible[idx];
      const ta = document.querySelector(`[data-draft="${idx}"]`);
      const txt = (ta?.value || it.draftReply || '').trim();
      if (txt) await navigator.clipboard.writeText(txt).catch(() => {});
      try {
        await api('POST', '/api/open-page', { platform: it.platform, kind: it.kind, url: it.openUrl });
        toast(`已复制建议回复并打开 ${it.platformName} ✓`);
      } catch (err) { toast(`已复制回复（${err.message}）`, 'warn'); }
    });

    document.querySelectorAll('[data-mark-done]').forEach(b => b.onclick = async () => {
      const idx = +b.dataset.markDone;
      const it = visible[idx];
      const ta = document.querySelector(`[data-draft="${idx}"]`);
      const txt = (ta?.value || it.draftReply || '已回复').trim();
      b.disabled = true;
      try {
        const res = await api('POST', '/api/item/mark-replied', { kind: it.kind, platform: it.platform, containerId: it.containerId, itemId: it.itemId, text: txt, window: S.window });
        S.data.hub = res.hub;
        S.data.funnel = res.funnel;
        toast(`已标记回复 ${it.authorName} ✓`);
        render();
      } catch (err) { b.disabled = false; toast(err.message, 'warn'); }
    });

    document.querySelectorAll('[data-to-client]').forEach(b => b.onclick = async () => {
      const it = visible[+b.dataset.toClient];
      b.disabled = true;
      try {
        const res = await api('POST', '/api/item/to-client', { kind: it.kind, platform: it.platform, containerId: it.containerId, itemId: it.itemId });
        S.data.hub = res.hub;
        toast(`已将 ${it.authorName} 记入客户线索 ✓`);
        render();
      } catch (err) { b.disabled = false; toast(err.message, 'warn'); }
    });

    document.querySelectorAll('[data-ignore]').forEach(b => b.onclick = async () => {
      const it = visible[+b.dataset.ignore];
      const res = await api('POST', '/api/item/status', { kind: it.kind, platform: it.platform, containerId: it.containerId, itemId: it.itemId, status: 'ignored', window: S.window });
      S.data.hub = res.hub;
      S.data.funnel = res.funnel;
      render();
    });

    // Funnel page actions
    document.getElementById('btnDiscoverGroups')?.addEventListener('click', async e => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = '扫描中…';
      try {
        const res = await api('POST', '/api/groups/sync-cdp', { window: S.window });
        S.data.funnel = res.funnel;
        toast(res.discovered ? `已从浏览器发现 ${res.discovered} 个本地群 ✓` : (res.error || '未发现新群，可点「+ 添加群」手动录入'), res.discovered ? 'ok' : 'warn');
        render();
      } catch (err) { btn.disabled = false; btn.textContent = '从浏览器发现群'; toast(err.message, 'warn'); }
    });

    document.getElementById('btnAddGroup')?.addEventListener('click', () => {
      openModal({
        title: '添加粉丝群 / 微信付费群',
        body: `<div class="field"><label>所在平台</label><select class="sel" id="ngPlat"><option value="douyin">抖音本地粉丝群</option><option value="xhs">小红书本地粉丝群</option><option value="channels">视频号粉丝群</option><option value="wechat">¥199 微信实战群（付费）</option></select></div>
          <div class="field"><label>群名称</label><input class="inp" id="ngName" placeholder="例如：Park的工作台群"></div>
          <div class="field"><label>当前人数</label><input type="number" min="0" class="inp" id="ngCnt" value="0"></div>`,
        foot: `<button type="button" class="btn" data-close>取消</button><button type="button" class="btn primary" id="ngSave">保存</button>`,
        onOpen(root, close) {
          root.querySelector('#ngSave').onclick = async () => {
            const platform = root.querySelector('#ngPlat').value;
            const name = root.querySelector('#ngName').value.trim();
            if (!name) return toast('请填写群名称', 'warn');
            const res = await api('POST', '/api/groups', { platform, name, memberCount: Number(root.querySelector('#ngCnt').value || 0), tier: platform === 'wechat' ? 'paid_199' : 'free_local', window: S.window });
            S.data.funnel = res.funnel;
            close();
            toast(`已添加「${name}」 ✓`);
            render();
          };
        },
      });
    });

    const groups = S.data?.funnel?.groups || [];
    document.querySelectorAll('[data-group-count]').forEach(inp => {
      inp.onchange = async () => {
        const g = groups.find(x => x.id === inp.dataset.groupCount);
        if (!g) return;
        const val = Math.max(0, parseInt(inp.value || '0', 10) || 0);
        const res = await api('POST', '/api/groups', { id: g.id, platform: g.platform, name: g.name, tier: g.tier, memberCount: val, window: S.window });
        S.data.funnel = res.funnel;
        toast(`${g.name} 已更新为 ${val} 人 ✓`);
        render();
      };
    });
    document.querySelectorAll('[data-daily-one]').forEach(b => b.onclick = async () => {
      const res = await api('POST', '/api/groups/broadcast', { kind: 'daily', groupIds: [b.dataset.dailyOne], content: document.getElementById('dailyDraftTa')?.value || '', window: S.window });
      S.data.funnel = res.funnel;
      toast('已打卡该群今日日报 ✓');
      render();
    });
    document.querySelectorAll('[data-survey-one]').forEach(b => b.onclick = async () => {
      const res = await api('POST', '/api/groups/broadcast', { kind: 'survey', groupIds: [b.dataset.surveyOne], content: document.getElementById('surveyDraftTa')?.value || '', window: S.window });
      S.data.funnel = res.funnel;
      toast('已打卡该群问卷投放 ✓');
      render();
    });
    document.querySelectorAll('[data-del-group]').forEach(b => b.onclick = async () => {
      if (!confirm('确认移除该群追踪？')) return;
      const res = await api('DELETE', `/api/groups/${encodeURIComponent(b.dataset.delGroup)}?window=${encodeURIComponent(S.window)}`);
      S.data.funnel = res.funnel;
      render();
    });

    document.getElementById('btnCopyDaily')?.addEventListener('click', async () => {
      await navigator.clipboard.writeText(document.getElementById('dailyDraftTa')?.value || '');
      toast('已复制今日 AI 日报 ✓');
    });
    document.getElementById('btnMarkAllDaily')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/groups/broadcast', { kind: 'daily', content: document.getElementById('dailyDraftTa')?.value || '', window: S.window });
      S.data.funnel = res.funnel;
      toast('全部群已打卡今日日报 ✓');
      render();
    });
    document.querySelectorAll('[data-tone]').forEach(b => b.onclick = () => { S.surveyTone = b.dataset.tone; render(); });
    document.getElementById('btnCopySurvey')?.addEventListener('click', async () => {
      await navigator.clipboard.writeText(document.getElementById('surveyDraftTa')?.value || '');
      toast('已复制需求问卷群发文案 ✓');
    });
    document.getElementById('btnMarkAllSurvey')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/groups/broadcast', { kind: 'survey', content: document.getElementById('surveyDraftTa')?.value || '', window: S.window });
      S.data.funnel = res.funnel;
      toast('已记录今日问卷投放 ✓');
      render();
    });

    document.getElementById('btnSyncIntake')?.addEventListener('click', async e => {
      const runSyncIntake = async pwd => {
        const res = await api('POST', '/api/intake/sync', { password: pwd || '', window: S.window });
        S.data.funnel = res.funnel;
        toast(res.ok ? `已同步 ${res.synced} 份线上问卷 ✓` : (res.error || '同步失败'), res.ok ? 'ok' : 'warn');
        render();
      };
      if (S.data?.funnel?.config?.hasAdminPassword) {
        await runSyncIntake('');
      } else {
        openModal({
          title: '连接线上问卷后台',
          body: `<div class="field"><label>输入一次 /consultation-admin 密码（仅存本机）</label><input type="password" class="inp" id="inPwd"></div>`,
          foot: `<button type="button" class="btn" data-close>取消</button><button type="button" class="btn primary" id="inGo">连接并同步</button>`,
          onOpen(root, close) {
            root.querySelector('#inGo').onclick = async () => {
              const p = root.querySelector('#inPwd').value.trim();
              if (!p) return toast('请输入密码', 'warn');
              close();
              await runSyncIntake(p);
            };
          },
        });
      }
    });

    document.getElementById('btnAddLead')?.addEventListener('click', () => {
      openModal({
        title: '登记高意向问卷客户',
        body: `<div class="field"><label>称呼</label><input class="inp" id="mlName" placeholder="如：王总"></div>
          <div class="field"><label>微信号</label><input class="inp" id="mlWx" placeholder="对方微信号"></div>
          <div class="field"><label>意向层级</label><select class="sel" id="mlBudget"><option value="有，想约时间">想约 1v1 诊断（¥1,000+）</option><option value="¥199 微信实战群">¥199 微信实战群</option><option value="深度陪跑咨询">高客单深度陪跑</option><option value="免费登记需求">免费登记需求</option></select></div>
          <div class="field"><label>对方痛点与背景</label><textarea class="ta" rows="3" id="mlMsg"></textarea></div>`,
        foot: `<button type="button" class="btn" data-close>取消</button><button type="button" class="btn primary" id="mlSave">保存</button>`,
        onOpen(root, close) {
          root.querySelector('#mlSave').onclick = async () => {
            const name = root.querySelector('#mlName').value.trim();
            if (!name) return toast('请填写称呼', 'warn');
            const budgetLabel = root.querySelector('#mlBudget').value;
            const res = await api('POST', '/api/intake', { name, wechat: root.querySelector('#mlWx').value.trim(), budgetLabel, serviceMode: budgetLabel.includes('1v1') ? 'consultation' : 'demand', message: root.querySelector('#mlMsg').value.trim(), window: S.window });
            S.data.funnel = res.funnel;
            close();
            toast(`已登记 ${name} ✓`);
            render();
          };
        },
      });
    });

    document.querySelectorAll('[data-copy-wx]').forEach(b => b.onclick = async () => {
      await navigator.clipboard.writeText(b.dataset.copyWx);
      toast(`已复制微信号：${b.dataset.copyWx} ✓`);
    });
    const leads = S.data?.funnel?.leads || [];
    document.querySelectorAll('[data-lead-stage]').forEach(sel => sel.onchange = async () => {
      const res = await api('POST', `/api/intake/${encodeURIComponent(sel.dataset.leadStage)}/stage`, { stage: sel.value, window: S.window });
      S.data.funnel = res.funnel;
      toast('跟进阶段已更新 ✓');
      render();
    });
    document.querySelectorAll('[data-lead-amt]').forEach(inp => inp.onchange = async () => {
      const ld = leads.find(x => x.id === inp.dataset.leadAmt);
      if (!ld) return;
      const amt = Math.max(0, parseInt(inp.value || '0', 10) || 0);
      const res = await api('POST', `/api/intake/${encodeURIComponent(ld.id)}/stage`, { stage: ld.stage, amount: amt, window: S.window });
      S.data.funnel = res.funnel;
      toast(`成交金额已更新为 ¥${amt.toLocaleString()} ✓`);
      render();
    });

    // Settings page actions
    document.getElementById('btnLoginAll')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/platforms/login-all');
      S.data.chrome = res.chrome;
      toast('已在专用 Chrome 打开 4 个平台登录页，扫码一次即可长期保活 ✓');
      render();
    });
    document.getElementById('btnExportCk')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/cookies/export');
      toast(`已导出 ${res.count} 条 Cookies → ${res.path}`);
    });
    document.getElementById('btnMigrateStudio')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/migrate-studio');
      if (res.hub) S.data.hub = res.hub;
      if (res.funnel) S.data.funnel = res.funnel;
      toast(res.migrated ? `已导入 Park Studio 历史数据 ✓` : (res.reason || '无新数据需要导入'));
      render();
    });
    document.getElementById('btnSaveCfg')?.addEventListener('click', async () => {
      const res = await api('POST', '/api/config', {
        newsletterFeedUrl: document.getElementById('cfgFeed').value.trim(),
        dailyPublicUrl: document.getElementById('cfgDailyUrl').value.trim(),
        surveyUrl: document.getElementById('cfgSurveyUrl').value.trim(),
        surveyIntervalDays: Number(document.getElementById('cfgInterval').value || 3),
        repoKeyword: document.getElementById('cfgRepo').value.trim(),
        surveyAdminPassword: document.getElementById('cfgPwd').value.trim(),
      });
      S.data.config = res.config;
      S.data.funnel = res.funnel;
      toast('配置已保存 ✓');
      render();
    });
  }

  function syncHash() {
    const raw = (location.hash || '#overview').replace(/^#/, '');
    const valid = ['overview', 'funnel', 'xhs', 'douyin', 'channels', 'x', 'settings'];
    if (raw === 'ops') S.tab = 'overview';
    else if (raw === 'ops/funnel') S.tab = 'funnel';
    else if (raw.startsWith('ops/')) S.tab = valid.includes(raw.slice(4)) ? raw.slice(4) : 'overview';
    else S.tab = valid.includes(raw) ? raw : 'overview';
  }

  initTheme();
  syncHash();
  window.addEventListener('hashchange', () => { syncHash(); render(); });
  loadBootstrap().catch(err => {
    document.getElementById('app').innerHTML = `<div class="empty"><b>无法连接 Park Studio OPS 后端</b><span class="sub">${esc(err.message)}</span></div>`;
  });
})();
