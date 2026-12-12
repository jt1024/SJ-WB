// 字段映射与格式化辅助（分类 / 档位 / 状态 / 用途 / 日期）
const CATEGORY_NAMES = {
  policy_regulation: '政策法规',
  data_report: '数据报告',
  company: '公司',
  product_tech: '产品技术',
  people: '人物',
  opinion: '观点',
  practice: '实践',
  industry: '行业',
  macro_market: '宏观市场',
  other: '其他'
};
const CATEGORY_COLORS = {
  policy_regulation: '#7c3aed',
  data_report: '#0ea5e9',
  company: '#f59e0b',
  product_tech: '#4f46e5',
  people: '#ec4899',
  opinion: '#ef4444',
  practice: '#10b981',
  industry: '#14b8a6',
  macro_market: '#6366f1',
  other: '#64748b'
};
const USAGE_NAMES = { '': '', todo: '待办', reference: '参考', outdated: '过时', doubt: '存疑' };
// 后端 read_state 完整枚举：unread/reading/done/dropped/expired
const STATE_NAMES = { unread: '待读', reading: '在读', done: '已读', dropped: '已丢弃', expired: '已过期' };
const TIER_NAMES = { A: 'A 级', B: 'B 级', C: 'C 级' };

function catName(code) { return CATEGORY_NAMES[code] || (code || 'other'); }
function catColor(code) { return CATEGORY_COLORS[code] || CATEGORY_COLORS.other; }
function usageName(tag) { return USAGE_NAMES[tag || ''] || ''; }
function stateName(s) { return STATE_NAMES[s] || '待读'; }
function tierName(t) { return TIER_NAMES[t] || (t || 'C') + ' 级'; }

// 兼容 ISO 与 'YYYY-MM-DD HH:MM:SS'，截到分钟
function fmtDate(s) {
  if (!s) return '';
  return String(s).replace('T', ' ').slice(0, 16);
}

// 把后端 articles 行预处理为页面可直接绑定的展示字段
function decorate(a) {
  if (!a) return a;
  a._url = a.raw_url || a.canonical_url || '';
  a._color = catColor(a.category_code);
  a._cat = catName(a.category_code);
  a._state = stateName(a.read_state);
  a._tier = tierName(a.source_tier);
  a._usage = usageName(a.usage_tag);
  a._pub = fmtDate(a.original_published_at);
  a._col = fmtDate(a.collected_at);
  a._summary = (a.summary || a.one_line_verdict || '').slice(0, 60);
  let tags = a.tags;
  if (typeof tags === 'string') { try { tags = JSON.parse(tags || '[]'); } catch (e) { tags = []; } }
  a._tags = tags || [];
  return a;
}

module.exports = {
  CATEGORY_NAMES, CATEGORY_COLORS, USAGE_NAMES, STATE_NAMES, TIER_NAMES,
  catName, catColor, usageName, stateName, tierName, fmtDate, decorate
};
