/* ===========================================================================
   情報桌 — 前端
   ---------------------------------------------------------------------------
   沒有框架、沒有打包工具。純 fetch + DOM，改起來不用裝任何東西。
   =========================================================================== */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const PAGE_SIZE = 40;

const state = {
  category: 'all',
  status: 'unread',
  source: null,
  tag: null,
  query: '',
  offset: 0,
  items: [],
  total: 0,
  categoryLabel: '',
  daysAway: null,
  activeId: null,
  article: null,
  boot: null,
  polling: null,
  // 中間檯面現在是哪個視圖：'list' | 'reader'
  view: 'list',
  // 每次開文章 +1。非同步回來時對不上就代表使用者已經離開了，別再畫。
  openToken: 0,
  // 進閱讀視圖前的清單捲動位置，回來時還原
  listScroll: 0,
};

/* ---------------------------------------------------------------- API --- */

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) {
    throw new Error((data && (data.reason || data.error)) || `HTTP ${res.status}`);
  }
  return data;
}

/* -------------------------------------------------------------- 工具 --- */

function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function timeAgo(iso) {
  if (!iso) return '沒有日期';
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return '沒有日期';
  const mins = Math.floor((Date.now() - then.getTime()) / 60000);
  if (mins < 1) return '剛剛';
  if (mins < 60) return `${mins} 分鐘前`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} 小時前`;
  const days = Math.floor(hrs / 24);
  if (days < 7) return `${days} 天前`;
  return then.toLocaleDateString('zh-TW', { month: 'numeric', day: 'numeric' });
}

function fullTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '—'
    : d.toLocaleString('zh-TW', { year: 'numeric', month: 'numeric', day: 'numeric',
                                 hour: '2-digit', minute: '2-digit' });
}

let toastTimer = null;
function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.add('is-up');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('is-up'), 2800);
}

const ARCHIVE_LABEL = {
  ok: '已封存全文',
  blocked: '對方擋住了',
  failed: '沒抓到全文',
  skipped: '只留摘要',
  pending: '排隊等封存',
};

/* --------------------------------------------------------- 啟動載入 --- */

async function boot() {
  const data = await api('/api/bootstrap');
  state.boot = data;
  state.daysAway = data.days_away;   // 只在第一次進來時記，之後重整不會被洗掉

  $('#c-all').textContent = data.totals.total;
  $('#c-unread').textContent = data.totals.unread;
  $('#c-kept').textContent = data.totals.kept;
  $('#c-read').textContent = data.totals.total - data.totals.unread;

  applyCategoryCounts(data.categories);
  renderSources(data.sources);
  renderTags(data.tags);
  renderFetchStatus(data.last_fetch_at, data.auto_fetch_minutes);

  if (!window.NEWSDESK.aiEnabled) {
    $('#digest-btn').disabled = true;
    $('#digest-btn').title = '要設定 ANTHROPIC_API_KEY 才能用';
  }

  await loadList({ reset: true });
  await loadRecentNotes();

  if (data.fetch_state.running) startPolling();
  else if (data.totals.total === 0) {
    toast('資料庫還是空的，先去檯面按「抓取新資料」');
  }

  await bootBench();
}

function applyCategoryCounts(categories) {
  const map = Object.fromEntries(categories.map((c) => [c.key, c]));
  $$('.tab-count').forEach((el) => {
    const c = map[el.dataset.countFor];
    el.textContent = c && c.unread ? c.unread : '';
  });
}

function renderSources(sources) {
  const box = $('#source-list');
  const visible = state.category === 'all'
    ? sources
    : sources.filter((s) => s.category === state.category);

  if (!visible.length) {
    box.innerHTML = '<p class="rail-empty">這個分類沒有設定來源</p>';
    return;
  }

  // kind: manual 的來源沒有公開 feed，程式不會去抓，未讀數永遠是 0。
  // 混在一般來源裡看起來像壞掉，所以拉到最下面另立一區，點了直接開網站。
  const feeds = visible.filter((s) => s.kind !== 'manual');
  const marks = visible.filter((s) => s.kind === 'manual');

  const row = (s) => {
    const broken = s.last_error ? ' is-broken' : '';
    const on = state.source === s.key ? ' is-on' : '';
    const title = s.last_error ? `上次抓取失敗：${s.last_error}` : (s.note || s.name);
    return `<button class="source-row${broken}${on}" data-source="${esc(s.key)}"
              title="${esc(title)}"><span>${esc(s.name)}</span><em>${s.unread || ''}</em></button>`;
  };

  const bookmark = (s) => `<a class="source-row is-bookmark"
      href="${esc(s.home_url || s.url)}" target="_blank" rel="noopener"
      title="${esc(s.note || '沒有公開 feed，點了開原站')}"><span>${esc(s.name)}</span></a>`;

  box.innerHTML = feeds.map(row).join('')
    + (marks.length
        ? `<p class="source-note">以下沒有公開 feed，點了直接開網站</p>${marks.map(bookmark).join('')}`
        : '');
}

function renderTags(tags) {
  const block = $('#tag-block');
  if (!tags.length) { block.hidden = true; return; }
  block.hidden = false;
  $('#tag-list').innerHTML = tags.slice(0, 24).map((t) =>
    `<button data-tag="${esc(t.name)}" class="${state.tag === t.name ? 'is-on' : ''}">${esc(t.name)}</button>`
  ).join('');
}

function renderFetchStatus(lastFetch, autoMinutes) {
  const el = $('#fetch-status');
  if (!lastFetch) {
    el.textContent = '尚未抓取過';
    return;
  }
  const auto = autoMinutes > 0 ? `，之後每 ${autoMinutes} 分鐘自動抓一次` : '，自動抓取已關閉';
  el.textContent = `上次抓取 ${timeAgo(lastFetch)}${auto}`;
}

/* -------------------------------------------------------------- 清單 --- */

async function loadList({ reset = false } = {}) {
  if (reset) { state.offset = 0; state.items = []; }

  const params = new URLSearchParams({
    category: state.category,
    status: state.status,
    limit: PAGE_SIZE,
    offset: state.offset,
  });
  if (state.source) params.set('source', state.source);
  if (state.tag) params.set('tag', state.tag);
  if (state.query) params.set('q', state.query);

  const data = await api(`/api/articles?${params}`);
  state.items = reset ? data.items : state.items.concat(data.items);
  state.total = data.total;

  renderList();
  renderStandfirst();
  $('#list-foot').innerHTML = data.has_more
    ? `<button id="more-btn">再載入 ${Math.min(PAGE_SIZE, data.total - state.items.length)} 篇</button>`
    : (state.items.length ? `<p>到底了，共 ${data.total} 篇</p>` : '');
}

function renderStandfirst() {
  const el = $('#standfirst-line');
  const boot = state.boot || {};
  const catLabel = state.category === 'all' ? '全部領域' : (state.categoryLabel || '');

  if (state.query) {
    el.innerHTML = `在封存的全文裡搜「${esc(state.query)}」，找到 <b>${state.total}</b> 篇。`;
    return;
  }
  if (state.tag) {
    el.innerHTML = `標成「${esc(state.tag)}」的有 <b>${state.total}</b> 篇。`;
    return;
  }
  if (state.status === 'kept') {
    el.innerHTML = `你保留下來的 <b>${state.total}</b> 篇，都在這裡。`;
    return;
  }
  if (state.status === 'read') {
    el.innerHTML = `已經讀完歸檔的 <b>${state.total}</b> 篇。`;
    return;
  }
  if (state.total === 0) {
    el.innerHTML = `${esc(catLabel) || '這裡'}目前沒有東西。`;
    return;
  }

  const away = state.daysAway;
  const lead = (away && away >= 1)
    ? `你上次來是 <span class="away">${away} 天前</span>，`
    : '';
  const scope = state.category === 'all' ? '' : `${esc(catLabel)}的 `;
  el.innerHTML = state.status === 'unread'
    ? `${lead}檯面上還有 ${scope}<b>${state.total}</b> 篇沒讀。`
    : `${scope}總共封存了 <b>${state.total}</b> 篇。`;
}

function renderList() {
  const box = $('#list');

  if (!state.items.length) {
    box.innerHTML = blankState();
    return;
  }

  box.innerHTML = state.items.map((a) => {
    const cls = ['entry'];
    if (a.is_read) cls.push('is-read');
    if (a.is_kept) cls.push('is-kept');
    if (a.id === state.activeId) cls.push('is-active');

    const meta = [`<span class="src">${esc(a.source_name)}</span>`,
                  `<span>${timeAgo(a.published_at)}</span>`];
    if (a.extract_status === 'ok') {
      meta.push(`<span class="archived">全文已封存 ${a.word_count} 字</span>`);
    } else if (a.extract_status === 'blocked' || a.extract_status === 'failed') {
      meta.push(`<span class="thin">${ARCHIVE_LABEL[a.extract_status]}</span>`);
    }
    if (a.score) meta.push(`<span>${a.score} 分</span>`);

    const blurb = a.ai_summary || a.feed_summary;

    return `<div class="${cls.join(' ')}" data-id="${a.id}" role="listitem" tabindex="0">
      <h3 class="entry-title">${esc(a.title)}</h3>
      <div class="entry-side">
        <button class="tick" data-tick="${a.id}"
          title="${a.is_read ? '取消已讀' : '標記為讀過'}"
          aria-label="${a.is_read ? '取消已讀' : '標記為讀過'}">✓</button>
      </div>
      <div class="entry-meta">${meta.join('')}</div>
      ${blurb ? `<p class="entry-blurb">${esc(blurb)}</p>` : ''}
    </div>`;
  }).join('');
}

function blankState() {
  if (state.query) {
    return `<div class="blank"><b>沒找到「${esc(state.query)}」</b>
      搜尋只查已經封存下來的全文。剛抓進來還沒封存完的文章不會出現在結果裡。</div>`;
  }
  if (state.status === 'unread') {
    return `<div class="blank"><b>這裡清空了</b>
      這個範圍內沒有未讀的東西。切到「全部」看看讀過的，或按左下角抓一批新的進來。</div>`;
  }
  if (state.status === 'kept') {
    return `<div class="blank"><b>還沒保留任何東西</b>
      讀到值得留著的，在右邊檢視器按「保留」。之後要 AI 幫你做整合分析時，
      保留的文章會被當成重點材料。</div>`;
  }
  if (state.boot && state.boot.totals.total > 0) {
    return `<div class="blank"><b>這個範圍是空的</b>
      資料庫裡有東西，只是不在這個分類／來源底下。切到「全部」看看。</div>`;
  }
  return `<div class="blank"><b>還沒有資料</b>
    按左下角的「抓取新資料」，第一次會花幾分鐘，因為要把每篇文章的正文抓回來存起來。</div>`;
}

/* -------------------------------------------------------------- 閱讀 --- */

async function openArticle(id) {
  const token = ++state.openToken;

  state.activeId = id;
  renderList();

  let article;
  try {
    article = await api(`/api/articles/${id}`);
  } catch (e) {
    if (token !== state.openToken) return;
    state.activeId = null;
    renderList();
    toast(`打不開這篇：${e.message}`);
    return;
  }

  // 等回應這段期間，使用者可能已經按了返回、換了分類、或點了別篇。
  // 那些動作都會推進 openToken，這裡就什麼都不要做，
  // 免得舊的回應把新的畫面蓋掉（以前會出現「清單顯示 B、內文卻是 A」）。
  if (token !== state.openToken) return;

  state.article = article;

  // 只記錄「點開過」。已讀狀態一律等你自己按。
  article.open_count = (article.open_count || 0) + 1;
  api(`/api/articles/${id}/open`, { method: 'POST' }).catch(() => {});

  setView('reader');
  $('.sheet').scrollTop = 0;

  $('#reader-source').textContent = article.source_name;
  $('#reader-title').textContent = article.title;

  const bits = [fullTime(article.published_at)];
  if (article.author) bits.push(article.author);
  if (article.word_count) bits.push(`${article.word_count} 字`);
  if (article.score) bits.push(`${article.score} 分`);
  $('#reader-meta').innerHTML = bits.map((b) => `<span>${esc(b)}</span>`).join('');

  const notice = $('#reader-notice');
  const body = $('#reader-body');

  if (article.content_html) {
    body.innerHTML = sanitize(article.content_html);
  } else if (article.content_text) {
    body.innerHTML = article.content_text.split(/\n{1,}/).filter(Boolean)
      .map((p) => `<p>${esc(p)}</p>`).join('');
  } else if (article.feed_summary) {
    body.innerHTML = `<p>${esc(article.feed_summary)}</p>`;
  } else {
    body.innerHTML = '';
  }

  if (article.extract_status !== 'ok') {
    notice.hidden = false;
    notice.innerHTML = `${esc(ARCHIVE_LABEL[article.extract_status] || article.extract_status)}${
      article.extract_error ? `：${esc(article.extract_error)}` : ''
    }。<a href="${esc(article.url)}" target="_blank" rel="noopener">到原站看完整內容</a>`;
  } else {
    notice.hidden = true;
  }

  renderInspector(article);
}

/** 只留下閱讀需要的標籤，其餘剝掉。封存的 HTML 來自外部網站，不能直接信。 */
function sanitize(html) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  doc.querySelectorAll('script, style, iframe, object, embed, form, input, link, meta')
     .forEach((el) => el.remove());
  doc.querySelectorAll('*').forEach((el) => {
    Array.from(el.attributes).forEach((attr) => {
      const name = attr.name.toLowerCase();
      const keep = ['href', 'src', 'alt', 'title', 'colspan', 'rowspan'].includes(name);
      if (!keep || name.startsWith('on')) el.removeAttribute(attr.name);
      if (keep && /^\s*javascript:/i.test(attr.value)) el.removeAttribute(attr.name);
    });
    if (el.tagName === 'A') { el.target = '_blank'; el.rel = 'noopener noreferrer'; }
  });
  return doc.body.innerHTML;
}

/* ---------------------------------------------------------- 視圖切換 --- */
/* 畫面上有兩個各自獨立的視圖：
     中間檯面   #view-list  ↔ #view-reader
     右側檢視器 #inspector-empty ↔ #inspector-detail
   以前是各處手動翻 hidden，離開文章時只翻了中間那一半，
   檢視器就一直停在上一篇（連帶 state.article 也沒清，
   之後寫的筆記會存到那篇已經離開的文章上）。
   從這裡開始，所有切換只走下面三個函式，別再直接動 hidden。 */

/** 只切中間那一欄。進閱讀時記住清單捲到哪。 */
function setView(view) {
  if (view === 'reader' && state.view !== 'reader') {
    state.listScroll = $('.sheet').scrollTop;
  }
  state.view = view;
  $('#view-list').hidden = view !== 'list';
  $('#view-reader').hidden = view !== 'reader';
}

/** 離開文章的唯一入口：中間切回清單、右側檢視器清空、選取與草稿一併丟掉。
 *  restoreScroll=false 用在「換了範圍」的情境（換分類、換來源、搜尋），
 *  那時候清單內容整個換掉了，還原舊的捲動位置沒有意義。 */
function closeArticle({ restoreScroll = true } = {}) {
  state.openToken += 1;          // 讓還在飛的 openArticle 回來時知道自己過期了
  state.activeId = null;
  clearInspector();
  setView('list');
  renderList();
  $('.sheet').scrollTop = restoreScroll ? state.listScroll : 0;
  if (!restoreScroll) state.listScroll = 0;
  loadRecentNotes().catch(() => {});
}

/* ------------------------------------------------------------ 檢視器 --- */

function renderInspector(a) {
  $('#inspector-empty').hidden = true;
  $('#inspector-detail').hidden = false;

  $('#insp-title').textContent = a.title;

  const archiveOk = a.extract_status === 'ok';
  $('#insp-facts').innerHTML = `
    <dt>來源</dt><dd>${esc(a.source_name)}</dd>
    <dt>發布</dt><dd>${esc(fullTime(a.published_at))}</dd>
    <dt>抓回</dt><dd>${esc(fullTime(a.fetched_at))}</dd>
    <dt>封存</dt><dd class="${archiveOk ? 'good' : 'bad'}">${
      esc(ARCHIVE_LABEL[a.extract_status] || a.extract_status)}${
      a.word_count ? `（${a.word_count} 字）` : ''}</dd>
    <dt>點開</dt><dd>${a.open_count} 次</dd>
    <dt>讀完</dt><dd class="${a.is_read ? 'good' : ''}">${
      a.is_read ? esc(fullTime(a.read_at)) : '還沒'}</dd>`;

  const readBtn = $('#read-btn');
  readBtn.textContent = a.is_read ? '取消已讀' : '標記為讀過';
  readBtn.classList.toggle('is-on', !!a.is_read);

  const keepBtn = $('#keep-btn');
  keepBtn.textContent = a.is_kept ? '取消保留' : '保留';
  keepBtn.classList.toggle('is-on', !!a.is_kept);

  const link = $('#open-link');
  link.href = a.url;
  link.textContent = a.comments_url && a.comments_url !== a.url ? '開啟原文（另有討論串）' : '開啟原文';

  const sumBtn = $('#summarize-btn');
  sumBtn.disabled = !window.NEWSDESK.aiEnabled;
  sumBtn.title = window.NEWSDESK.aiEnabled ? '' : '要設定 ANTHROPIC_API_KEY 才能用';

  const sum = $('#insp-summary');
  if (a.ai_summary) { sum.hidden = false; sum.textContent = a.ai_summary; }
  else { sum.hidden = true; sum.textContent = ''; }

  $$('#rating button').forEach((b) =>
    b.classList.toggle('is-on', Number(b.dataset.rating) === a.rating));

  renderChips(a.tags || []);
  renderNotes(a.notes || []);
}

function renderChips(tags) {
  $('#tag-chips').innerHTML = tags.map((t) =>
    `<button data-remove-tag="${esc(t)}">${esc(t)}</button>`).join('');
}

function renderNotes(notes) {
  const box = $('#note-list');
  if (!notes.length) { box.innerHTML = ''; return; }
  box.innerHTML = notes.map((n) => `
    <div class="note">
      <div>${esc(n.body).replace(/\n/g, '<br>')}</div>
      <div class="note-time"><span>${esc(fullTime(n.created_at))}</span>
        <button data-del-note="${n.id}">刪除</button></div>
    </div>`).join('');
}

async function loadRecentNotes() {
  const data = await api('/api/notes?limit=8');
  const box = $('#recent-notes');
  if (!data.items.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<h3 class="insp-label">最近寫的筆記</h3>` + data.items.map((n) => `
    <div class="note" data-goto="${n.article_id}">
      <div class="note-of">${esc(n.title)}</div>
      <div>${esc(n.body.slice(0, 110))}${n.body.length > 110 ? '…' : ''}</div>
    </div>`).join('');
}

function clearInspector() {
  state.article = null;
  $('#inspector-detail').hidden = true;
  $('#inspector-empty').hidden = false;

  // 這些都是「上一篇」的東西。不清掉的話，下一篇按存筆記會存到錯的文章上，
  // 摘要與標籤也會短暫顯示前一篇的殘影。
  $('#note-input').value = '';
  $('#tag-input').value = '';
  $('#note-list').innerHTML = '';
  $('#tag-chips').innerHTML = '';
  $('#insp-summary').hidden = true;
  $('#insp-summary').textContent = '';
}

/* -------------------------------------------------------------- 抓取 --- */

async function startFetch() {
  const btn = $('#fetch-btn');
  btn.disabled = true;
  try {
    const res = await api('/api/fetch', { method: 'POST', body: {} });
    toast(res.message);
    startPolling();
  } catch (e) {
    toast(`抓取啟動失敗：${e.message}`);
    btn.disabled = false;
  }
}

function startPolling() {
  $('#fetch-btn').disabled = true;
  $('#progress').hidden = false;
  clearInterval(state.polling);

  state.polling = setInterval(async () => {
    let snap;
    try { snap = await api('/api/fetch/status'); }
    catch (_) { return; }

    const pct = snap.total ? Math.round((snap.done / snap.total) * 100) : 0;
    $('#progress-bar').style.width = `${pct}%`;
    $('#fetch-status').textContent = snap.message
      ? `${snap.message}（${snap.done}/${snap.total}）`
      : '處理中';

    if (!snap.running) {
      clearInterval(state.polling);
      $('#fetch-btn').disabled = false;
      $('#progress').hidden = true;

      const r = snap.last_report;
      if (r) {
        toast(`抓完了：新文章 ${r.new_articles} 篇，封存全文 ${r.extracted} 篇`
              + (r.sources_failed ? `，${r.sources_failed} 個來源失敗` : ''));
      }
      const fresh = await api('/api/bootstrap');
      state.boot = fresh;   // 注意：不覆蓋 state.daysAway
      $('#c-all').textContent = fresh.totals.total;
      $('#c-unread').textContent = fresh.totals.unread;
      $('#c-kept').textContent = fresh.totals.kept;
      $('#c-read').textContent = fresh.totals.total - fresh.totals.unread;
      applyCategoryCounts(fresh.categories);
      renderSources(fresh.sources);
      renderFetchStatus(fresh.last_fetch_at, fresh.auto_fetch_minutes);
      await loadList({ reset: true });
    }
  }, 1500);
}

/* ---------------------------------------------------------------- AI --- */

async function buildDigest() {
  const btn = $('#digest-btn');
  btn.disabled = true;
  btn.textContent = '整理中';
  $('#digest').hidden = false;
  $('#digest-title').textContent = '簡報';
  $('#digest-body').innerHTML = '<p>正在讀那些你還沒讀的東西，大概要半分鐘。</p>';

  try {
    const res = await api('/api/digest', {
      method: 'POST',
      body: { category: state.category === 'all' ? null : state.category },
    });
    if (!res.ok) {
      $('#digest-body').innerHTML = `<p>${esc(res.reason)}</p>`;
    } else {
      $('#digest-title').textContent = `簡報：讀了 ${res.article_count} 篇未讀`;
      $('#digest-body').innerHTML = renderDigestBody(res.body);
    }
  } catch (e) {
    $('#digest-body').innerHTML = `<p>整理失敗：${esc(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = '整理成簡報';
  }
}

/** 把 **粗體** 轉出來，並讓 #編號 可以點擊跳到那篇。 */
function renderDigestBody(text) {
  return esc(text)
    .split(/\n{2,}/)
    .map((p) => `<p>${p
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/#(\d+)/g, '<span class="ref" data-goto="$1">#$1</span>')
      .replace(/\n/g, '<br>')}</p>`)
    .join('');
}

async function summarizeCurrent() {
  if (!state.article) return;
  const btn = $('#summarize-btn');
  btn.disabled = true;
  btn.textContent = '摘要中';
  try {
    const res = await api(`/api/articles/${state.article.id}/summarize`,
                          { method: 'POST', body: {} });
    if (res.ok) {
      state.article.ai_summary = res.summary;
      $('#insp-summary').hidden = false;
      $('#insp-summary').textContent = res.summary;
      const listed = state.items.find((i) => i.id === state.article.id);
      if (listed) { listed.ai_summary = res.summary; renderList(); }
    } else {
      toast(res.reason);
    }
  } catch (e) {
    toast(`摘要失敗：${e.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = 'AI 摘要這篇';
  }
}

/* ------------------------------------------------------- 狀態變更 --- */

async function toggleRead(id, forceValue) {
  const item = state.items.find((i) => i.id === id);
  const next = forceValue !== undefined ? forceValue : !(item ? item.is_read : false);
  const res = await api(`/api/articles/${id}/read`, { method: 'POST', body: { read: next } });

  if (item) { item.is_read = res.state.is_read; item.read_at = res.state.read_at; }
  if (state.article && state.article.id === id) {
    Object.assign(state.article, res.state);
    renderInspector(state.article);
  }

  // 在「未讀」視圖標記已讀 → 那一列就該離開檯面
  if (state.status === 'unread' && res.state.is_read) {
    state.items = state.items.filter((i) => i.id !== id);
    state.total = Math.max(0, state.total - 1);
    renderStandfirst();
  }
  renderList();
  syncCounts(res.totals, res.counts);
}

async function toggleKeep(id) {
  const current = state.article && state.article.id === id
    ? state.article.is_kept
    : (state.items.find((i) => i.id === id) || {}).is_kept;
  const res = await api(`/api/articles/${id}/keep`,
                        { method: 'POST', body: { kept: !current } });
  const item = state.items.find((i) => i.id === id);
  if (item) item.is_kept = res.state.is_kept;
  if (state.article && state.article.id === id) {
    Object.assign(state.article, res.state);
    renderInspector(state.article);
  }
  renderList();
  syncCounts(res.totals, res.counts);
  toast(res.state.is_kept ? '保留了' : '取消保留');
}

function syncCounts(totals, counts) {
  if (totals) {
    $('#c-all').textContent = totals.total;
    $('#c-unread').textContent = totals.unread;
    $('#c-kept').textContent = totals.kept;
    $('#c-read').textContent = totals.total - totals.unread;
  }
  if (counts) {
    $$('.tab-count').forEach((el) => {
      const c = counts[el.dataset.countFor];
      el.textContent = c && c.unread ? c.unread : '';
    });
  }
}

/* ------------------------------------------------------------ 事件 --- */

/** 換分類 / 換狀態 / 換來源 / 換標籤 / 搜尋 —— 這些都是「換一個範圍」。
 *  共通的善後只有一套：離開目前這篇、收起簡報、清單重載回第一頁。
 *  以前每個 handler 各寫各的，只呼叫 closeReader() 就換頁，
 *  結果右側檢視器留在上一篇。現在統一從這裡走。 */
async function changeScope(mutate) {
  mutate();
  closeArticle({ restoreScroll: false });
  $('#digest').hidden = true;
  await loadList({ reset: true });
}

function wire() {

  // 分類分頁
  $$('.tab').forEach((tab) => tab.addEventListener('click', () => changeScope(() => {
    $$('.tab').forEach((t) => { t.classList.remove('is-on'); t.setAttribute('aria-selected', 'false'); });
    tab.classList.add('is-on');
    tab.setAttribute('aria-selected', 'true');
    state.category = tab.dataset.category;
    state.categoryLabel = tab.firstChild.textContent.trim();
    state.source = null;
    if (state.boot) renderSources(state.boot.sources);
  })));

  // 狀態篩選
  $$('.filter').forEach((btn) => btn.addEventListener('click', () => changeScope(() => {
    $$('.filter').forEach((b) => b.classList.remove('is-on'));
    btn.classList.add('is-on');
    state.status = btn.dataset.status;
  })));

  // 來源
  $('#source-list').addEventListener('click', (e) => {
    const row = e.target.closest('[data-source]');
    if (!row) return;
    changeScope(() => {
      state.source = state.source === row.dataset.source ? null : row.dataset.source;
      if (state.boot) renderSources(state.boot.sources);
    });
  });

  // 標籤
  $('#tag-list').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tag]');
    if (!btn) return;
    changeScope(() => {
      state.tag = state.tag === btn.dataset.tag ? null : btn.dataset.tag;
      if (state.boot) renderTags(state.boot.tags);
    });
  });

  // 搜尋
  $('#search-form').addEventListener('submit', (e) => {
    e.preventDefault();
    changeScope(() => { state.query = $('#search-input').value.trim(); });
  });

  // 清單：點開 vs 打勾
  $('#list').addEventListener('click', async (e) => {
    const tick = e.target.closest('[data-tick]');
    if (tick) {
      e.stopPropagation();
      await toggleRead(Number(tick.dataset.tick));
      return;
    }
    const entry = e.target.closest('.entry');
    if (entry) await openArticle(Number(entry.dataset.id));
  });

  $('#list').addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const entry = e.target.closest('.entry');
    if (!entry) return;
    e.preventDefault();
    await openArticle(Number(entry.dataset.id));
  });

  $('#list-foot').addEventListener('click', async (e) => {
    if (!e.target.closest('#more-btn')) return;
    state.offset += PAGE_SIZE;
    await loadList();
  });

  $('#back-btn').addEventListener('click', () => closeArticle());

  // 這頁全部標為讀過
  $('#mark-page-btn').addEventListener('click', async () => {
    const ids = state.items.filter((i) => !i.is_read).map((i) => i.id);
    if (!ids.length) { toast('這頁沒有未讀的'); return; }
    if (!confirm(`把目前這 ${ids.length} 篇全部標成讀過？`)) return;
    const res = await api('/api/articles/read-many', { method: 'POST', body: { ids } });
    toast(`標記了 ${res.marked} 篇`);
    syncCounts(res.totals, res.counts);
    await loadList({ reset: true });
  });

  // AI
  $('#digest-btn').addEventListener('click', buildDigest);
  $('#digest-close').addEventListener('click', () => { $('#digest').hidden = true; });
  $('#summarize-btn').addEventListener('click', summarizeCurrent);

  // 簡報 / 最近筆記裡的 #編號 跳轉
  document.addEventListener('click', async (e) => {
    const ref = e.target.closest('[data-goto]');
    if (!ref) return;
    await openArticle(Number(ref.dataset.goto));
  });

  // 檢視器動作
  $('#read-btn').addEventListener('click', () => {
    if (state.article) toggleRead(state.article.id);
  });
  $('#keep-btn').addEventListener('click', () => {
    if (state.article) toggleKeep(state.article.id);
  });

  $('#rating').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-rating]');
    if (!btn || !state.article) return;
    const value = Number(btn.dataset.rating);
    const next = state.article.rating === value ? null : value;
    const res = await api(`/api/articles/${state.article.id}/rating`,
                          { method: 'POST', body: { rating: next } });
    state.article.rating = res.rating;
    $$('#rating button').forEach((b) =>
      b.classList.toggle('is-on', Number(b.dataset.rating) === res.rating));
  });

  // 標籤編輯
  $('#tag-input').addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter' || !state.article) return;
    e.preventDefault();
    const value = e.target.value.trim();
    if (!value) return;
    const tags = Array.from(new Set([...(state.article.tags || []), value]));
    const res = await api(`/api/articles/${state.article.id}/tags`,
                          { method: 'POST', body: { tags } });
    state.article.tags = res.tags;
    e.target.value = '';
    renderChips(res.tags);
    if (state.boot) { state.boot.tags = res.all_tags; renderTags(res.all_tags); }
  });

  $('#tag-chips').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-remove-tag]');
    if (!btn || !state.article) return;
    const tags = (state.article.tags || []).filter((t) => t !== btn.dataset.removeTag);
    const res = await api(`/api/articles/${state.article.id}/tags`,
                          { method: 'POST', body: { tags } });
    state.article.tags = res.tags;
    renderChips(res.tags);
    if (state.boot) { state.boot.tags = res.all_tags; renderTags(res.all_tags); }
  });

  // 筆記
  $('#note-save').addEventListener('click', saveNote);
  $('#note-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) saveNote();
  });

  $('#note-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-del-note]');
    if (!btn || !confirm('刪掉這則筆記？')) return;
    await api(`/api/notes/${btn.dataset.delNote}`, { method: 'DELETE' });
    state.article.notes = state.article.notes.filter((n) => n.id !== Number(btn.dataset.delNote));
    renderNotes(state.article.notes);
  });

  // 抓取
  $('#fetch-btn').addEventListener('click', startFetch);

  // 日間 / 夜間
  const saved = localStorage.getItem('newsdesk-theme');
  if (saved) document.documentElement.dataset.theme = saved;
  $('#theme-toggle').addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'night' ? 'day' : 'night';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('newsdesk-theme', next);
  });

  // 鍵盤：Esc 回清單、/ 跳到搜尋
  document.addEventListener('keydown', (e) => {
    const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName);
    if (e.key === 'Escape') {
      // 正在打字時 Esc 只離開輸入框，不要把整篇文章關掉、把草稿弄丟
      if (typing) { document.activeElement.blur(); return; }
      if (state.view === 'reader') closeArticle();
    }
    if (e.key === '/' && !typing) {
      e.preventDefault();
      $('#search-input').focus();
    }
  });
}

async function saveNote() {
  if (!state.article) return;
  const input = $('#note-input');
  const body = input.value.trim();
  if (!body) return;
  const note = await api(`/api/articles/${state.article.id}/notes`,
                         { method: 'POST', body: { body } });
  state.article.notes = [...(state.article.notes || []), note];
  input.value = '';
  renderNotes(state.article.notes);
  toast('筆記存好了');
}

/* ═══════════════════════════════ 整理台 ══════════════════════════════════
   檯面是「一篇一篇」，整理台是「一件一件」。同一批資料的兩種看法，
   共用同一個資料庫，但整理台上的東西已經被壓過一次，而且只壓一次。

   這裡完全不會自己去呼叫 AI。畫面上所有東西都是查資料庫查來的，
   唯一會花錢的入口是你自己按下那顆「整理」。
   ------------------------------------------------------------------------- */

const bench = {
  deck: 'brief',            // brief | desk
  view: 'latest',           // latest（這一期） | browse（依領域瀏覽） | kept（釘住的）
  scope: 'all',             // 要整理哪個範圍
  briefId: null,            // 正在看哪一期
  brief: null,
  cards: [],
  activeCard: null,
  query: '',
  polling: null,
  forecastSeq: 0,
};

const DECK_KEY = 'newsdesk.deck';

/* ------------------------------------------------------------ 分頁切換 --- */

function setDeck(name) {
  bench.deck = name;
  $('#deck-desk').hidden = name !== 'desk';
  $('#deck-brief').hidden = name !== 'brief';
  $$('.deck-tab').forEach((t) => {
    const on = t.dataset.deck === name;
    t.classList.toggle('is-on', on);
    t.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  try { localStorage.setItem(DECK_KEY, name); } catch (_) { /* 無痕模式會丟錯，不重要 */ }
}

function syncDeckBadges() {
  const b = state.boot;
  if (!b) return;
  $('#deck-badge-brief').textContent = b.undigested_total ? b.undigested_total : '';
  $('#deck-badge-desk').textContent = b.totals.unread ? b.totals.unread : '';
}

/* -------------------------------------------------------------- 左欄 --- */

function renderUndigested(categories) {
  const rows = categories.map((c) => `
    <div class="undig-row ${c.undigested ? '' : 'is-zero'}">
      <span>${esc(c.label)}</span><em>${c.undigested || 0}</em>
    </div>`).join('');
  $('#undigested-list').innerHTML = rows || '<p class="rail-empty">還沒有資料</p>';
}

/** 按下去之前先告訴你要花多少。整理會花錢，這行必須在按鈕正上方。 */
async function refreshForecast() {
  const seq = ++bench.forecastSeq;
  const el = $('#brief-forecast');
  el.textContent = '正在算這次要送多少';
  let f;
  try {
    f = await api('/api/briefs/estimate', { method: 'POST', body: { scope: bench.scope } });
  } catch (e) {
    if (seq === bench.forecastSeq) el.textContent = `算不出來：${e.message}`;
    return;
  }
  if (seq !== bench.forecastSeq) return;     // 使用者已經換過範圍了，這份過期

  if (!f.articles) {
    el.innerHTML = '這個範圍裡<b>沒有</b>還沒整理過的文章。';
    $('#brief-btn').disabled = true;
    return;
  }
  $('#brief-btn').disabled = !window.NEWSDESK.aiEnabled;

  const bits = [
    `這次送 <b>${f.articles}</b> 篇`,
    `分 <b>${f.batches}</b> 批`,
    `估 <span class="forecast-cost">$${f.est_cost_usd.toFixed(2)}</span>`,
  ];
  const notes = [];
  if (f.deferred) notes.push(`另外 ${f.deferred} 篇留到下一輪`);
  if (f.reused_summaries) notes.push(`${f.reused_summaries} 篇直接用已有的摘要，不重送全文`);
  notes.push(f.calibrated
    ? `金額已用你前幾次的實際花費校正（×${f.calibration}）`
    : '金額是預估，實際以 Claude 回報的為準');

  el.innerHTML = bits.join('，')
    + `<span class="forecast-note">${esc(notes.join('　·　'))}</span>`;
}

async function loadBriefs() {
  const { items } = await api('/api/briefs');
  const rows = items.map((b) => `
    <button class="brief-row ${b.id === bench.briefId ? 'is-on' : ''}" data-brief="${b.id}">
      ${esc(b.scope_label)} · ${b.card_count} 張卡
      <span class="brief-when">${timeAgo(b.created_at)} · 讀了 ${b.article_count} 篇${
        b.cost_usd ? ` · $${b.cost_usd.toFixed(2)}` : ''}</span>
    </button>`).join('');
  $('#brief-list').innerHTML = rows
    || '<p class="rail-empty">還沒整理過任何一期</p>';
  return items;
}

/* ------------------------------------------------------------ 中間 --- */

function groupCards(cards) {
  const labels = Object.fromEntries((state.boot?.categories || []).map((c) => [c.key, c.label]));
  const order = (state.boot?.categories || []).map((c) => c.key);
  const groups = new Map(order.map((k) => [k, []]));
  cards.forEach((c) => {
    if (!groups.has(c.category)) groups.set(c.category, []);
    groups.get(c.category).push(c);
  });

  let html = '';
  for (const [key, items] of groups) {
    if (!items.length) continue;
    html += `<h3 class="card-group-title">${esc(labels[key] || key)}</h3>`;
    html += items.map((c) => `
      <button class="card ${c.id === bench.activeCard?.id ? 'is-on' : ''} ${c.is_kept ? 'is-kept' : ''}"
              data-card="${c.id}" data-importance="${c.importance}">
        <p class="card-title">${esc(c.title)}</p>
        <p class="card-gist">${esc(c.gist)}</p>
        <div class="card-meta">
          <span>來源 ${c.sources.length} 篇</span>
          <span>${esc(c.scope_label)} · ${timeAgo(c.created_at)}</span>
        </div>
      </button>`).join('');
  }
  return html;
}

function renderBench() {
  const overview = $('#overview');
  const showOverview = bench.view === 'latest' && bench.brief?.overview;
  overview.hidden = !showOverview;
  if (showOverview) overview.textContent = bench.brief.overview;

  $('#cards').innerHTML = bench.cards.length
    ? groupCards(bench.cards)
    : blankBench();
  $('#brief-standfirst').textContent = benchStandfirst();
}

function benchStandfirst() {
  const undone = state.boot?.undigested_total || 0;
  if (bench.view === 'kept') return `你釘住的 ${bench.cards.length} 張卡`;
  if (bench.view === 'browse') {
    return bench.query
      ? `搜「${bench.query}」找到 ${bench.cards.length} 張卡`
      : `整理過的卡片共 ${bench.cards.length} 張，依領域排好了`;
  }
  if (!bench.brief) return `整理台還是空的。左邊有 ${undone} 篇沒整理過的，按「整理」壓成卡片。`;
  return `${bench.brief.scope_label} · ${bench.brief.card_count} 張卡，`
       + `從 ${bench.brief.article_count} 篇文章整理出來 · ${timeAgo(bench.brief.created_at)}`;
}

function blankBench() {
  if (bench.view === 'kept') {
    return '<div class="blank"><b>還沒釘住任何一張卡</b>'
         + '在卡片上按「釘住」，之後不管過幾期都找得回來。</div>';
  }
  if (bench.query) {
    return `<div class="blank"><b>找不到符合的卡片</b>換個關鍵字試試。</div>`;
  }
  const undone = state.boot?.undigested_total || 0;
  if (!window.NEWSDESK.aiEnabled) {
    return '<div class="blank"><b>AI 功能沒開，整理不了</b>'
         + '裝好官方 Claude Code 並登入，重開這支程式就會自動偵測到。</div>';
  }
  return `<div class="blank"><b>整理台還是空的</b>`
       + `左邊有 ${undone} 篇抓下來但還沒整理過的。按「整理」，`
       + `它會讀過一輪、壓成幾張主題卡放在這裡。同一篇只會被讀一次。</div>`;
}

/* ------------------------------------------------------------ 右欄 --- */

function renderCardDetail(card) {
  bench.activeCard = card;
  $('#card-empty').hidden = true;
  $('#card-detail').hidden = false;

  $('#card-title').textContent = card.title;
  const labels = Object.fromEntries((state.boot?.categories || []).map((c) => [c.key, c.label]));
  const weight = ['', '存著備查', '有空看', '再忙也該知道'][card.importance] || '';
  $('#card-facts').innerHTML = `
    <dt>領域</dt><dd>${esc(labels[card.category] || card.category)}</dd>
    <dt>份量</dt><dd>${esc(weight)}</dd>
    <dt>出自</dt><dd>${esc(card.scope_label)} · ${timeAgo(card.created_at)}</dd>`;

  $('#card-gist').textContent = card.gist;
  $('#card-why-block').hidden = !card.why;
  $('#card-why').textContent = card.why || '';

  const keepBtn = $('#card-keep-btn');
  keepBtn.textContent = card.is_kept ? '取消釘住' : '釘住';
  keepBtn.classList.toggle('act-primary', !card.is_kept);

  $('#card-sources').innerHTML = card.sources.map((s) => `
    <button class="card-source ${s.is_read ? 'is-read' : ''}" data-src="${s.id}">
      ${esc(s.title)}
      <span class="src-where">${esc(s.source_name)} · ${timeAgo(s.published_at)}${
        s.is_read ? ' · 讀過了' : ''}</span>
    </button>`).join('') || '<p class="rail-empty">這張卡沒有連到文章</p>';

  $$('.card').forEach((el) => el.classList.toggle('is-on', Number(el.dataset.card) === card.id));
}

function clearCardDetail() {
  bench.activeCard = null;
  $('#card-empty').hidden = false;
  $('#card-detail').hidden = true;
  $$('.card').forEach((el) => el.classList.remove('is-on'));
}

/* ------------------------------------------------------------ 載入 --- */

async function openBrief(id) {
  bench.view = 'latest';
  syncBenchTabs();
  bench.brief = await api(`/api/briefs/${id}`);
  bench.briefId = id;
  bench.cards = bench.brief.cards;
  clearCardDetail();
  renderBench();
  $$('.brief-row').forEach((r) => r.classList.toggle('is-on', Number(r.dataset.brief) === id));
}

async function loadCards() {
  const q = new URLSearchParams();
  if (bench.view === 'kept') q.set('kept', '1');
  if (bench.query) q.set('q', bench.query);
  const { items } = await api(`/api/brief-cards?${q}`);
  bench.brief = null;
  bench.briefId = null;
  bench.cards = items;
  clearCardDetail();
  renderBench();
  $$('.brief-row').forEach((r) => r.classList.remove('is-on'));
}

function syncBenchTabs() {
  $$('.btab').forEach((t) => {
    const on = t.dataset.bview === bench.view;
    t.classList.toggle('is-on', on);
    t.setAttribute('aria-selected', on ? 'true' : 'false');
  });
}

async function refreshBench() {
  if (bench.view === 'latest') {
    const items = await loadBriefs();
    if (items.length) await openBrief(bench.briefId || items[0].id);
    else { bench.brief = null; bench.cards = []; clearCardDetail(); renderBench(); }
  } else {
    await loadBriefs();
    await loadCards();
  }
}

/* ------------------------------------------------------------ 整理 --- */

async function startBrief() {
  $('#brief-btn').disabled = true;
  try {
    const res = await api('/api/briefs/build', { method: 'POST', body: { scope: bench.scope } });
    toast(res.message);
    pollBrief();
  } catch (e) {
    toast(`整理啟動失敗：${e.message}`);
    $('#brief-btn').disabled = false;
  }
}

function pollBrief() {
  $('#brief-btn').disabled = true;
  $('#brief-progress').hidden = false;
  clearInterval(bench.polling);

  bench.polling = setInterval(async () => {
    let snap;
    try { snap = await api('/api/briefs/status'); }
    catch (_) { return; }

    const pct = snap.total ? Math.round((snap.done / snap.total) * 100) : 8;
    $('#brief-progress-bar').style.width = `${pct}%`;
    $('#brief-status').textContent = snap.message || '整理中';

    if (snap.running) return;

    clearInterval(bench.polling);
    $('#brief-btn').disabled = false;
    $('#brief-progress').hidden = true;

    const r = snap.last_result;
    if (r && r.ok) {
      toast(`整理完了：${r.cards} 張卡，讀了 ${r.articles} 篇，花了 $${r.cost_usd.toFixed(2)}`
            + (r.dropped ? `（丟掉 ${r.dropped} 張引用不到來源的）` : ''));
      (r.errors || []).forEach((msg) => toast(msg));
      bench.briefId = r.brief_id;
    } else if (snap.phase === 'error') {
      toast(`整理失敗：${snap.message}`);
    }
    await reloadBoot();
    await refreshBench();
    await refreshForecast();
  }, 2000);
}

async function skipOld() {
  const days = Number(prompt('幾天前的未整理文章要直接標成已整理？\n\n'
    + '（不會送給 AI、不花錢，文章一篇都不會刪，檯面上照樣搜得到。\n'
    + '這是用來清掉第一次使用時累積下來的舊帳。）', '30'));
  if (!days || days < 1) return;
  const res = await api('/api/briefs/skip-old',
                        { method: 'POST', body: { days, scope: bench.scope } });
  toast(`${res.skipped} 篇標成已整理，沒有花任何費用`);
  await reloadBoot();
  await refreshForecast();
}

/** 重新拿一份 bootstrap，兩個分頁的數字一起更新。 */
async function reloadBoot() {
  const fresh = await api('/api/bootstrap');
  state.boot = fresh;                 // 注意：不覆蓋 state.daysAway
  applyCategoryCounts(fresh.categories);
  renderUndigested(fresh.categories);
  syncDeckBadges();
  $('#c-all').textContent = fresh.totals.total;
  $('#c-unread').textContent = fresh.totals.unread;
  $('#c-kept').textContent = fresh.totals.kept;
  $('#c-read').textContent = fresh.totals.total - fresh.totals.unread;
}

/* ------------------------------------------------------------ 接線 --- */

function wireBench() {
  $$('.deck-tab').forEach((t) => t.addEventListener('click', () => setDeck(t.dataset.deck)));

  $('#brief-scope').addEventListener('change', (e) => {
    bench.scope = e.target.value;
    refreshForecast();
  });
  $('#brief-btn').addEventListener('click', startBrief);
  $('#skip-old-btn').addEventListener('click', () => skipOld().catch((e) => toast(e.message)));

  $('#brief-list').addEventListener('click', (e) => {
    const row = e.target.closest('[data-brief]');
    if (row) openBrief(Number(row.dataset.brief)).catch((err) => toast(err.message));
  });

  $$('.btab').forEach((t) => t.addEventListener('click', async () => {
    bench.view = t.dataset.bview;
    syncBenchTabs();
    if (bench.view === 'latest') { bench.query = ''; $('#card-search').value = ''; }
    await refreshBench();
  }));

  $('#card-search-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    bench.query = $('#card-search').value.trim();
    if (bench.query && bench.view === 'latest') { bench.view = 'browse'; syncBenchTabs(); }
    await loadCards();
  });

  $('#cards').addEventListener('click', (e) => {
    const el = e.target.closest('[data-card]');
    if (!el) return;
    const card = bench.cards.find((c) => c.id === Number(el.dataset.card));
    if (card) renderCardDetail(card);
  });

  $('#card-keep-btn').addEventListener('click', async () => {
    const card = bench.activeCard;
    if (!card) return;
    const res = await api(`/api/brief-cards/${card.id}/keep`,
                          { method: 'POST', body: { kept: !card.is_kept } });
    card.is_kept = res.is_kept;
    renderBench();          // 卡片牆上那道綠邊要跟著變
    renderCardDetail(card);
    toast(card.is_kept ? '釘住了' : '取消釘住');
  });

  // 從卡片跳到它引用的那篇原文——整理台與檯面之間唯一的通道
  $('#card-sources').addEventListener('click', (e) => {
    const el = e.target.closest('[data-src]');
    if (!el) return;
    setDeck('desk');
    openArticle(Number(el.dataset.src)).catch((err) => toast(err.message));
  });
}

async function bootBench() {
  wireBench();
  try {
    const saved = localStorage.getItem(DECK_KEY);
    if (saved === 'desk' || saved === 'brief') setDeck(saved);
  } catch (_) { /* 讀不到就用預設的整理台 */ }

  renderUndigested(state.boot.categories);
  syncDeckBadges();
  if (!window.NEWSDESK.aiEnabled) {
    $('#brief-btn').disabled = true;
    $('#brief-btn').title = '要先裝好官方 Claude Code 並登入';
  }
  await refreshBench();
  await refreshForecast();
  if (state.boot.brief_state?.running) pollBrief();
}

/* ------------------------------------------------------------ 起動 --- */

wire();
boot().catch((e) => {
  document.querySelector('#list').innerHTML =
    `<div class="blank"><b>載入失敗</b>${esc(e.message)}。看一下終端機的錯誤訊息。</div>`;
});
