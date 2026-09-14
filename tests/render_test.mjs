import { JSDOM } from 'jsdom';
import fs from 'fs';

// 用 NEWSDESK_URL 指到別的 port，就能跟你平常開著的那個實例並存 —— 這支測試
// 需要的是 demo 資料（12 篇），跟真實資料庫的數字對不上。
//   NEWSDESK_DATA_DIR=/tmp/uitest NEWSDESK_PORT=5177 python run.py --no-browser
//   NEWSDESK_URL=http://127.0.0.1:5177 node tests/render_test.mjs
const BASE = process.env.NEWSDESK_URL || 'http://127.0.0.1:5111';

const html = await (await fetch(`${BASE}/`)).text();
const dom = new JSDOM(html, { runScripts: 'outside-only', url: `${BASE}/`,
                              pretendToBeVisual: true });
const { window } = dom;
window.fetch = (u, o) => fetch(new URL(u, BASE).href, o);
Object.defineProperty(window, "localStorage", { value: { getItem: () => null, setItem: () => {} }, configurable: true });
window.confirm = () => true;
window.NEWSDESK = { aiEnabled: false, version: 'test' };
global.window = window; global.document = window.document;
window.addEventListener('error', e => console.log('  [JS 錯誤]', e.message));

const js = fs.readFileSync('../newsdesk/static/app.js', 'utf8');
window.eval(js);
await new Promise(r => setTimeout(r, 300));
if (window.document.querySelector('#list').textContent.includes('載入失敗'))
  console.log('  [boot 失敗]', window.document.querySelector('#list').textContent);

await new Promise(r => setTimeout(r, 2500));
const d = window.document;

const fails = [];
const ok = (label, cond, extra='') => {
  console.log((cond ? '  \x1b[32m✓\x1b[0m ' : '  \x1b[31m✗\x1b[0m ') + label + (cond?'':' '+extra));
  if (!cond) fails.push(label);
};

console.log('\n\x1b[1m前端渲染驗證\x1b[0m\n');

const entries = d.querySelectorAll('.entry');
ok(`清單渲染出 ${entries.length} 列`, entries.length === 8, `(未讀應為 8)`);
ok('標題用了 entry-title', d.querySelectorAll('.entry-title').length === entries.length);
ok('未讀列沒有 is-read class', d.querySelectorAll('.entry.is-read').length === 0);
ok('保留列有 is-kept 標記', d.querySelectorAll('.entry.is-kept').length === 3,
   `(實得 ${d.querySelectorAll('.entry.is-kept').length})`);
ok('每列都有打勾鈕', d.querySelectorAll('.entry .tick').length === entries.length);
ok('封存狀態有顯示', d.querySelectorAll('.entry-meta .archived').length > 0);
ok('擋住的來源有標記', d.querySelectorAll('.entry-meta .thin').length > 0);

const stand = d.querySelector('#standfirst-line').innerHTML;
ok('開場句有未讀數', /<b>8<\/b>/.test(stand), `實得: ${stand}`);
console.log(`     開場句 → ${d.querySelector('#standfirst-line').textContent}`);

const sources = d.querySelectorAll('.source-row');
ok(`左欄列出 ${sources.length} 個來源`, sources.length > 30);
ok('來源有未讀數', Array.from(sources).some(s => s.querySelector('em').textContent.trim()));

const tabs = d.querySelectorAll('.tab');
ok('分類分頁有 12 個（全部 + 11 領域）', tabs.length === 12, `(實得 ${tabs.length})`);
const counts = Array.from(d.querySelectorAll('.tab-count')).filter(e=>e.textContent).length;
ok(`分頁顯示未讀數（${counts} 個分類有數字）`, counts === 5, `(實得 ${counts})`);

ok('標籤區有出現', !d.querySelector('#tag-block').hidden);
ok(`標籤數 ${d.querySelectorAll('#tag-list button').length}`, d.querySelectorAll('#tag-list button').length === 5);

ok('計數器：全部 12', d.querySelector('#c-all').textContent === '12');
ok('計數器：未讀 8', d.querySelector('#c-unread').textContent === '8');
ok('計數器：保留 3', d.querySelector('#c-kept').textContent === '3');
ok('計數器：讀過 4', d.querySelector('#c-read').textContent === '4');

ok('AI 關掉時整理鈕停用', d.querySelector('#brief-btn').disabled === true);
ok('檢視器預設是空狀態', d.querySelector('#inspector-detail').hidden === true);

// 點開一篇
d.querySelector('.entry').dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 900));
ok('點開後切到閱讀視圖', d.querySelector('#view-reader').hidden === false);
ok('閱讀視圖有標題', d.querySelector('#reader-title').textContent.length > 5);
ok('閱讀視圖有正文段落', d.querySelectorAll('#reader-body p').length >= 3,
   `(實得 ${d.querySelectorAll('#reader-body p').length})`);
ok('檢視器切到詳細', d.querySelector('#inspector-detail').hidden === false);
ok('檢視器有 6 項資訊', d.querySelectorAll('#insp-facts dt').length === 6);
console.log(`     檢視器顯示 → ${d.querySelector('#insp-facts').textContent.replace(/\s+/g,' ').slice(0,90)}`);

// 驗證「點開 ≠ 已讀」
const before = d.querySelector('#c-unread').textContent;
await new Promise(r => setTimeout(r, 600));
ok('點開沒有把未讀數減掉', d.querySelector('#c-unread').textContent === before,
   `(前 ${before} 後 ${d.querySelector('#c-unread').textContent})`);
ok('已讀鈕顯示「標記為讀過」', d.querySelector('#read-btn').textContent.includes('標記為讀過'));

// ---- 視圖生命週期：離開文章時，中間與右側必須一起收乾淨 ----
// 這裡驗的是曾經的 bug：closeReader() 只翻中間那一欄，
// 檢視器留在上一篇，state.article 也沒清掉。
d.querySelector('#note-input').value = '這是還沒存的草稿';

d.querySelector('#back-btn').dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 400));
ok('回清單：中間切回清單視圖', d.querySelector('#view-list').hidden === false);
ok('回清單：閱讀視圖收起來', d.querySelector('#view-reader').hidden === true);
ok('回清單：檢視器回到空狀態', d.querySelector('#inspector-detail').hidden === true
   && d.querySelector('#inspector-empty').hidden === false);
ok('回清單：沒存的筆記草稿被清掉', d.querySelector('#note-input').value === '');
ok('回清單：清單沒有殘留選取列', d.querySelectorAll('.entry.is-active').length === 0);

// 換分類時同樣要離開文章（以前這條會壞：中間回清單，右側停在上一篇）
d.querySelector('.entry').dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 900));
ok('再次點開：檢視器有內容', d.querySelector('#inspector-detail').hidden === false);

d.querySelectorAll('.tab')[1].dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 900));
ok('換分類：中間切回清單', d.querySelector('#view-list').hidden === false
   && d.querySelector('#view-reader').hidden === true);
ok('換分類：檢視器也一起清空', d.querySelector('#inspector-detail').hidden === true,
   '(檢視器停在上一篇 = 舊 bug 復發)');

/* ─────────────────────────── 整理台 ─────────────────────────── */
console.log('');
console.log('整理台');
console.log('');

d.querySelector('[data-deck="brief"]').dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 500));
ok('切到整理台：檯面收起、整理台出現',
   d.querySelector('#deck-brief').hidden === false && d.querySelector('#deck-desk').hidden === true);

const cards = d.querySelectorAll('.card');
ok(`示範那一期渲染出 ${cards.length} 張卡`, cards.length === 2, `(示範資料有 2 張)`);
ok('卡片依領域分組', d.querySelectorAll('.card-group-title').length === 2);
ok('重要度寫進 data-importance',
   Array.from(cards).every(c => ['1','2','3'].includes(c.dataset.importance)));
ok('總覽有顯示', d.querySelector('#overview').hidden === false
   && d.querySelector('#overview').textContent.length > 50);
ok('未整理清單列出全部 11 個領域', d.querySelectorAll('.undig-row').length === 11,
   `(實得 ${d.querySelectorAll('.undig-row').length})`);
ok('期數清單有示範那一期', d.querySelectorAll('.brief-row').length === 1);

const forecast = d.querySelector('#brief-forecast').textContent;
ok('示範資料全部整理過了，預估行要說沒東西可整理',
   /沒有/.test(forecast), `實得: ${forecast.trim().slice(0, 60)}`);
ok('沒東西可整理時「整理」鈕要停用', d.querySelector('#brief-btn').disabled === true);

cards[0].dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 300));
ok('點卡片會開右欄', d.querySelector('#card-detail').hidden === false);
const srcs = d.querySelectorAll('.card-source');
ok('右欄列出這張卡引用的文章', srcs.length >= 1, `(實得 ${srcs.length})`);

// 從卡片跳回檯面看原文 —— 兩個分頁之間唯一的通道
srcs[0].dispatchEvent(new window.MouseEvent('click', {bubbles:true}));
await new Promise(r => setTimeout(r, 900));
ok('點來源文章會跳到檯面', d.querySelector('#deck-desk').hidden === false
   && d.querySelector('#deck-brief').hidden === true);
ok('而且直接打開那篇原文', d.querySelector('#view-reader').hidden === false,
   '(應該進閱讀視圖，不是停在清單)');

console.log(fails.length ? `\n\x1b[31m${fails.length} 項失敗\x1b[0m\n` : '\n\x1b[32m前端渲染全部正確。\x1b[0m\n');
process.exit(fails.length ? 1 : 0);

/* 執行方式（需要先另開一個終端機跑 python run.py，而且資料庫要是 demo 資料）：
     npm install jsdom
     node tests/render_test.mjs
   這支測試會用 jsdom 把真正的 app.js 跑一遍，驗證清單、閱讀視圖、
   檢視器都渲染正確，特別是「點開 ≠ 已讀」這條規則。 */
