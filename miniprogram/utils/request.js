// 网络请求封装：统一 cookie 会话管理 + 错误处理。
// 后端用签名 Cookie（sjwb_session）鉴权，小程序无 cookie jar，故登录后手动提取并回传。
const { BASE_URL, API_PREFIX } = require('../config.js');

const SESSION_KEY = 'sjwb_session';

function getSession() {
  try { return wx.getStorageSync(SESSION_KEY) || ''; } catch (e) { return ''; }
}
function setSession(token) {
  try {
    if (token) wx.setStorageSync(SESSION_KEY, token);
    else wx.removeStorageSync(SESSION_KEY);
  } catch (e) {}
}

// 从响应头里提取 sjwb_session 的 cookie 值（兼容大小写、多段写法）
function extractSession(headers) {
  if (!headers) return '';
  const raw = headers['Set-Cookie'] || headers['set-cookie'] || '';
  const m = raw.match(/sjwb_session=([^;,\s]+)/);
  return m ? m[1] : '';
}

function request(path, method, data) {
  return new Promise((resolve, reject) => {
    const header = { 'Content-Type': 'application/json' };
    const s = getSession();
    if (s) header['Cookie'] = 'sjwb_session=' + s;
    wx.request({
      url: BASE_URL + API_PREFIX + path,
      method: method || 'GET',
      data: data || {},
      header,
      success(res) {
        // 优先从 Set-Cookie 头取；部分真机读不到该响应头，用登录响应体里的 session 字段兜底
        const newS = extractSession(res.header) || (res.data && res.data.session) || '';
        if (newS) setSession(newS);
        if (res.statusCode === 200 || res.statusCode === 201) {
          resolve(res.data);
        } else if (res.statusCode === 401) {
          setSession('');
          reject({ status: 401, message: '登录已失效，请重新登录', data: res.data });
        } else {
          const msg = (res.data && res.data.detail) ? res.data.detail
            : ('请求失败（' + res.statusCode + '）');
          reject({ status: res.statusCode, message: msg, data: res.data });
        }
      },
      fail(err) {
        reject({ status: 0, message: '网络错误：请检查 BASE_URL 与网络', data: err });
      }
    });
  });
}

module.exports = {
  get: (p) => request(p, 'GET'),
  post: (p, d) => request(p, 'POST', d),
  del: (p) => request(p, 'DELETE'),
  getSession, setSession
};
