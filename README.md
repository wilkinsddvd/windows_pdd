# 拼多多批发站采集桌面端

采集范围是拼多多批发站 `https://pifa.pinduoduo.com/`。`www.pinduoduo.com` 是公司介绍和活动展示站，不包含可加入商品池的商品目录，因此不作为商品来源。

沿用 `windows桌面端` 的 Tauri + React 界面、Python/Selenium 后台、Edge 默认个人资料和 JSON 行事件。结果按商品 ID 去重并保存在当前本机应用的商品库，支持导出 Excel 可读的 UTF-8 CSV。

## 使用

1. 关闭所有已打开的 Edge 窗口，再在工作台点击「打开 Edge 并登录」。采集器会使用 Edge 默认个人资料；如页面要求登录，请在该窗口手动登录。
2. 在应用打开的 Edge 标签页中进入批发站商品详情，回到工作台点击「读取当前页」。这一步不会刷新浏览器页面。也可以粘贴 `https://pifa.pinduoduo.com/goods/detail/?gid=…` 链接后点击「开始采集」；分享短链请先在 Edge 打开并确认最终地址。
3. 可在品类/关键词框中输入一个或多个搜索词，以逗号或换行分隔；程序在批发站可见搜索框中逐项提交关键词，再读取可见商品链接或点击商品卡片，按页面可见的「下一页」按钮翻页并打开商品详情。每轮最多处理 20 个搜索词和 100 件商品。未发现商品卡片时，可回到详情页使用「读取当前页」。
   也可在应用打开的 Edge 标签页中进入 `https://pifa.pinduoduo.com/` 列表，等商品加载后点击「采集当前品类列表」。Selenium 从已渲染页面读取卡片、标题、价格、销量、评价、店铺、物流、商品属性和原图；识别到登录或验证页面时立即停止。
4. 在本地商品库查看结果或导出 CSV。登录或验证页会结束本轮任务，已采集数据仍会保留。

字段口径和待验证事项见 [页面字段分析](docs/pinduoduo-pages.md)。

## macOS 本地开发

安装 Node.js 22、Rust、Xcode Command Line Tools、Python 3.10 或更高版本和 Microsoft Edge。Python 虚拟环境只安装 Selenium：

```bash
npm ci
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm run tauri:dev
```

Edge WebDriver 由 Selenium Manager 查找或下载；在离线环境，可预先安装与 Edge 匹配的 `msedgedriver` 并置于 `PATH`。`npm run dev` 仅预览界面。

## Windows 安装包

安装 Node.js 22、Python 3、Rust MSVC 工具链、Visual Studio C++ Build Tools，并确保用于运行的 Windows 设备装有 Edge 和 WebView2。项目目录下用 PowerShell 运行：

```powershell
.\build-windows.ps1
```

脚本通过 PyInstaller 打包采集进程，并显式收集 Selenium 的 Edge WebDriver 模块，生成的 NSIS 安装程序在 `src-tauri/target/release/bundle/nsis/`。Windows 打包配置由 Tauri 自动载入。发布 `v*` 版本标签后，GitHub Actions 会构建 Windows 安装包并附加到 GitHub Release。也可手动运行 `Windows desktop build` 工作流生成构建产物。安装后的采集器不另需 Python。

## 验证

```bash
npm ci
npm run build
python3 -m unittest discover -s tests -v
```

离线测试覆盖本地进程握手、批发站详情链接校验、多个搜索词解析、搜索入口与商品卡片点击、模拟页面的字段提取、登录/验证页判断和取消逻辑。未登录时，拼多多会在提交搜索或点击商品卡片后要求手机号/扫码登录；程序会停止并提示在 Edge 中人工登录。遇到验证时也会停止，不会尝试绕过平台的登录或风控。

## 云端 API（xuanpin.wasapi.cn）

采集仍由本机 Selenium + Edge 完成。每件新采集商品会在保存到本机后立即进入待上传队列，并可在下一件商品继续采集时同步上传到云端；每批最多 50 件。离线或网络失败不会丢数据，队列保存在本机并在 15 秒后或重新联网时自动重试。桌面端仍支持手动双向同步，以及与商品池编辑内容按更新时间合并的定时同步。API 令牌保存在操作系统钥匙串，不进入商品数据、浏览器存储或云端数据库。API 在 Linux 上用 systemd 运行，使用 SQLite 保存数据。

在 **本机终端** 项目目录执行（SSH 可能会提示输入服务器密码）：

```sh
sh server/deploy.sh root@211.101.247.7
```

脚本安装 `pdd-positive-api.service`，API 仅绑定服务器 Docker 私有网桥地址 `172.21.0.1:8787`，公网由现有 Nginx 网关提供 HTTPS 反向代理。脚本会检查 `/health`。如果使用普通 SSH 账号，安装需要该账号有 `sudo -n` 权限。脚本重复运行时保留 API 令牌和原数据库。

桌面端默认连接 `https://xuanpin.wasapi.cn`，无需在桌面端运行 SSH 隧道。HTTP 请求会自动跳转到 HTTPS，证书由 Let’s Encrypt 自动续期。

API 令牌可在服务器上从 `/etc/pdd-positive-api.env` 查看，复制 `PDD_API_TOKEN=` 后面的值。无需将令牌或服务器密码提交到仓库。

服务提供 `GET /health`、`GET /v1/products?limit=100&offset=0`、`POST /v1/products`、`GET /v1/pool?limit=100&offset=0`、`POST /v1/pool`。商品与商品池接口需要 `Authorization: Bearer <令牌>`。商品池记录包含 `product_id`、`updated_at`、`deleted` 和 `payload`，较新的 `updated_at` 覆盖较旧记录。

## Ozon 店铺与商品操作

桌面端支持保存和切换多个 Ozon 店铺。店铺名称与 `Client-Id` 保存在本机，`Api-Key` 使用操作系统钥匙串保存；凭据不会进入云端商品池同步。接入操作包括：

- 调用 `/v4/product/info/limit` 验证店铺凭据。
- 调用 `/v3/product/import` 创建或更新商品，并用 `/v1/product/import/info` 查询任务，保存 Ozon `product_id`。
- 调用 `/v2/warehouse/list` 读取 FBS/rFBS 仓库，再通过 `/v2/products/stocks` 设置库存。
- 通过 `/v1/product/archive` 归档下架，通过 `/v1/product/unarchive` 恢复商品。
- 每 30 秒调用 `/v3/chat/list` 和 `/v3/chat/history` 接收最近聊天消息。

导入成功只表示商品卡片创建请求成功；是否通过审核并展示，以 Ozon 后台或商品可见性查询结果为准。恢复归档商品受 Ozon 的适用地区和每日限额约束。
