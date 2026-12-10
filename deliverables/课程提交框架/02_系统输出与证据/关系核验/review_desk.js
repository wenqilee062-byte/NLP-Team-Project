const revision = window.reviewDeskRevision;
const labelNames = window.reviewLabelNames;
const stableKey = 'member-c-review-records-v1';
const cases = Array.from(document.querySelectorAll('.case'));
const byId = id => document.getElementById(id);
const isServer = location.protocol === 'http:' || location.protocol === 'https:';
let reviews = {};
let serverToken = null;
let directory = null;

function message(text) { byId('status').textContent = text; }
function timestamp(row) { return Date.parse(row.saved_at || '') || 0; }

function merge(records, sourceRevision) {
  let count = 0;
  for (const row of records) {
    if (!row || typeof row !== 'object') continue;
    const card = byId(row.code);
    if (!card || !card.classList.contains('case') || row.archive_id !== card.dataset.ident ||
        (row.sha256 || '') !== card.dataset.digest || typeof row.note !== 'string') continue;
    const incoming = {...row, based_on_revision: row.based_on_revision || sourceRevision};
    if (!reviews[row.code] || timestamp(incoming) >= timestamp(reviews[row.code])) {
      reviews[row.code] = incoming;
      count++;
    }
  }
  return count;
}

function cache() {
  try { localStorage.setItem(stableKey, JSON.stringify(reviews)); }
  catch { message('浏览器存储不可用。请使用文件夹保存或导出 JSON。'); }
}

function restoreCache() {
  try {
    for (const key of Object.keys(localStorage).filter(k => k.startsWith('member-c-review-'))) {
      const data = JSON.parse(localStorage.getItem(key));
      if (data && typeof data === 'object') {
        merge(Object.values(data), key === stableKey ? null : key.slice('member-c-review-'.length));
      }
    }
  } catch { message('部分旧记录无法读取，可导入以前导出的 JSON。'); }
}

function selectedLabels(card) {
  const values = Array.from(card.querySelector('.finalLabels').selectedOptions, o => o.value);
  if (values.includes('unknown') && values.length > 1) throw new Error('用途未知须单独选择');
  return !values.length || values[0] === 'unknown' ? null : values;
}
function setLabels(card, labels) {
  for (const option of card.querySelector('.finalLabels').options) {
    option.selected = labels ? labels.includes(option.value) : option.value === 'unknown';
  }
}
function labelText(labels) { return labels ? labels.map(v => labelNames[v]).join('、') : '用途未知'; }

function refreshForms() {
  for (const card of cases) {
    const row = reviews[card.id];
    if (!row) continue;
    card.querySelector('.decisionSelect').value = row.decision;
    card.querySelector('textarea').value = row.note;
    if (Object.prototype.hasOwnProperty.call(row, 'final_labels')) setLabels(card, row.final_labels);
    card.querySelector('.adoption').value = row.adoption_status || card.dataset.adoption;
    if (row.evidence_locator) card.querySelector('.evidenceLocator').value = row.evidence_locator;
    card.querySelector('.consistent').checked = row.labels_consistent === true && row.based_on_revision === revision;
    card.querySelector('.labelHeading').textContent = '／' + labelText(row.final_labels === undefined ? JSON.parse(card.dataset.labels) : row.final_labels) +
      (row.based_on_revision === revision ? '（已保存最终标签）' : '（待复核）');
    card.querySelector('.reviewVersion').textContent = row.based_on_revision === revision
      ? '已保存本版决定。' : '已找回旧版意见，材料已更新，请复看后重新保存。';
  }
  const current = Object.values(reviews).filter(r => r.based_on_revision === revision).length;
  byId('saved').textContent = '本版已保存 ' + current + ' 条，找回历史意见 ' +
    (Object.keys(reviews).length - current) + ' 条';
}

function filter() {
  let visible = 0;
  for (const card of cases) {
    const text = (card.id + ' ' + card.dataset.title + ' ' + card.dataset.kind + ' ' +
      card.dataset.proposed).toLowerCase();
    const mode = byId('valueFilter').value;
    const highValue = mode === 'known' ? card.dataset.known === 'supported_candidate'
      : mode === 'use' ? card.dataset.use === 'supported_candidate'
      : mode === 'unknown' ? Number(card.dataset.score) === 0 : true;
    card.hidden = !highValue || !!(byId('target').value && card.dataset.target !== byId('target').value)
      || !text.includes(byId('search').value.toLowerCase());
    if (!card.hidden) visible++;
  }
  byId('visible').textContent = visible + ' 条可见';
}

function sortCards() {
  const sorted = [...cases].sort((a, b) => byId('sort').value === 'priority'
    ? Number(b.dataset.score) - Number(a.dataset.score) || a.id.localeCompare(b.id)
    : a.id.localeCompare(b.id));
  for (const card of sorted) byId('caseList').append(card);
}

function packet() {
  return {revision, run: 'c-full-real-1208', exported_at: new Date().toISOString(),
    reviews: Object.values(reviews)};
}

async function writeFolder() {
  const name = '核验意见-' + revision.slice(0, 12) + '.json';
  const write = async () => {
    const file = await directory.getFileHandle(name, {create: true});
    const existing = await file.getFile();
    if (existing.size) {
      const stored = JSON.parse(await existing.text());
      merge(stored.reviews || [], stored.revision);
    }
    const stream = await file.createWritable();
    try {
      await stream.write(JSON.stringify(packet(), null, 2));
      await stream.close();
    } catch (error) {
      await stream.abort();
      throw error;
    }
    return name;
  };
  return navigator.locks ? navigator.locks.request('member-c-audit-file', write) : write();
}

for (const card of cases) {
  const resetBtn = card.querySelector('.resetNote');
  if (resetBtn) {
    resetBtn.onclick = () => {
      card.querySelector('textarea').value = card.dataset.proposed || '';
      message('已恢复 ' + card.id + ' 默认建议句，点击保存后生效。');
    };
  }
  card.querySelector('.save').onclick = async () => {
    const decision = card.querySelector('.decisionSelect').value;
    const note = card.querySelector('textarea').value.trim();
    if (!decision || !note) { message('请选择决定并填写核验理由。'); return; }
    let labels;
    try { labels = selectedLabels(card); } catch (error) { message(error.message); return; }
    const adoption = card.querySelector('.adoption').value;
    const locator = card.querySelector('.evidenceLocator').value.trim();
    const consistent = card.querySelector('.consistent').checked;
    if (adoption === 'not_used' && (labels || []).some(v => ['method_use', 'method_extension'].includes(v))) {
      message('明确未采用与方法采用或扩展标签冲突，请核对。'); return;
    }
    if (decision === '验收并纳入主结论' && (!consistent || !locator ||
        !(labels || []).some(v => ['positive_appraisal', 'method_use', 'method_extension'].includes(v)))) {
      message('纳入主结论需选择正评、采用或扩展标签，填写证据位置，并勾选一致性确认。'); return;
    }
    const entry = {code: card.id, archive_id: card.dataset.ident, target: card.dataset.target,
      title: card.dataset.title, sha256: card.dataset.digest, decision, note,
      based_on_revision: revision, saved_at: new Date().toISOString(),
      final_labels: labels, adoption_status: adoption, evidence_locator: locator, labels_consistent: consistent};
    reviews[card.id] = entry;
    cache();
    try {
      if (isServer) {
        if (!serverToken) throw new Error('服务尚未连接，请重试或导出记录');
        const response = await fetch('/api/audit/save', {method: 'POST',
          headers: {'Content-Type': 'application/json', 'X-Review-Token': serverToken},
          body: JSON.stringify({...entry, revision, event_id: crypto.randomUUID()})});
        if (!response.ok) throw new Error('项目目录保存失败，HTTP ' + response.status);
        const state = await response.json();
        merge(state.reviews, state.revision);
        message('已写入项目文件 ' + state.saved_path);
      } else if (directory) {
        const name = await writeFolder();
        message('已写入所选文件夹 ' + directory.name + '/' + name);
      } else {
        message('已保存到 Edge 本机浏览器。要写入文件，请关联本地保存文件夹或导出 JSON。');
      }
    } catch (error) {
      message('浏览器已暂存本条；文件保存失败。' + error.message + '，可导出 JSON 备份。');
    }
    cache();
    refreshForms();
  };
}

byId('connectFolder').onclick = async () => {
  if (!window.showDirectoryPicker) {
    message('此浏览器入口不支持文件夹授权，请导出 JSON 或使用本地服务。'); return;
  }
  try {
    directory = await window.showDirectoryPicker({mode: 'readwrite'});
    const name = await writeFolder();
    cache();
    refreshForms();
    byId('saveMode').textContent = '已关联 ' + directory.name + '。之后每条保存会同时写入 ' + name;
    message('文件夹已关联，已有本机记录已写入。');
  } catch (error) { message('未完成文件夹关联。' + error.message); }
};

byId('importReviews').onchange = async event => {
  try {
    const file = event.target.files[0];
    if (!file) return;
    const stored = JSON.parse(await file.text());
    if (!Array.isArray(stored.reviews)) throw new Error('需要导出的 reviews 数组');
    const count = merge(stored.reviews, stored.revision);
    cache();
    refreshForms();
    message('已导入 ' + count + ' 条匹配原件的意见；旧版材料请复看后重新保存。');
  } catch (error) { message('导入失败。' + error.message); }
};

function exportFile(text, name, type) {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

byId('download').onclick = () => exportFile(JSON.stringify(packet(), null, 2),
  '成员C-人工验收.json', 'application/json');
byId('report').onclick = () => {
  const included = Object.values(reviews).filter(r => r.decision === '验收并纳入主结论' &&
    r.based_on_revision === revision && r.labels_consistent && r.evidence_locator &&
    (r.final_labels || []).some(v => ['positive_appraisal', 'method_use', 'method_extension'].includes(v)))
    .sort((a, b) => Number(byId(b.code).dataset.score) - Number(byId(a.code).dataset.score));
  if (!included.length) { message('尚无本版已验收纳入的关系，请先读原文并保存决定。'); return; }
  const body = included.map(r => '- ' + r.target + '〔' + r.code + '〕 ' + r.note +
    '（' + r.title + '）\n  最终标签 ' + labelText(r.final_labels) + '；证据 ' + r.evidence_locator + '\n  来源 ' + byId(r.code).dataset.url).join('\n\n');
  exportFile('# 已验收主结论\n\n原队列 30 条，追加关系单列。展示按证据与已核实荣誉排序。\n\n' + body,
    '成员C-已验收主结论.md', 'text/markdown');
};

function jump() {
  const card = byId(location.hash.slice(1));
  if (!card || !card.classList.contains('case')) return;
  for (const id of ['target', 'search', 'valueFilter']) byId(id).value = '';
  filter();
  card.open = true;
  card.scrollIntoView();
}

async function initialize() {
  for (const card of cases) {
    setLabels(card, JSON.parse(card.dataset.labels));
    card.querySelector('.adoption').value = card.dataset.adoption;
  }
  restoreCache();
  refreshForms();
  sortCards();
  filter();
  jump();
  if (isServer) {
    byId('connectFolder').hidden = true;
    try {
      const response = await fetch('/api/audit/state');
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const state = await response.json();
      if (state.revision !== revision) throw new Error('页面版本已变化，请刷新');
      serverToken = state.token;
      merge(state.reviews, state.revision);
      cache();
      refreshForms();
      byId('saveMode').textContent = '通过本地服务保存时自动写入 ' + state.saved_path +
        '。浏览器历史意见在重新保存后写入项目。';
    } catch (error) { message('项目保存服务不可用。' + error.message); }
  }
}
byId('search').oninput = filter;
byId('target').onchange = filter;
byId('valueFilter').onchange = filter;
byId('sort').onchange = sortCards;
window.addEventListener('hashchange', jump);
initialize();
