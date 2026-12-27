// 与业务无关的小工具。
export const esc = s => String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
export const yuan = cents => `¥${(cents / 100).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`;

export function toast(msg, kind = 'ok') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  document.getElementById('toasts').appendChild(el);
  setTimeout(() => el.remove(), kind === 'warn' ? 7000 : 3500);
}

export async function api(method, url, body, opts = {}) {
  const init = { method, headers: {}, ...opts };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(url, init); } catch { throw new Error('连不上 OPS 后端，请确认 park-ops serve 还在运行'); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `请求失败（${r.status}）`);
  return d;
}

export async function copy(text, done) {
  try { await navigator.clipboard.writeText(text); } catch { throw new Error('浏览器不允许复制，请手动选中文字'); }
  toast(done);
}

export function fmtRelTs(ts) {
  if (!ts) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`;
  return `${Math.floor(diff / 86400)}天前`;
}

export function autoFit(ta) {
  ta.style.height = 'auto';
  ta.style.height = `${Math.max(22, ta.scrollHeight)}px`;
}

// 出错时保留弹窗和已填内容，在弹窗里显示原因。
export function openModal({ title, body, submit, onSubmit }) {
  const root = document.getElementById('modalRoot');
  root.innerHTML = `<div class="modal-bg"><form class="modal-box" role="dialog" aria-modal="true" aria-label="${esc(title)}">
    <div class="modal-h"><span>${esc(title)}</span><button type="button" class="btn sm" data-close aria-label="关闭">×</button></div>
    <div class="modal-b">${body}<div class="draft-note" role="alert"></div></div>
    <div class="modal-f"><button type="button" class="btn" data-close>取消</button><button class="btn primary">${esc(submit)}</button></div>
  </form></div>`;
  const bg = root.firstElementChild, form = bg.firstElementChild, btn = form.querySelector('.btn.primary');
  const close = () => { root.innerHTML = ''; };
  bg.onclick = e => { if (e.target === bg || e.target.closest('[data-close]')) close(); };
  bg.onkeydown = e => { if (e.key === 'Escape') close(); };
  form.onsubmit = async e => {
    e.preventDefault();
    btn.disabled = true;
    try {
      await onSubmit(id => form.querySelector(`#${id}`).value.trim());
      close();
    } catch (err) {
      form.querySelector('[role=alert]').textContent = err.message;
      btn.disabled = false;
    }
  };
  form.querySelector('input, select, textarea')?.focus();
}
