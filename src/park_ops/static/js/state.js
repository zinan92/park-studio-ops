// 页面状态与刷新。render 由 app.js 注入，避免循环依赖。
import { api } from './util.js';

export const S = {
  tab: 'overview', // overview | funnel | xhs | douyin | channels | x | settings
  window: '7d',
  onlyDm: false,
  expandAll: false,
  surveyTone: 'regular',
  limit: 60,
  data: null,
  drafts: new Map(), // uid -> 正在编辑、还没确认写入后端的回复
  texts: {}, // 改过的群发文案
  render: () => {},
};

export async function loadAll() {
  S.data = await api('GET', `/api/bootstrap?window=${S.window}`);
  S.render();
}

export function applyFunnel(funnel) {
  S.data.funnel = funnel;
  S.render();
}

export async function refreshFunnel() {
  applyFunnel(await api('GET', `/api/funnel?window=${S.window}`));
}
