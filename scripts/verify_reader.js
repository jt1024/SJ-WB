/**
 * 文章库离线验证：抽出页面里的 DATA 与筛选逻辑，用 Node 直接跑，
 * 验证渲染数量、关键词搜索、年份/主题/形态筛选是否正确。
 */
const fs = require('fs');
const path = require('path');

function load(file) {
  const html = fs.readFileSync(file, 'utf8');
  const m = html.match(/const DATA = (\[.*?\]);/s);
  if (!m) throw new Error('DATA 未找到: ' + file);
  return { html, data: JSON.parse(m[1]) };
}

function makeFilter(data) {
  return function filter({ kw = '', fy = '', fg = '', fp = '' }) {
    const k = kw.trim().toLowerCase();
    return data.filter(a => {
      if (fy && !(a.d || '').startsWith(fy)) return false;
      if (fg && a.g !== fg) return false;
      if (fp && a.p !== fp) return false;
      if (k && !(a.t + ' ' + a.b).toLowerCase().includes(k)) return false;
      return true;
    });
  };
}

function check(file, expect) {
  const { html, data } = load(file);
  const filter = makeFilter(data);
  const years = [...new Set(data.map(a => (a.d || '').slice(0, 4)))].sort().reverse();
  const themes = [...new Set(data.map(a => a.g))];
  const types = [...new Set(data.map(a => a.p))];
  const out = {
    file: path.basename(file),
    sizeMB: +(fs.statSync(file).size / 1024 / 1024).toFixed(1),
    total: data.length,
    bodyEmpty: data.filter(a => !a.b || a.b.length < 100).length,
    hasTitle: data.filter(a => a.t && a.t.length > 2).length,
    hasUrl: data.filter(a => /^https?:\/\//.test(a.u || '')).length,
    placeholdersLeft: (html.match(/__[A-Z_]+__/g) || []),
    years: years.length, themes: themes.length, types: types.length,
  };
  // 筛选功能验证
  const y = years[0];
  const t0 = themes[0];
  out.filterByYear = filter({ fy: y }).length;
  out.filterByTheme = filter({ fg: t0 }).length;
  out.filterByType = filter({ fp: types[0] }).length;
  const kw = data[0].t.slice(0, 4);
  out.filterByKeyword = filter({ kw }).length;
  out.keywordFound = filter({ kw }).length > 0;
  out.comboFilter = filter({ fy: y, fg: t0 }).length;
  if (expect) {
    out.expectTotal = expect;
    out.totalMatch = data.length === expect;
  }
  return out;
}

const files = process.argv.slice(2);
const expects = { '刀姐doris文章库.html': 366, '汤臣杰逊文章库.html': 98 };
for (const f of files) {
  const r = check(f, expects[path.basename(f)]);
  console.log(JSON.stringify(r, null, 1));
  console.log('---');
}
