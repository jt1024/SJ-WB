// 后端 API 基地址配置
// ── 开发联调（当前默认）：微信开发者工具已在 project.config.json 设 urlCheck:false（不校验合法域名），
//    模拟器可直接连本机后端。请保持后端 python run.py 运行在 8000 端口。
// ── 正式发布：改为公网 HTTPS 地址，并在微信公众平台「开发管理 → 开发设置 → 服务器域名 →
//    request 合法域名」登记该域名，然后删除/覆盖下面这行。
module.exports = {
  BASE_URL: 'http://127.0.0.1:8000',
  API_PREFIX: '/api'
};
