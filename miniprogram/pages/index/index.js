const req = require('../../utils/request.js');
const fmt = require('../../utils/format.js');

Page({
  data: {
    loading: true,
    error: '',
    list: [],
    unread: 0,
    total: 0
  },

  onShow() {
    if (!req.getSession()) {
      wx.reLaunch({ url: '/pages/profile/profile' });
      return;
    }
    this.load();
  },

  onPullDownRefresh() {
    this.load(() => wx.stopPullDownRefresh());
  },

  async load(done) {
    this.setData({ loading: true, error: '' });
    try {
      const raw = await req.get('/articles?limit=100');
      const list = (raw || []).map((a) => fmt.decorate(a));
      const unread = list.filter((a) => a.read_state === 'unread').length;
      this.setData({ list, total: list.length, unread, loading: false });
    } catch (e) {
      this.setData({ error: e.message || '加载失败', loading: false });
    } finally {
      if (done) done();
    }
  },

  goAdd() { wx.navigateTo({ url: '/pages/add/add' }); },
  goProfile() { wx.navigateTo({ url: '/pages/profile/profile' }); },

  onShareAppMessage() {
    return { title: '资讯库 · 一键收录，AI 帮你提炼', path: '/pages/index/index' };
  },

  openDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: '/pages/detail/detail?id=' + id });
  },

  retry() { this.load(); }
});
