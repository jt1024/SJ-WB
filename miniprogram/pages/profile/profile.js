const req = require('../../utils/request.js');

Page({
  data: {
    loggedIn: false,
    username: '',
    role: '',
    loading: false,
    err: '',
    username_i: '',
    password_i: ''
  },

  onShow() {
    if (req.getSession()) {
      this.setData({ loggedIn: true });
      this.loadMe();
    } else {
      this.setData({ loggedIn: false, username: '', role: '' });
    }
  },

  async loadMe() {
    try {
      const me = await req.get('/me');
      this.setData({ username: me.username, role: me.role });
    } catch (e) { /* 忽略，保持已登录态 */ }
  },

  onUser(e) { this.setData({ username_i: e.detail.value }); },
  onPwd(e) { this.setData({ password_i: e.detail.value }); },

  async doLogin() {
    const username = (this.data.username_i || '').trim();
    const password = this.data.password_i || '';
    if (!username || !password) {
      this.setData({ err: '请输入用户名和密码' });
      return;
    }
    this.setData({ loading: true, err: '' });
    try {
      await req.post('/auth/login', { username, password });
      this.setData({ loggedIn: true, username_i: '', password_i: '' });
      wx.reLaunch({ url: '/pages/index/index' });
    } catch (e) {
      this.setData({ err: e.message || '登录失败' });
    } finally {
      this.setData({ loading: false });
    }
  },

  async doLogout() {
    try { await req.post('/auth/logout', {}); } catch (e) {}
    req.setSession('');
    this.setData({ loggedIn: false, username: '', role: '' });
    wx.reLaunch({ url: '/pages/index/index' });
  }
});
