const req = require('../../utils/request.js');

Page({
  data: { url: '', submitting: false, msg: '', msgType: '' },

  onInput(e) { this.setData({ url: e.detail.value }); },

  onShow() {
    // 剪贴板自动识别：刚在微信里复制了文章链接，打开本页直接填入
    if (this.data.url) return;
    wx.getClipboardData({
      success: (r) => {
        const t = (r.data || '').trim();
        if (/^https?:\/\/\S+$/i.test(t) && t.length < 2000) {
          this.setData({ url: t });
          wx.showToast({ title: '已填入剪贴板链接', icon: 'none' });
        }
      }
    });
  },

  paste() {
    wx.getClipboardData({
      success: (r) => { if (r.data) this.setData({ url: r.data, msg: '', msgType: '' }); }
    });
  },

  async submit() {
    const url = (this.data.url || '').trim();
    if (!url) { this.setData({ msg: '请粘贴或输入链接', msgType: 'err' }); return; }
    if (!/^https?:\/\//.test(url)) {
      this.setData({ msg: '链接格式不正确（需以 http(s):// 开头）', msgType: 'err' });
      return;
    }
    this.setData({ submitting: true, msg: '', msgType: '' });
    try {
      const res = await req.post('/articles', { url });
      if (res && res.error) {
        this.setData({ msg: res.error, msgType: 'err' });
      } else if (res && res.duplicate) {
        this.setData({ msg: '该链接已收录', msgType: 'warn' });
      } else {
        wx.showToast({ title: '收录成功', icon: 'success' });
        setTimeout(() => wx.navigateBack(), 700);
        return;
      }
    } catch (e) {
      this.setData({ msg: e.message || '收录失败', msgType: 'err' });
    } finally {
      this.setData({ submitting: false });
    }
  }
});
