const req = require('../../utils/request.js');
const fmt = require('../../utils/format.js');

Page({
  data: {
    id: 0,
    loading: true,
    error: '',
    a: null,
    states: [
      { v: 'unread', t: '待读' },
      { v: 'reading', t: '在读' },
      { v: 'done', t: '已读' }
    ],
    usages: [
      { v: '', t: '无' },
      { v: 'todo', t: '待办' },
      { v: 'reference', t: '参考' },
      { v: 'outdated', t: '过时' },
      { v: 'doubt', t: '存疑' }
    ]
  },

  onLoad(opt) {
    this.setData({ id: Number(opt.id) || 0 });
    this.load();
  },

  async load() {
    this.setData({ loading: true, error: '' });
    try {
      const a = fmt.decorate(await req.get('/articles/' + this.data.id));
      this.setData({ a, loading: false });
    } catch (e) {
      this.setData({ error: e.message || '加载失败', loading: false });
    }
  },

  openOrigin() {
    const url = this.data.a && (this.data.a.raw_url || this.data.a.canonical_url);
    if (!url) return;
    wx.setClipboardData({ data: url });
    wx.showToast({ title: '原文链接已复制', icon: 'none' });
  },

  onShareAppMessage() {
    const a = this.data.a;
    return {
      title: (a && a.title) || '资讯库',
      path: '/pages/detail/detail?id=' + this.data.id
    };
  },

  // 阅读状态：待读→triage queue、在读→triage now、已读→POST /done（后端置 read_state='done'）
  async setReadState(e) {
    const v = e.currentTarget.dataset.v;
    try {
      if (v === 'done') {
        await req.post('/articles/' + this.data.id + '/done', {});
      } else {
        await req.post('/articles/' + this.data.id + '/triage',
          { decision: v === 'reading' ? 'now' : 'queue' });
      }
      this.setData({ 'a.read_state': v, 'a._state': fmt.stateName(v) });
      wx.showToast({ title: '已更新', icon: 'none' });
    } catch (err) {
      wx.showToast({ title: err.message || '操作失败', icon: 'none' });
    }
  },

  async toggleUsage(e) {
    const tag = e.currentTarget.dataset.tag;
    const cur = this.data.a.usage_tag === tag ? '' : tag;
    try {
      await req.post('/articles/' + this.data.id + '/usage', { tag: cur });
      this.setData({ 'a.usage_tag': cur, 'a._usage': fmt.usageName(cur) });
    } catch (err) {
      wx.showToast({ title: err.message || '操作失败', icon: 'none' });
    }
  },

  remove() {
    wx.showModal({
      title: '删除',
      content: '确定删除这条收录？',
      success: async (r) => {
        if (!r.confirm) return;
        try {
          await req.del('/articles/' + this.data.id);
          wx.showToast({ title: '已删除', icon: 'success' });
          setTimeout(() => wx.navigateBack(), 600);
        } catch (err) {
          wx.showToast({ title: err.message || '删除失败', icon: 'none' });
        }
      }
    });
  }
});
