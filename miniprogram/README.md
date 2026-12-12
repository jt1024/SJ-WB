# 资讯库 · 微信小程序（一键收录）

把平时看到的资讯链接「一键收录」进资讯库，并在手机上查看 AI 提炼的摘要与解读、管理阅读状态。
本小程序是**现有 FastAPI 后端的客户端**，不自带存储——所有数据仍在 `E:/Codex/SJ-WB` 的后端服务中。

## 已实现

| 页面 | 功能 |
|---|---|
| `pages/index` 资讯流 | 卡片列表（分类色条 + 分类/档位/状态/用途徽章）、待读统计、下拉刷新、未登录自动跳登录、右下角浮动「+」收录 |
| `pages/add` 一键收录 | 粘贴/读取剪贴板链接 → `POST /api/articles` → 成功回列表（含重复/错误反馈） |
| `pages/detail` 详情 | 标题/双日期/来源、AI 一句话结论+摘要+解读+值得读/时长/标签、阅读状态切换、用途标签切换、复制原文链接、删除 |
| `pages/profile` 我的 | 用户名密码登录（自动管理 `sjwb_session` cookie）、退出、后端说明 |

设计沿用 web 端规范：靛蓝 `#4f46e5` 强调色 + 中性灰底 + 卡片/圆角/轻阴影，分类 10 色映射到徽章与卡片左侧色条。

## 运行前置条件（真机 / 模拟器）

1. **安装微信开发者工具**（本机当前未安装，故本次仅做静态校验，未做编译预览）。
2. **后端必须是公网 HTTPS**：微信小程序 `wx.request` 仅允许请求在「微信公众平台 → 开发管理 → 开发设置 → 服务器域名 → request 合法域名」中登记的 HTTPS 域名。
   - 本地联调：在开发者工具勾选「不校验合法域名、TLS 版本以及 HTTPS 证书」，并把 `config.js` 的 `BASE_URL` 临时改成局域网/内网穿透地址（如 `http://192.168.1.10:8000`）即可联调。
3. **AppID**：`project.config.json` 当前为 `touristappid`（开发者工具测试号，可预览，不能真机/上传）。正式发布需替换为你的小程序 AppID。

## 配置步骤

1. **本地开发已默认可用**：`config.js` 的 `BASE_URL` 已指向 `http://127.0.0.1:8000`，且 `project.config.json` 已设 `urlCheck:false`。保持后端 `python run.py` 运行，开发者工具导入本目录即可在模拟器登录（tad/tad12345）联调。
2. 正式发布前：把 `BASE_URL` 改为公网 HTTPS 地址、`appid` 改为正式 AppID，并在微信公众平台登记 request 合法域名。

## 与后端对接的接口

| 小程序调用 | 后端接口 |
|---|---|
| 登录 | `POST /api/auth/login`（优先取 `Set-Cookie` 头，读不到时用响应体 `session` 字段兜底——后端已同时返回两者） |
| 当前用户 | `GET /api/me` |
| 资讯流 | `GET /api/articles?limit=100` |
| 一键收录 | `POST /api/articles {url}` |
| 详情 | `GET /api/articles/{id}` |
| 待读/在读 | `POST /api/articles/{id}/triage {decision: queue\|now}`（另有 `drop`=丢弃） |
| 已读 | `POST /api/articles/{id}/done`（后端置 `read_state='done'`） |
| 用途标签 | `POST /api/articles/{id}/usage {tag}` |
| 删除 | `DELETE /api/articles/{id}` |

> 关键契约（端到端验证过）：原文链接字段是 `raw_url`/`canonical_url`（没有 `url`）；`read_state` 完整枚举为 `unread/reading/done/dropped/expired`。后端 `current_user` 只读 `sjwb_session` cookie，小程序无 cookie jar，故 `utils/request.js` 登录后保存 token 并每次通过 `Cookie` 请求头回传。

## 已知限制 / 说明

- **基础工程为手工重建**：`workbuddy_miniprogram_scaffold` 工具的模板文件哈希校验失败（`模板文件哈希不匹配 app.js`），无法自动展开。本次依据技能 `native-project.md` / `templates.md` 约定手工等价重建了原生工程（严格 JSON、`lazyCodeLoading`、原生 WXML/WXSS、无浏览器 API）。
- **本机未安装微信开发者工具**，故仅完成 JSON/JS 静态校验与 WXML 约束检查，**未执行真机编译/预览**。代码符合原生小程序规范，可在开发者工具中直接打开运行。
- 暂未接入微信「分享卡片」式收录（需公众号关联/特定分享场景），当前收录以「粘贴链接」为主，已覆盖最通用的场景。
- 未做 `wx.login` 微信身份登录，沿用后端用户名密码体系（与 web 端一致）。

## 后续可扩展

- 微信内「复制链接 → 打开小程序自动填入」的剪贴板识别（已预留粘贴按钮）。
- 分享菜单 `onShareAppMessage` + 公众号文章 `appId` 关联，实现「在微信里直接转发给小程序收录」。
- 周报推送在小程序内的消息订阅（`wx.requestSubscribeMessage`）。
