/* CLI Manager — 前端 */
'use strict';

const ROW_H = 44;
const OVERSCAN = 8;

const state = {
  summary: {},
  filtered: [],
  selected: null,
  filters: { q: '', manager: null, group: null, hideSystem: false, onlyOutdated: false, onlyShadowed: false, onlyOffPath: false, importance: 'installed' },
  favorites: new Set(),
  versionsChecked: false,
  checkFailed: false,
  groups: [],
  baseGroups: [],
  expanded: new Set(),
  sort: { key: 'name', dir: 1 },
  job: null,
  jobTimer: null,
  jobs: new Map(),
};

const SORT_KEY = 'cli-manager-sort';

function loadSort() {
  try {
    const raw = localStorage.getItem(SORT_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed.key === 'string' && (parsed.dir === 1 || parsed.dir === -1)) {
      state.sort = { key: parsed.key, dir: parsed.dir };
    }
  } catch (e) { /* 读不到就用默认排序 */ }
}

function saveSort() {
  try { localStorage.setItem(SORT_KEY, JSON.stringify(state.sort)); } catch (e) { /* 存不了就算了 */ }
}

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

/* ---------------- network ---------------- */

async function api(path, options) {
  // the server only answers same-origin requests that carry this marker
  const opts = Object.assign({}, options || {});
  opts.headers = Object.assign({ 'X-CLI-Manager': '1' }, opts.headers || {});
  const res = await fetch(path, opts);
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch (e) { data = { error: text }; }
  if (!res.ok) throw new Error((data && data.error) || ('HTTP ' + res.status));
  return data;
}

function toast(message, kind, action) {
  const node = el('div', 'toast' + (kind ? ' ' + kind : ''));
  node.appendChild(el('span', 'toast-text', message));
  if (action && action.label) {
    const btn = el('button', 'toast-btn', action.label);
    btn.onclick = () => { node.remove(); action.run(); };
    node.appendChild(btn);
  }
  $('toasts').appendChild(node);
  setTimeout(() => {
    node.style.transition = 'opacity .3s';
    node.style.opacity = '0';
    setTimeout(() => node.remove(), 320);
  }, kind === 'err' ? 14000 : 3200);
}

// Every failure says what went wrong, what to do about it, and offers a
// button that tries again.
function failToast(message, advice, retry) {
  let text = message;
  if (advice) text += '\n' + advice;
  toast(text, 'err', retry ? { label: '重试', run: retry } : null);
}

/* ---------------- data ---------------- */

/* Semver-ish comparison, identical to pkgmgr.compare_versions and the
   Swift client's Version enum:
     - a leading "v" is ignored, "+build" metadata is ignored
     - missing numeric segments count as zero, so 1.0 == 1.0.0
     - a release outranks its own prerelease (1.2.0 > 1.2.0-stable)
     - prerelease identifiers follow semver (numeric < alphanumeric)
     - non-numeric segments fall back to text, so r3223 > r3222 */
function parseVersion(text) {
  let value = String(text == null ? '' : text).trim();
  if (value[0] === 'v' || value[0] === 'V') value = value.slice(1);
  const plus = value.indexOf('+');
  if (plus !== -1) value = value.slice(0, plus);
  const dash = value.indexOf('-');
  const coreText = dash === -1 ? value : value.slice(0, dash);
  const pre = dash === -1 ? [] : value.slice(dash + 1).split('.');
  const core = coreText.split('.').map((raw) => {
    const digits = raw.match(/^\d+/);
    return { number: digits ? parseInt(digits[0], 10) : 0, raw: raw };
  });
  return { core: core, pre: pre };
}

// Text comparison like the Finder does it: case- and diacritic-insensitive,
// and numbers inside the text count as numbers ("工具2" < "工具10").
function cmpText(a, b) {
  const x = String(a == null ? '' : a), y = String(b == null ? '' : b);
  const result = x.localeCompare(y, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' });
  return result === 0 ? 0 : (result < 0 ? -1 : 1);
}

function compareVersions(a, b) {
  const left = parseVersion(a), right = parseVersion(b);
  const count = Math.max(left.core.length, right.core.length);
  for (let i = 0; i < count; i++) {
    const x = i < left.core.length ? left.core[i] : { number: 0, raw: '0' };
    const y = i < right.core.length ? right.core[i] : { number: 0, raw: '0' };
    if (x.number !== y.number) return x.number > y.number ? 1 : -1;
    if (x.raw !== y.raw) return x.raw > y.raw ? 1 : -1;
  }
  const leftHasPre = left.pre.length > 0, rightHasPre = right.pre.length > 0;
  if (leftHasPre !== rightHasPre) return leftHasPre ? -1 : 1;
  for (let i = 0; i < Math.max(left.pre.length, right.pre.length); i++) {
    if (i >= left.pre.length) return -1;
    if (i >= right.pre.length) return 1;
    const x = left.pre[i], y = right.pre[i];
    const xn = /^\d+$/.test(x), yn = /^\d+$/.test(y);
    if (xn && yn) {
      const xi = parseInt(x, 10), yi = parseInt(y, 10);
      if (xi !== yi) return xi > yi ? 1 : -1;
    } else if (xn) {
      return -1;
    } else if (yn) {
      return 1;
    } else if (x !== y) {
      return x > y ? 1 : -1;
    }
  }
  return 0;
}

async function toggleFavorite(group) {
  const commands = group.commands || [];
  if (!commands.length) return;
  // The star shows whether *any* command of the package is starred, so
  // un-starring has to clear every one of them — otherwise the star comes
  // straight back.
  const want = !isFavorite(group);
  const names = want
    ? [(commands.find((c) => c.effective) || commands[0]).name]
    : commands.filter((c) => state.favorites.has(c.name)).map((c) => c.name);
  if (!names.length) return;
  try {
    let favorites = new Set(state.favorites);
    for (const name of names) {
      const res = await api('/api/favorites', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name, favorite: want }),
      });
      favorites = new Set(res.favorites || []);
    }
    state.favorites = favorites;
    applyFilters();
    renderFilters();
    renderStats();
    if (state.selected && state.selected.id === group.id) {
      state.selected = group;
      renderDrawer(group);
    }
    toast(want ? (group.name + ' 已收藏') : (group.name + ' 已取消收藏'), 'ok');
  } catch (e) {
    failToast('收藏失败：' + e.message,
              '写收藏文件失败，检查一下磁盘空间和权限。', () => toggleFavorite(group));
  }
}

async function loadState() {
  const data = await api('/api/state');
  state.summary = data.summary || {};
  state.groups = data.groups || [];
  state.favorites = new Set(data.favorites || []);
  state.versionsChecked = !!(state.summary && state.summary.checked);
  applyFilters();
  renderStats();
  renderFilters();
  $('pathCount').textContent = (data.dirs || []).length + ' 个';
  $('scanTime').textContent = data.generated_at
    ? new Date(data.generated_at * 1000).toLocaleTimeString('zh-CN') : '—';
  // keep an open drawer in sync with the refreshed inventory
  if (state.selected) {
    const refreshed = state.groups.find((g) => g.id === state.selected.id);
    if (refreshed) {
      state.selected = refreshed;
      renderDrawer(refreshed);
    } else {
      closeDrawer();
    }
  }
}

/* ---------------- filters ---------------- */

function matchesBase(g, q) {
  const f = state.filters;
  if (f.importance === 'favorite' && !isFavorite(g)) return false;
  if (f.importance === 'used' && !g.used) return false;
  if (f.importance === 'installed' && !g.installed) return false;
  if (f.importance === 'system' && g.installed) return false;
  if (f.manager && g.manager !== f.manager) return false;
  if (f.group && g.group !== f.group) return false;
  if (f.hideSystem && g.manager === 'system') return false;
  if (!q) return true;
  const hay = (g.name + ' ' + (g.description || '') + ' ' + g.manager + ' ' +
    (g.group || '') + ' ' +
    g.commands.map((c) => c.name + ' ' + (c.path || '')).join(' ')).toLowerCase();
  return hay.indexOf(q) !== -1;
}

// The overview tiles are mutually exclusive modes. "all" really means all:
// a package that is installed outside the PATH or whose commands are dead
// links is still the user's package — and it is the one they cannot find
// when they search for it.
function matchesMode(g) {
  const f = state.filters;
  if (f.onlyShadowed) return !!g.shadowed;
  if (f.onlyOffPath) return !!g.off_path;
  if (f.onlyOutdated) return !!g.upgradable;
  return true;
}

function applyFilters() {
  const q = state.filters.q.trim().toLowerCase();
  // packages matching every filter except the tile — the tiles count from this
  // set, so a tile's number is exactly the rows it would show
  state.baseGroups = state.groups.filter((g) => matchesBase(g, q));
  const groups = state.baseGroups.filter(matchesMode);

  const key = state.sort.key, dir = state.sort.dir;
  groups.sort((a, b) => {
    let cmp = 0;
    if (key === 'usage') {
      cmp = (a.used_count || 0) - (b.used_count || 0);
    } else if (key === 'version') {
      // A missing version always sinks — it must not jump to the top when
      // the direction is reversed.
      const aEmpty = !a.version, bEmpty = !b.version;
      if (aEmpty !== bEmpty) return aEmpty ? 1 : -1;
      if (!aEmpty) cmp = compareVersions(a.version, b.version);
    } else if (key === 'manager') {
      cmp = cmpText(a.manager, b.manager);
    } else if (key === 'size') {
      cmp = (a.size || 0) - (b.size || 0);
    } else if (key === 'description') {
      cmp = cmpText(a.description, b.description);
    } else if (key === 'latest') {
      const aEmpty = !a.latest, bEmpty = !b.latest;
      if (aEmpty !== bEmpty) return aEmpty ? 1 : -1;
      if (!aEmpty) cmp = compareVersions(a.latest, b.latest);
    } else if (key === 'path') {
      cmp = cmpText(((a.commands || [])[0] || {}).path, ((b.commands || [])[0] || {}).path);
    } else {
      cmp = cmpText(a.name, b.name);
    }
    if (cmp !== 0) return cmp * dir;
    return cmpText(a.name, b.name) * dir;
  });
  state.filtered = groups;
  renderTable();
  updateSubtitle();
}

// The subtitle has to describe what the table actually shows. The global
// numbers (1369 / 1444) had nothing to do with the rows that are on screen.
function updateSubtitle() {
  const groups = state.filtered || [];
  if (state.checkFailed) {
    $('subtitle').textContent = groups.length + ' 个包 · 版本检查失败，点「可升级」重试';
    return;
  }
  // the commands the visible packages ship — the same number the row
  // chips show, not only the ones that happen to be on the PATH
  const commands = groups.reduce((sum, g) => sum + (g.command_count || 0), 0);
  const upgradable = groups.filter((g) => g.upgradable).length;
  const shadowed = groups.filter((g) => g.shadowed).length;
  const footprint = groups.reduce((sum, g) => sum + (g.size || 0), 0);
  $('subtitle').textContent =
    groups.length + ' 个包 · ' + commands + ' 个命令 · '
    + upgradable + ' 个可升级 · ' + shadowed + ' 个同名被遮挡 · 共 '
    + fmtSize(footprint);
}

function isFavorite(group) {
  return (group.commands || []).some((c) => state.favorites.has(c.name));
}

const IMPORTANCE = [
  { key: 'all', label: '全部' },
  { key: 'favorite', label: '★ 收藏' },
  { key: 'used', label: '🔥 常用' },
  { key: 'installed', label: '📦 我安装的' },
  { key: 'system', label: '🖥 系统自带' },
];



function importanceCounts() {
  // no "all" bucket here: the sidebar renders its own "全部" row, and a
  // second one with the same label looked like a bug
  const counts = { favorite: 0, used: 0, installed: 0, system: 0 };
  for (const g of state.groups) {
    if (isFavorite(g)) counts.favorite++;
    if (g.used) counts.used++;
    if (g.installed) counts.installed++; else counts.system++;
  }
  return counts;
}

function countBy(key) {
  const map = {};
  for (const g of state.groups) {
    map[g[key]] = (map[g[key]] || 0) + 1;
  }
  return map;
}

function renderFilters() {
  const build = (container, counts, current, onPick, labelFn) => {
    container.innerHTML = '';
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const all = el('div', 'fitem' + (current === null ? ' active' : ''));
    all.appendChild(el('span', null, '全部'));
    all.appendChild(el('span', 'fcount', String(state.groups.filter(g => g.effective).length)));
    all.onclick = () => onPick(null);
    container.appendChild(all);
    for (const [name, n] of entries) {
      const item = el('div', 'fitem' + (current === name ? ' active' : ''));
      item.appendChild(el('span', null, labelFn ? labelFn(name) : name));
      item.appendChild(el('span', 'fcount', String(n)));
      item.onclick = () => onPick(name);
      container.appendChild(item);
    }
  };
  build($('importanceFilters'), importanceCounts(), state.filters.importance, (v) => {
    state.filters.importance = v; applyFilters(); renderFilters();
  }, (key) => (IMPORTANCE.find((i) => i.key === key) || {}).label || key);
  build($('managerFilters'), countBy('manager'), state.filters.manager, (v) => {
    state.filters.manager = v; applyFilters(); renderFilters();
  }, managerLabel);
  build($('groupFilters'), countBy('group'), state.filters.group, (v) => {
    state.filters.group = v; applyFilters(); renderFilters();
  });
}

function renderStats() {
  const s = state.summary;
  const box = $('stats');
  box.innerHTML = '';
  const f = state.filters;

  const base = state.baseGroups || [];
  const effective = base.filter((g) => g.effective);
  const upgradable = base.filter((g) => g.upgradable);
  const shadowed = base.filter((g) => g.shadowed);
  const offPath = base.filter((g) => g.off_path);

  const cards = [
    { num: base.length, lbl: '全部', cls: '',
      active: !f.onlyOutdated && !f.onlyShadowed && !f.onlyOffPath,
      hint: '所有条目（含不在 PATH 与同名被遮挡的）',
      act: () => {
        f.onlyOutdated = false; f.onlyShadowed = false; f.onlyOffPath = false;
      } },
    { num: upgradable.length, lbl: '可升级', cls: 'green', active: f.onlyOutdated,
      pending: !state.versionsChecked && !state.checkFailed,
      failed: state.checkFailed,
      hint: state.checkFailed ? '上次检查失败了，点这里重试'
            : (state.versionsChecked ? '只看有新版的包（整包升级）' : '正在检查版本…'),
      act: () => {
        if (!state.versionsChecked || state.checkFailed) { startCheck(); return; }
        f.onlyOutdated = !f.onlyOutdated;
        if (f.onlyOutdated) { f.onlyShadowed = false; f.onlyOffPath = false; }
      } },
    { num: shadowed.length, lbl: '同名被遮挡', cls: 'amber', active: f.onlyShadowed,
      hint: '只看被 PATH 里其它版本遮挡的条目',
      act: () => {
        f.onlyShadowed = !f.onlyShadowed;
        if (f.onlyShadowed) { f.onlyOutdated = false; f.onlyOffPath = false; }
      } },
    { num: offPath.length, lbl: '不在 PATH', cls: 'amber', active: f.onlyOffPath,
      hint: '只看已安装、但不在 PATH 里无法直接调用的条目',
      act: () => {
        f.onlyOffPath = !f.onlyOffPath;
        if (f.onlyOffPath) { f.onlyOutdated = false; f.onlyShadowed = false; }
      } },
    { num: (s.packages && s.packages.brew) || 0, lbl: 'brew 登记包', cls: '',
      hint: 'Homebrew 登记的 formula 数量（含没有出现在 PATH 上的）' },
    { num: (s.packages && s.packages.npm) || 0, lbl: 'npm 登记包', cls: '',
      hint: 'npm 全局安装的包数量' },
    { num: (s.packages && s.packages.pip) || 0, lbl: 'pip 登记包', cls: '',
      hint: 'pip 安装的发行包数量' },
  ];

  for (const c of cards) {
    if (!c.act) {
      const card = el('div', 'stat ' + c.cls);
      if (c.hint) card.title = c.hint;
      card.appendChild(el('div', 'num', String(c.num)));
      card.appendChild(el('div', 'lbl', c.lbl));
      box.appendChild(card);
      continue;
    }
    const card = el('button', 'stat clickable ' + c.cls + (c.active ? ' active' : ''));
    card.title = c.hint;
    if (c.pending) {
      // a real spinner — a frozen "…" looks like a stuck number
      const box = el('div', 'num');
      box.appendChild(el('span', 'spinner'));
      card.appendChild(box);
    } else if (c.failed) {
      card.appendChild(el('div', 'num warn', '重试'));
    } else {
      card.appendChild(el('div', 'num', String(c.num)));
    }
    card.appendChild(el('div', 'lbl', c.lbl));
    card.onclick = () => { c.act(); syncFilterBoxes(); applyFilters(); renderStats(); };
    box.appendChild(card);
  }
}

function syncFilterBoxes() {
  const f = state.filters;
  if ($('onlyOutdated')) $('onlyOutdated').checked = f.onlyOutdated;
  if ($('onlyShadowed')) $('onlyShadowed').checked = f.onlyShadowed;
  if ($('onlyOffPath')) $('onlyOffPath').checked = f.onlyOffPath;
}

function managerLabel(m) {
  return { brew: 'Homebrew', npm: 'npm', pip: 'pip', uv: 'uv', manual: '手工',
           cargo: 'Cargo (Rust)', go: 'Go', gem: 'Ruby Gem',
           system: '系统', backup: '备份文件' }[m] || m;
}

/* ---------- table ---------- */

function renderTable() {
  const body = $('tbody'), rows = $('rows');
  const groups = state.filtered;
  const q = state.filters.q.trim().toLowerCase();

  const items = [];
  for (const group of groups) {
    items.push({ group: group, command: null });
    const matched = q && group.commands.some((c) =>
      c.name.toLowerCase().indexOf(q) !== -1 ||
      (c.path || '').toLowerCase().indexOf(q) !== -1);
    if (state.expanded.has(group.id) || matched) {
      for (const command of group.commands) {
        items.push({ group: group, command: command });
      }
    }
  }

  const total = items.length;
  const commands = groups.reduce((sum, g) => sum + (g.command_count || 0), 0);
  $('count').innerHTML = '匹配 <b>' + groups.length + '</b> / ' + state.groups.length +
    ' 个包 · ' + commands + ' 个命令';
  $('empty').hidden = total !== 0;

  rows.style.height = (total * ROW_H) + 'px';
  const scrollTop = body.scrollTop;
  const viewH = body.clientHeight || 600;
  const start = Math.max(0, Math.floor(scrollTop / ROW_H) - OVERSCAN);
  const end = Math.min(total, Math.ceil((scrollTop + viewH) / ROW_H) + OVERSCAN);

  const frag = document.createDocumentFragment();
  for (let i = start; i < end; i++) {
    frag.appendChild(buildRow(items[i], i));
  }
  rows.innerHTML = '';
  rows.appendChild(frag);
}

function buildRow(item, index) {
  const group = item.group, command = item.command;
  const row = el('div', 'row' + (state.selected === group ? ' sel' : ''));
  row.style.top = (index * ROW_H) + 'px';

  const name = el('div', 'col cname');
  if (command) {
    name.appendChild(el('span', 'child-dot', '•'));
    name.appendChild(el('span', 'child-name', command.name));
    if (command.shadowed) {
      const badge = el('span', 'badge', '遮挡');
      name.appendChild(badge);
    }
    if (command.off_path) {
      const badge = el('span', 'badge off', '不在 PATH');
      name.appendChild(badge);
    }
    if (command.broken) {
      name.appendChild(el('span', 'badge', '损坏'));
    }
  } else {
    const star = el('button', 'star' + (isFavorite(group) ? ' on' : ''), '★');
    star.title = isFavorite(group) ? '取消收藏' : '收藏 ' + group.name;
    star.setAttribute('aria-label', star.title);
    star.onclick = (e) => { e.stopPropagation(); toggleFavorite(group); };
    name.appendChild(star);
    name.appendChild(document.createTextNode(group.name));
    if (group.broken) {
      const badge = el('span', 'badge', '损坏');
      badge.title = '这个包提供的命令都是失效的链接，无法运行';
      name.appendChild(badge);
    }
    if (group.present === false) {
      const badge = el('span', 'badge', '幽灵包');
      badge.title = '包管理器已经不认识这个包了，只剩下残留的文件';
      name.appendChild(badge);
    }
    if (group.command_count > 1) {
      const chip = el('button', 'cmdchip', '› ' + group.command_count + ' 个命令');
      chip.title = '展开这个包提供的命令（' + (group.effective_count || 0) + ' 个在 PATH 上可用）';
      chip.onclick = (e) => {
        e.stopPropagation();
        if (state.expanded.has(group.id)) state.expanded.delete(group.id);
        else state.expanded.add(group.id);
        renderTable();
      };
      name.appendChild(chip);
    }
  }
  row.appendChild(name);

  const desc = el('div', 'col cdesc', group.description || '');
  desc.title = group.description || '';
  row.appendChild(desc);

  row.appendChild(el('div', 'col cver', group.version || '—'));

  const latest = el('div', 'col clatest ' + (group.upgradable ? 'up' : 'same'),
                    latestText(group));
  row.appendChild(latest);

  const sizeBytes = command ? (command.size || 0) : (group.size || 0);
  const sizeCell = el('div', 'col csize', fmtSize(sizeBytes));
  sizeCell.title = command
    ? ('该命令文件占用 ' + fmtSize(sizeBytes) + '（排序仍按整包算）')
    : ('这个包提供的命令文件合计占用 ' + fmtSize(sizeBytes));
  row.appendChild(sizeCell);

  const used = el('div', 'col cused' + (group.used_count > 0 ? '' : ' dim'),
                   group.used_count > 0 ? '🔥' + group.used_count : '—');
  row.appendChild(used);

  row.appendChild(el('div', 'col cmgr', managerLabel(group.manager)));

  const path = el('div', 'col cpath', command ? command.path
                                              : (group.commands[0] || {}).path || '');
  path.title = path.textContent;
  row.appendChild(path);

  const act = el('div', 'col cact');
  if (!command && canUpgrade(group)) {
    const up = el('button', 'icon-btn up', '↑');
    up.title = '升级 ' + group.name + '（整包升级）';
    up.setAttribute('aria-label', up.title);
    up.onclick = (e) => { e.stopPropagation(); startUpdate(group); };
    act.appendChild(up);
  }
  row.appendChild(act);

  row.onclick = () => openDrawer(group);
  return row;
}

/* ---------------- drawer ---------------- */

// A formula can be newer than the registry's "stable" build — openssl@3
// ships 3.6.3 while brew's stable is 3.5.9 — so an older "latest" is
// hidden instead of being shown like a downgrade.
function latestText(group) {
  if (!group.latest) return '—';
  if (group.version && compareVersions(group.version, group.latest) > 0) return '—';
  return group.latest;
}

function fmtSize(bytes) {
  if (!bytes) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  let n = bytes, i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return n.toFixed(i === 0 ? 0 : 1) + ' ' + units[i];
}

function canUpgrade(group) {
  // a package whose commands are all dead links cannot be upgraded — there
  // is nothing that could be run afterwards
  return !!group.upgradable && !group.broken;
}

function canUninstall(group) {
  return !!group.package;
}

function openDrawer(group) {
  state.selected = group;
  renderDrawer(group);
  $('drawer').classList.add('open');
  $('drawer').setAttribute('aria-hidden', 'false');
  $('drawer').removeAttribute('inert');
  $('scrim').hidden = false;
  renderTable();
}

function renderDrawer(group) {
  const box = $('drawerInner');
  box.innerHTML = '';

  const head = el('div', 'd-head');
  const left = el('div');
  left.appendChild(el('div', 'd-title', group.name));
  left.appendChild(el('div', 'd-sub'));
  left.lastChild.textContent = managerLabel(group.manager) +
    (group.package && group.package !== group.name ? ' · ' + group.package : '');
  if (group.description) {
    left.appendChild(el('div', 'd-desc', group.description));
  }
  head.appendChild(left);
  const close = el('button', 'd-close', '×');
  close.onclick = closeDrawer;
  head.appendChild(close);
  box.appendChild(head);

  if (group.upgradable) {
    const banner = el('div', 'up-banner');
    banner.appendChild(el('span', null, '可升级到'));
    banner.appendChild(el('span', 'ver', group.latest));
    box.appendChild(banner);
  }

  const dl = el('dl', 'd-grid');
  const addRow = (k, v, plain) => {
    dl.appendChild(el('dt', null, k));
    const dd = el('dd', plain ? 'plain' : null);
    dd.textContent = v === undefined || v === null || v === '' ? '—' : String(v);
    dl.appendChild(dd);
  };
  addRow('当前版本', group.version || '未知');
  addRow('最新版本', group.latest ? latestText(group) : '未检查');
  addRow('来源', managerLabel(group.manager));
  addRow('提供命令', (group.command_count || 0) + ' 个（'
    + (group.effective_count || 0) + ' 个在 PATH 上可用）');
  addRow('占用空间', fmtSize(group.size));
  addRow('使用次数', group.used_count > 0
    ? group.used_count + ' 次（来自 shell 历史）' : '从未在历史里出现过');
  addRow('状态', group.broken ? '命令链接失效'
    : (group.shadowed ? '被遮挡' : (group.off_path ? '不在 PATH' : '生效中')));
  box.appendChild(dl);

  const primaryPath = (group.commands && group.commands[0]) ? group.commands[0].path : '';

  const actions = el('div', 'd-section');
  actions.appendChild(el('h4', null, '操作'));
  const bar = el('div', 'd-actions');

  const star = el('button', 'btn btn-sm', isFavorite(group) ? '取消收藏' : '收藏');
  star.onclick = () => toggleFavorite(group);
  bar.appendChild(star);

  const outBox = el('div', 'd-out', '（点击「探测版本」运行 ' + group.name + ' --version）');

  if (group.off_path && !group.broken) {
    const link = el('button', 'btn btn-sm', group.linked ? '已建快捷方式' : '让它可用');
    link.title = '在 ~/.local/bin 建一个快捷方式，之后就能直接敲 ' + (group.name || primaryPath);
    link.onclick = async () => {
      link.disabled = true;
      link.textContent = '处理中…';
      try {
        const res = await api('/api/link-on-path', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: primaryPath }),
        });
        toast(res.created ? (group.name + ' 已可用，现在可以直接敲 ' + res.name)
                          : '快捷方式已经存在', 'ok');
        await loadState();
        if (state.selected) renderDrawer(state.selected);
      } catch (e) {
        failToast('创建快捷方式失败：' + e.message,
                  '原因见上面；改完可以再点一次。', () => link.onclick());
        link.disabled = false;
        link.textContent = group.linked ? '已建快捷方式' : '让它可用';
      }
    };
    bar.appendChild(link);
  }

  if (group.broken) {
    const brokenPath = (group.commands || []).find((c) => c.broken);
    const rm = el('button', 'btn btn-sm btn-danger', '删除失效链接');
    rm.title = '删掉这个失效的符号链接，它指向的东西不会被动';
    rm.onclick = async () => {
      if (!confirm('删除这个失效的链接？\n' + (brokenPath ? brokenPath.path : ''))) return;
      rm.disabled = true;
      try {
        await api('/api/remove-broken', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: brokenPath ? brokenPath.path : '' }),
        });
        toast('已删除失效链接', 'ok');
        await loadState();
        if (state.selected) renderDrawer(state.selected);
      } catch (e) {
        failToast('删除失败：' + e.message,
                  '只有失效的符号链接才能这样清理；普通文件请自己决定。');
        rm.disabled = false;
      }
    };
    bar.appendChild(rm);
  }

  const detect = el('button', 'btn btn-sm', '探测版本');
  detect.onclick = async () => {
    if (!primaryPath) return;
    detect.disabled = true; detect.textContent = '探测中…';
    try {
      const payload = await api('/api/version?path=' + encodeURIComponent(primaryPath));
      toast(payload.version ? (group.name + ' → ' + payload.version) : (group.name + ' 未返回版本号'),
            payload.version ? 'ok' : null);
      if (payload.version) {
        outBox.textContent = payload.version;
        renderTable();
      }
    } catch (e) {
      failToast('探测失败：' + e.message, '这个二进制可能不接受 --version。');
    }
    detect.disabled = false; detect.textContent = '探测版本';
  };
  bar.appendChild(detect);

  if (canUpgrade(group)) {
    const up = el('button', 'btn btn-sm btn-primary', '升级整包');
    up.onclick = () => startUpdate(group);
    bar.appendChild(up);
  }

  if (canUninstall(group)) {
    const un = el('button', 'btn btn-sm btn-danger', '卸载 ' + (group.package || group.name));
    un.onclick = () => {
      const target = group.package || group.name;
      if (!confirm('确定卸载 ' + target + ' ?\n这会从本机移除该包及其提供的所有命令。')) return;
      startJob('uninstall', { manager: group.manager, package: group.package, name: group.name },
               '卸载 ' + target);
    };
    bar.appendChild(un);
  }

  const copy = el('button', 'btn btn-sm', '复制路径');
  copy.onclick = async () => {
    if (!primaryPath) return;
    try { await navigator.clipboard.writeText(primaryPath); toast('路径已复制', 'ok'); }
    catch (e) {
      failToast('复制失败：' + e.message,
                '浏览器拒绝了剪贴板访问，可以手动从「路径」列复制。');
    }
  };
  bar.appendChild(copy);

  const reveal = el('button', 'btn btn-sm', '在访达中显示');
  reveal.onclick = async () => {
    if (!primaryPath) return;
    try {
      const res = await api('/api/reveal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: primaryPath }),
      });
      if (!res.ok) throw new Error(res.error || '未知错误');
      toast('已在访达中显示', 'ok');
    } catch (e) {
      failToast('无法在访达中显示：' + e.message,
                '文件可能已经不在原来的位置了，重新扫描一次看看新路径。', doRescan);
    }
  };
  bar.appendChild(reveal);

  actions.appendChild(bar);
  box.appendChild(actions);

  const outSection = el('div', 'd-section');
  outSection.appendChild(el('h4', null, '版本输出'));
  outSection.appendChild(outBox);
  box.appendChild(outSection);

  const cmdSection = el('div', 'd-section');
  cmdSection.appendChild(el('h4', null, '包内命令（' + (group.command_count || 0) + '）'));
  const list = el('div', 'd-list');
  for (const command of group.commands || []) {
    const row = el('div', 'd-listrow');
    row.appendChild(el('span', 'n', command.name));
    if (command.usage > 0) {
      row.appendChild(el('span', 'flame', '🔥' + command.usage));
    }
    row.appendChild(el('span', 'p', command.path));
    list.appendChild(row);
  }
  cmdSection.appendChild(list);
  box.appendChild(cmdSection);
}

function closeDrawer() {
  $('drawer').classList.remove('open');
  $('drawer').setAttribute('aria-hidden', 'true');
  $('drawer').setAttribute('inert', '');
  $('scrim').hidden = true;
  state.selected = null;
  // drop the buttons so they leave the tab order and the aria-hidden subtree
  $('drawerInner').innerHTML = '';
  renderTable();
}

/* ---------------- jobs ---------------- */

function startUpdate(group) {
  const payload = { manager: group.manager, package: group.package, name: group.name };
  startJob('update', payload, '升级 ' + (group.package || group.name));
}

async function startJob(kind, payload, title) {
  try {
    const res = await api('/api/' + kind, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    showJob(res.job_id, title);
  } catch (e) {
    failToast('无法启动任务：' + e.message,
              '后端可能没在运行或连接断开了，稍后重试。',
              () => startJob(kind, payload, title));
  }
}

function showJob(jobId, title) {
  state.jobs.set(jobId, { title: title || '任务', log: [], status: 'running', progress: 0, progress_total: 0 });
  state.job = jobId;
  $('jobpanel').hidden = false;
  $('jobTitle').textContent = title || '任务';
  $('jobLog').textContent = '';
  $('jobBar').style.width = '0%';
  if (!state.jobTimer) state.jobTimer = setInterval(pollJob, 700);
  pollJob();
}

// Several jobs can run at the same time (an upgrade while a version check
// is still going on). Every one of them is tracked, so no completion notice
// and no refresh is ever lost.
async function pollJob() {
  const ids = Array.from(state.jobs.keys());
  if (!ids.length) {
    if (state.jobTimer) { clearInterval(state.jobTimer); state.jobTimer = null; }
    state.job = null;
    $('jobpanel').hidden = true;
    return;
  }
  for (const id of ids) {
    let job;
    try {
      job = await api('/api/jobs/' + id);
    } catch (e) {
      // the job id disappears when the backend restarts — stop tracking it,
      // otherwise it polls a dead id forever and the panel never goes away
      const lost = state.jobs.get(id);
      state.jobs.delete(id);
      if (lost) toast((lost.title || '任务') + ' 状态丢失（后端可能已重启）', 'err');
      continue;
    }
    const info = state.jobs.get(id);
    if (!info) continue;
    info.log = job.log || [];
    info.status = job.status;
    info.progress = job.progress || 0;
    info.progress_total = job.progress_total || 0;
    if (job.status === 'done' || job.status === 'failed') {
      state.jobs.delete(id);
      if (job.status === 'done') {
        toast(job.title + ' 完成', 'ok');
        loadState();
      } else {
        failToast(job.title + ' 失败：' + (job.error || '未知错误'),
                  job.kind === 'check'
                    ? '这通常是网络问题（GitHub / npm 查不到），网络恢复后点重试。'
                    : '可以稍后重试；详细信息在任务日志里。',
                  job.kind === 'check' ? startCheck
                    : (job.kind === 'detect' ? startDetect : null));
        // a failed version check must not leave the tile spinning forever
        if (job.kind === 'check') {
          state.checkFailed = true;
          renderStats();
          updateSubtitle();
        }
      }
    }
  }
  // the panel shows the most recent job that is still running
  if (state.job && !state.jobs.has(state.job)) {
    const rest = Array.from(state.jobs.keys());
    state.job = rest.length ? rest[rest.length - 1] : null;
  }
  renderJobPanel();
  if (!state.jobs.size) {
    if (state.jobTimer) { clearInterval(state.jobTimer); state.jobTimer = null; }
    state.job = null;
    $('jobpanel').hidden = true;
  }
}

function renderJobPanel() {
  const info = state.job ? state.jobs.get(state.job) : null;
  if (!info) { $('jobpanel').hidden = true; return; }
  $('jobTitle').textContent = info.title;
  const log = $('jobLog');
  if (info.log.length !== log.childElementCount) {
    log.innerHTML = '';
    for (const line of info.log) log.appendChild(el('span', null, line + '\n'));
    log.scrollTop = log.scrollHeight;
  }
  if (info.progress_total) {
    $('jobBar').style.width = Math.round((info.progress / info.progress_total) * 100) + '%';
  } else if (info.status === 'running') {
    $('jobBar').style.width = '100%';
  }
}

/* ---------------- wiring ---------------- */

$('search').addEventListener('input', (e) => {
  state.filters.q = e.target.value;
  applyFilters();
});
$('hideSystem').addEventListener('change', (e) => { state.filters.hideSystem = e.target.checked; applyFilters(); });
$('onlyOutdated').addEventListener('change', (e) => {
  state.filters.onlyOutdated = e.target.checked;
  if (e.target.checked) {
    state.filters.onlyShadowed = false;
    state.filters.onlyOffPath = false;
  }
  syncFilterBoxes();
  applyFilters();
});
$('onlyShadowed').addEventListener('change', (e) => {
  state.filters.onlyShadowed = e.target.checked;
  if (e.target.checked) {
    state.filters.onlyOutdated = false;
    state.filters.onlyOffPath = false;
  }
  syncFilterBoxes();
  applyFilters();
});
$('onlyOffPath').addEventListener('change', (e) => {
  state.filters.onlyOffPath = e.target.checked;
  if (e.target.checked) {
    state.filters.onlyOutdated = false;
    state.filters.onlyShadowed = false;
  }
  syncFilterBoxes();
  applyFilters();
});
$('scrim').addEventListener('click', closeDrawer);
$('jobClose').addEventListener('click', () => {
  // closing the panel must also stop the poller
  if (state.jobTimer) { clearInterval(state.jobTimer); state.jobTimer = null; }
  state.job = null;
  state.jobs.clear();
  $('jobpanel').hidden = true;
});

$('sortControls').addEventListener('click', (e) => {
  const btn = e.target.closest('.sort-btn');
  if (!btn) return;
  const key = btn.dataset.sort;
  if (state.sort.key === key) state.sort.dir *= -1;
  else { state.sort.key = key; state.sort.dir = 1; }
  saveSort();
  syncSortUI();
  applyFilters();
});

// clicking a column header sorts by it, like the Finder
$('thead').addEventListener('click', (e) => {
  const btn = e.target.closest('.col-sort');
  if (!btn) return;
  const key = btn.dataset.sort;
  if (state.sort.key === key) state.sort.dir *= -1;
  else { state.sort.key = key; state.sort.dir = 1; }
  saveSort();
  syncSortUI();
  applyFilters();
});

function syncSortUI() {
  const arrow = state.sort.dir > 0 ? ' ↑' : ' ↓';
  document.querySelectorAll('#thead .col-sort').forEach((b) => {
    const active = b.dataset.sort === state.sort.key;
    b.classList.toggle('active', active);
    b.textContent = b.dataset.label + (active ? arrow : '');
  });
  document.querySelectorAll('.sort-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.sort === state.sort.key);
  });
}

let scrollFrame = 0;
$('tbody').addEventListener('scroll', () => {
  if (scrollFrame) return;
  scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; renderTable(); });
});
window.addEventListener('resize', () => renderTable());
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeDrawer();
  if (e.key === '/' && document.activeElement !== $('search')) {
    e.preventDefault(); $('search').focus();
  }
});

async function doRescan() {
  const btn = $('rescanBtn');
  btn.disabled = true; btn.textContent = '扫描中…';
  try {
    await api('/api/rescan', { method: 'POST' });
    await loadState();
    toast('扫描完成', 'ok');
  } catch (e) {
    failToast('扫描失败：' + e.message,
              '扫描要读各个包管理器的元数据，失败多半是权限或后端没响应。', doRescan);
  }
  btn.disabled = false; btn.textContent = '重新扫描';
}

$('rescanBtn').addEventListener('click', doRescan);

async function startCheck() {
  const btn = $('checkBtn');
  btn.disabled = true; btn.textContent = '检查中…';
  try {
    const res = await api('/api/check-updates', { method: 'POST' });
    showJob(res.job_id, '检查可升级项');
  } catch (e) {
    failToast('版本检查失败：' + e.message,
              '这通常是网络问题（GitHub / npm 查不到），网络恢复后点重试。', startCheck);
  }
  btn.disabled = false; btn.textContent = '检查更新';
}

$('checkBtn').addEventListener('click', startCheck);

async function startDetect() {
  const btn = $('detectBtn');
  btn.disabled = true; btn.textContent = '探测中…';
  try {
    const res = await api('/api/detect-versions', { method: 'POST' });
    showJob(res.job_id, '探测缺失版本');
  } catch (e) {
    failToast('探测缺失版本失败：' + e.message, '稍后重试，或先检查网络。', startDetect);
  }
  btn.disabled = false; btn.textContent = '探测缺失版本';
}

$('detectBtn').addEventListener('click', startDetect);

async function checkNet() {
  try {
    const res = await api('/api/proxy');
    const chip = $('netChip');
    if (res.ok) { chip.className = 'chip ok'; $('netText').textContent = '网络直连已就绪'; }
    else { chip.className = 'chip bad'; $('netText').textContent = '网络不可用'; }
  } catch (e) {
    $('netChip').className = 'chip bad';
    $('netText').textContent = '网络不可用';
  }
}

(async function init() {
  try {
    loadSort();
    await loadState();
    syncSortUI();
    checkNet();
  } catch (e) {
    failToast('载入失败：' + e.message,
              '后端可能还没起来或已经断开，刷新页面重试。', () => location.reload());
  }
})();
