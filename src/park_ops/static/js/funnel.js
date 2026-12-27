// 漏斗卡、今日待办，以及「群与问卷」页。
import { S, applyFunnel, refreshFunnel } from './state.js';
import { api, copy, esc, openModal, toast, yuan } from './util.js';

const cadence = () => S.data.funnel.stages.cadence;
const curSurvey = () => cadence().surveyDrafts.find(x => x.id === S.surveyTone) || cadence().surveyDrafts[0];
// 使用者改过的群发文案放在 S.texts，页面刷新数据时不会被覆盖；换了一期日报则用新的。
const dailyText = () => S.texts[`daily:${cadence().dailyDate}`] ?? cadence().dailyDraft;
const surveyText = () => S.texts[`survey:${curSurvey().id}`] ?? curSurvey().text;

export function renderFunnelCard() {
  const st = S.data.funnel.stages;
  const { received: recv, handled: hnd, groups: grp, cadence: cad, intake: ink } = st;
  const dailyLabel = cad.dailyDone ? '今日已发 ✓' : (cad.dailyTargetGroups ? `${cad.dailySentToday}/${cad.dailyTargetGroups} 群` : '今日待发');
  const surveyLabel = cad.surveyDaysSince === null ? '问卷未发' : (cad.surveyDue ? `距上次 ${cad.surveyDaysSince} 天 · 该发了` : `${cad.surveyDaysSince} 天前发过`);
  const wins = [['today', '今天'], ['yesterday', '昨天'], ['7d', '近 7 天'], ['all', '累计']];

  return `<section class="funnel-card" id="funnelCard">
    <div class="row wrap between">
      <div class="row wrap">
        <b>全链路转化</b>
        <span class="sub">短视频互动 → 承接回复 → 进本地群 → 日报/问卷 → 微信变现</span>
      </div>
      <div class="win-seg">
        ${wins.map(([k, lab]) => `<button type="button" class="win-btn ${S.window === k ? 'on' : ''}" data-act="window" data-win="${k}">${lab}</button>`).join('')}
      </div>
    </div>
    <div class="funnel-steps">
      <a class="fstep" href="#overview">
        <div class="fstep-k">① 收到互动</div>
        <div class="fstep-v">${recv.total}</div>
        <div class="fstep-sub">评论 ${recv.comments} · 私信 ${recv.dms}</div>
      </a>
      <span class="farr">→</span>
      <a class="fstep" href="#overview">
        <div class="fstep-k">② 已回复承接</div>
        <div class="fstep-v">${hnd.total}<small>${hnd.replyRate ? ` ${hnd.replyRate}%` : ''}</small></div>
        <div class="fstep-sub">待回 ${recv.needsReply} 条</div>
      </a>
      <span class="farr">→</span>
      <a class="fstep" href="#funnel">
        <div class="fstep-k">③ 粉丝群</div>
        <div class="fstep-v">${grp.localMembers}${grp.joinedDelta > 0 ? `<small class="good"> +${grp.joinedDelta}</small>` : ''}</div>
        <div class="fstep-sub">${grp.localGroups ? `${grp.localGroups} 个本地群${grp.joinRate ? ` · 进群率 ${grp.joinRate}%` : ''}` : '点此录入/发现群 ›'}</div>
      </a>
      <span class="farr">→</span>
      <a class="fstep" href="#funnel">
        <div class="fstep-k">④ 群内推送</div>
        <div class="fstep-v ${cad.dailyDone ? 'ok' : 'wait'}">${dailyLabel}</div>
        <div class="fstep-sub ${cad.surveyDue ? 'warn' : ''}">${esc(surveyLabel)}</div>
      </a>
      <span class="farr">→</span>
      <a class="fstep accent" href="#funnel">
        <div class="fstep-k">⑤ 问卷与成交</div>
        <div class="fstep-v">${ink.windowCount}<small> 份问卷</small></div>
        <div class="fstep-sub" title="预计按跟进阶段估算；实收只算 Park Studio 里登记了凭证的收款">实收 ${yuan(ink.receivedCents)} · 预计 ¥${ink.expectedTotal.toLocaleString()}</div>
      </a>
    </div>
  </section>`;
}

export function renderTodayBar() {
  const cad = S.data.funnel.stages.cadence;
  const surveyHint = cad.surveyDaysSince === null
    ? '尚未记录问卷投放，建议今天发一次'
    : (cad.surveyDue ? `距上次已过 ${cad.surveyDaysSince} 天，该发了` : `${cad.surveyDaysSince} 天前发过`);
  return `<section class="today-bar" id="todayBar">
    <div class="today-item">
      <div class="row min0">
        <span class="dot ${cad.dailyDone ? 'ok' : 'warn'}"></span>
        <b>每日 AI 日报</b>
        <span class="sub">${esc(cad.dailyDate || '')} · ${cad.dailyDone ? '今日已发群 ✓' : '待发给本地群'}</span>
      </div>
      <div class="row">
        <button type="button" class="btn sm" data-act="copyDaily">复制群发日报</button>
        ${cad.dailyDone ? '<span class="pill ok">✓ 已打卡</span>' : '<button type="button" class="btn sm primary" data-act="markDaily">标记已发 ✓</button>'}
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
        <button type="button" class="btn sm" data-act="copySurvey">复制问卷文案</button>
        <button type="button" class="btn sm" data-act="markSurvey">标记已发 ✓</button>
        <a class="btn sm" href="#funnel">群与问卷 ›</a>
      </div>
    </div>
  </section>`;
}

function workSelect(ld) {
  const works = S.data.works;
  if (!works.length) return '';
  const cur = works.findIndex(w => w.platform === ld.platform && w.workId === ld.workId);
  return `<select class="stage-sel work-sel" data-change="leadWork" data-lead="${esc(ld.id)}" aria-label="来源作品">
    <option value="">来源作品：未选</option>
    ${works.map((w, i) => `<option value="${i}" ${i === cur ? 'selected' : ''}>${esc(w.title)}</option>`).join('')}
  </select>`;
}

export function renderFunnelPage() {
  const { groups, leads, stageOptions: stageOpts, stages } = S.data.funnel;
  const { cadence: cad, intake: ink } = stages;
  const surveyDrafts = cad.surveyDrafts;

  return `
    ${renderFunnelCard()}

    <section class="card">
      <div class="card-head">
        <div class="row wrap">
          <b class="head-title">粉丝群与进群追踪</b>
          <span class="sub">更新人数自动记录今日快照，算出每日进群新增</span>
        </div>
        <div class="row wrap">
          <button type="button" class="btn sm" data-act="discoverGroups">从浏览器发现群</button>
          <button type="button" class="btn sm primary" data-act="addGroup">+ 添加群</button>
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
            <div class="sub">日报：${g.dailySentToday ? '今日已发 ✓' : '今日未发'} · 问卷：${g.daysSinceSurvey === null ? '未发过' : `${g.daysSinceSurvey} 天前`}</div>
          </div>
        </div>
        <div class="row">
          <input type="number" min="0" class="count-in" data-change="groupCount" data-group="${esc(g.id)}" aria-label="群人数" value="${Number(g.memberCount || 0)}">
          <span class="sub">人</span>
          ${g.windowDelta > 0 ? `<span class="pill ok">+${g.windowDelta}</span>` : '<span class="sub">±0</span>'}
        </div>
        <div class="row">
          ${g.openUrl ? `<button type="button" class="btn sm" data-act="open" data-platform="${esc(g.platform)}" data-url="${esc(g.openUrl)}">进群 ↗</button>` : ''}
          <button type="button" class="btn sm ${g.dailySentToday ? 'on' : ''}" data-act="markDaily" data-group="${esc(g.id)}">${g.dailySentToday ? '日报✓' : '打卡日报'}</button>
          <button type="button" class="btn sm" data-act="markSurvey" data-group="${esc(g.id)}">打卡问卷</button>
          <button type="button" class="btn sm ghost-act" data-act="deleteGroup" data-group="${esc(g.id)}" title="移除">×</button>
        </div>
      </div>`).join('')}
    </section>

    <section class="grid-2">
      <div class="card">
        <div class="card-head">
          <div class="row"><b>每日 AI 日报 · 群发包</b><span class="sub mono">${esc(cad.dailyDate || '')}</span></div>
          <span class="pill ${cad.dailyDone ? 'ok' : ''}">${cad.dailyDone ? '今日已发 ✓' : '待发群'}</span>
        </div>
        <div class="card-body col">
          <textarea rows="7" class="draft-box" data-input="daily" aria-label="日报文案">${esc(dailyText())}</textarea>
          <div class="row wrap">
            <button type="button" class="btn sm primary" data-act="copyDaily">复制日报去发群</button>
            <button type="button" class="btn sm" data-act="markDaily">全部群标记已发 ✓</button>
            <a class="btn sm" href="${esc(cad.dailyUrl || 'https://park-ai-intel.com/newsletter/')}" target="_blank" rel="noopener">日报原文 ↗</a>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="row"><b>需求问卷 · 定期投放</b><span class="sub">每 ${cad.surveyIntervalDays || 3} 天</span></div>
          <span class="pill ${cad.surveyDue ? 'warn' : 'ok'}">${cad.surveyDaysSince === null ? '未投放' : (cad.surveyDue ? `已过 ${cad.surveyDaysSince} 天 · 该发了` : `${cad.surveyDaysSince} 天前发过`)}</span>
        </div>
        <div class="card-body col">
          <div class="row wrap">
            ${surveyDrafts.map(d => `<button type="button" class="btn sm ${curSurvey().id === d.id ? 'on' : ''}" data-act="tone" data-tone="${esc(d.id)}">${esc(d.label)}</button>`).join('')}
          </div>
          <textarea rows="6" class="draft-box" data-input="survey" aria-label="问卷文案">${esc(surveyText())}</textarea>
          <div class="row wrap">
            <button type="button" class="btn sm primary" data-act="copySurvey">复制问卷文案</button>
            <button type="button" class="btn sm" data-act="markSurvey">记录今日已投问卷 ✓</button>
            <a class="btn sm" href="${esc(cad.surveyUrl || 'https://park-ai-intel.com/consultation')}" target="_blank" rel="noopener">预览问卷 ↗</a>
          </div>
        </div>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div class="row wrap">
          <b class="head-title">需求问卷</b>
          <span class="sub">待加微信 ${ink.newCount || 0} · ¥199 群 ${ink.paid199Count || 0} · 1v1 诊断 ${ink.consultCount || 0} · 陪跑 ${ink.coachingCount || 0} · 预计 ¥${ink.expectedTotal.toLocaleString()} · 实收 ${yuan(ink.receivedCents)}</span>
        </div>
        <div class="row wrap">
          <button type="button" class="btn sm" data-act="addLead">+ 手动登记</button>
          <button type="button" class="btn sm primary" data-act="syncIntake">同步线上问卷</button>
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
              ${ld.wechat ? `<button type="button" class="wx-chip" data-act="copyWechat" data-wechat="${esc(ld.wechat)}">微信：${esc(ld.wechat)} ⎘</button>` : ''}
              ${(ld.topics || []).map(t => `<span class="pill">${esc(t)}</span>`).join('')}
              ${ld.budgetLabel ? `<span class="pill ${ld.serviceMode === 'consultation' ? 'paid' : ''}">${esc(ld.budgetLabel)}</span>` : ''}
              <span class="sub">${esc((ld.submittedAt || '').slice(0, 10))}</span>
            </div>
            <div class="row wrap">
              ${workSelect(ld)}
              <select class="stage-sel ${paid ? 'paid' : ''}" data-change="leadStage" data-lead="${esc(ld.id)}" aria-label="跟进阶段">
                ${stageOpts.map(so => `<option value="${esc(so.id)}" ${ld.stage === so.id ? 'selected' : ''}>${esc(so.label)}</option>`).join('')}
              </select>
              ${paid ? `<input type="number" min="0" class="amt-in" data-change="leadAmount" data-lead="${esc(ld.id)}" value="${Number(ld.amount || 0)}" title="预计成交额（元），不计入实收">` : ''}
            </div>
          </div>
          ${ld.receivedCents ? `<div class="reply-done">实收 ${yuan(ld.receivedCents)}（Park Studio 已登记凭证）</div>` : ''}
          ${ld.message ? `<div class="said">${esc(ld.message)}</div>` : ''}
        </article>`;
      }).join('')}
    </section>
  `;
}

async function broadcast(kind, groupId) {
  const res = await api('POST', '/api/groups/broadcast', {
    kind,
    groupIds: groupId ? [groupId] : null,
    title: kind === 'daily' ? cadence().dailyTitle : '需求问卷投放',
    content: kind === 'daily' ? dailyText() : surveyText(),
    window: S.window,
  });
  applyFunnel(res.funnel);
  toast(kind === 'daily' ? '已记录今日日报 ✓' : '已记录问卷投放 ✓');
}

async function syncIntake(password) {
  const res = await api('POST', '/api/intake/sync', { password, window: S.window });
  applyFunnel(res.funnel);
  if (res.ok) S.data.config.hasSurveyAdminPassword = true;
  toast(res.ok ? `已同步 ${res.synced} 份线上问卷 ✓` : res.error, res.ok ? 'ok' : 'warn');
}

async function postLead(id, action, body) {
  const res = await api('POST', `/api/intake/${encodeURIComponent(id)}/${action}`, { ...body, window: S.window });
  applyFunnel(res.funnel);
}

export const actions = {
  window: async el => { S.window = el.dataset.win; await refreshFunnel(); },
  copyDaily: () => copy(dailyText(), '已复制今日 AI 日报 ✓'),
  copySurvey: () => copy(surveyText(), '已复制需求问卷文案 ✓'),
  copyWechat: el => copy(el.dataset.wechat, `已复制微信号：${el.dataset.wechat} ✓`),
  markDaily: el => broadcast('daily', el.dataset.group),
  markSurvey: el => broadcast('survey', el.dataset.group),
  tone: el => { S.surveyTone = el.dataset.tone; S.render(); },
  discoverGroups: async () => {
    const res = await api('POST', '/api/groups/sync-cdp', { window: S.window });
    applyFunnel(res.funnel);
    const found = res.discovered ? `发现 ${res.discovered} 个本地群` : '没有发现新群，可以手动添加';
    toast(res.error ? `${found}\n${res.error}` : `${found}${res.discovered ? ' ✓' : ''}`, res.ok && res.discovered ? 'ok' : 'warn');
  },
  deleteGroup: async el => {
    if (!confirm('确认移除该群追踪？人数快照和打卡记录会一起删除。')) return;
    const res = await api('DELETE', `/api/groups/${encodeURIComponent(el.dataset.group)}?window=${S.window}`);
    applyFunnel(res.funnel);
  },
  addGroup: () => openModal({
    title: '添加粉丝群 / 微信付费群',
    submit: '保存',
    body: `<div class="field"><label for="ngPlat">所在平台</label><select class="sel" id="ngPlat">
        <option value="douyin">抖音本地粉丝群</option><option value="xhs">小红书本地粉丝群</option>
        <option value="channels">视频号粉丝群</option><option value="wechat">¥199 微信实战群</option></select></div>
      <div class="field"><label for="ngName">群名称</label><input class="inp" id="ngName" placeholder="例如：Park的工作台群"></div>
      <div class="field"><label for="ngCnt">当前人数</label><input type="number" min="0" class="inp" id="ngCnt" value="0"></div>`,
    onSubmit: async val => {
      const platform = val('ngPlat'), name = val('ngName');
      if (!name) throw new Error('请填写群名称');
      const res = await api('POST', '/api/groups', {
        platform, name, memberCount: Number(val('ngCnt') || 0), tier: platform === 'wechat' ? 'paid_199' : 'free_local', window: S.window,
      });
      applyFunnel(res.funnel);
      toast(`已添加「${name}」 ✓`);
    },
  }),
  addLead: () => openModal({
    title: '登记高意向客户',
    submit: '保存',
    body: `<div class="field"><label for="mlName">称呼</label><input class="inp" id="mlName" placeholder="如：王总"></div>
      <div class="field"><label for="mlWx">微信号</label><input class="inp" id="mlWx" placeholder="对方微信号"></div>
      <div class="field"><label for="mlBudget">意向层级</label><select class="sel" id="mlBudget">
        <option value="有，想约时间">想约 1v1 诊断（¥1,000+）</option><option value="¥199 微信实战群">¥199 微信实战群</option>
        <option value="深度陪跑">高客单深度陪跑</option><option value="先了解">先了解</option></select></div>
      <div class="field"><label for="mlMsg">对方痛点与背景</label><textarea class="ta" rows="3" id="mlMsg"></textarea></div>`,
    onSubmit: async val => {
      const name = val('mlName'), budgetLabel = val('mlBudget');
      if (!name) throw new Error('请填写称呼');
      const res = await api('POST', '/api/intake', {
        name, wechat: val('mlWx'), budgetLabel, serviceMode: budgetLabel.includes('约时间') ? 'consultation' : 'demand',
        message: val('mlMsg'), window: S.window,
      });
      applyFunnel(res.funnel);
      toast(`已登记 ${name} ✓`);
    },
  }),
  syncIntake: () => {
    if (S.data.config.hasSurveyAdminPassword) return syncIntake('');
    openModal({
      title: '连接线上问卷后台',
      submit: '连接并同步',
      body: '<div class="field"><label for="inPwd">/consultation-admin 密码（登录成功后保存在本机）</label><input type="password" class="inp" id="inPwd"></div>',
      onSubmit: async val => {
        if (!val('inPwd')) throw new Error('请输入密码');
        await syncIntake(val('inPwd'));
      },
    });
  },
};

export const changes = {
  groupCount: async el => {
    const g = S.data.funnel.groups.find(x => x.id === el.dataset.group);
    const memberCount = Math.max(0, parseInt(el.value || '0', 10) || 0);
    const res = await api('POST', '/api/groups', { id: g.id, platform: g.platform, name: g.name, tier: g.tier, memberCount, window: S.window });
    applyFunnel(res.funnel);
    toast(`${g.name} 已更新为 ${memberCount} 人 ✓`);
  },
  leadStage: async el => { await postLead(el.dataset.lead, 'stage', { stage: el.value }); toast('跟进阶段已更新 ✓'); },
  leadAmount: async el => {
    const ld = S.data.funnel.leads.find(x => x.id === el.dataset.lead);
    const amount = Math.max(0, parseInt(el.value || '0', 10) || 0);
    await postLead(ld.id, 'stage', { stage: ld.stage, amount });
    toast(`预计成交额已更新为 ¥${amount.toLocaleString()} ✓`);
  },
  leadWork: async el => {
    const w = S.data.works[el.value] || { platform: '', workId: '', title: '' };
    await postLead(el.dataset.lead, 'work', { platform: w.platform, workId: w.workId, workTitle: w.title });
    toast('来源作品已更新 ✓');
  },
};

export const inputs = {
  daily: el => { S.texts[`daily:${cadence().dailyDate}`] = el.value; },
  survey: el => { S.texts[`survey:${curSurvey().id}`] = el.value; },
};
