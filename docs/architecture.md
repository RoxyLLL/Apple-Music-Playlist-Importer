# Web 与桌面端架构

浏览器模式和 Windows 桌面模式共用一个 FastAPI 应用。入口是 [web/app.py](../applemusic/web/app.py) 中的 `create_app()`。命令行的 `sync`、`search` 等非 Web 命令仍由 [cli.py](../applemusic/cli.py) 直接调用客户端和匹配引擎。

```mermaid
flowchart TD
    A["run.py web / exe_entry.py"] --> B["cli.start_web"]
    B --> C["web.app · 入口、会话、静态页面"]
    C --> D["web.routers · 请求校验和响应"]
    D --> E["web.dependencies · 获取引擎、检查授权"]
    E --> F["web.runtime · 每个应用的运行状态"]
    D --> G["services · 搜索回退、歌单同步、音源补全"]
    D --> H["client / matcher / extractors"]
    G --> H
    F --> H
    H --> I["配置、SQLite、外部平台和本地文件"]
```

## 改动从哪里开始

| 需求 | 路由模块 | 相关逻辑 |
| --- | --- | --- |
| 配置、登录与状态查询 | [auth](../applemusic/web/routers/auth.py) | 令牌校验、自动登录任务和缓存失效 |
| 链接、粘贴文本、文件上传 | [ingestion](../applemusic/web/routers/ingestion.py) | 解析器位于 `extractors/`，响应保留顶层字段和 `playlist` |
| 搜索、匹配、重试匹配 | [matching](../applemusic/web/routers/matching.py) | 手动搜索回退在 [catalog](../applemusic/services/catalog.py)，匹配与打分在 `matcher/` |
| 创建歌单并同步 | [sync](../applemusic/web/routers/sync.py) | [同步服务](../applemusic/services/sync.py) 处理本地歌曲入库等待、去重和失败列表 |
| B 站音源补全 | [bilibili](../applemusic/web/routers/bilibili.py) | 单曲和批量共用 [补全服务](../applemusic/services/bilibili.py) |
| 云端歌单和资料库 | [library](../applemusic/web/routers/library.py) | 授权后使用 `AppleMusicClient` |
| 本地音频文件 | [local](../applemusic/web/routers/local.py) | `extractors/local_manager.py` |
| 预检、诊断与缓存 | [diagnostics](../applemusic/web/routers/diagnostics.py) | 客户端诊断与本地 SQLite 缓存 |

## 请求与状态

- 首页写入当前应用的会话令牌。`/api/` 下的 HTTP 请求先由中间件检查请求头或 Cookie。桌面 WebSocket 还检查来源和窗口生命周期。
- [WebRuntime](../applemusic/web/runtime.py) 管理每个应用的客户端与引擎、授权验证缓存、登录任务和线程池。配置指纹变化时，在锁内成对替换客户端与引擎。已开始的请求继续使用原有对象。
- 每个应用的内存状态独立。默认配置文件、持久化缓存和音频目录仍由同一操作系统用户共享。需要隔离磁盘数据时，测试应使用临时路径。
- [authorized_client](../applemusic/web/dependencies.py) 在参数校验完成后检查 Apple ID。缺少应用会话返回 403，已通过会话校验但请求格式错误返回 422，缺少 Apple ID 授权或上游拒绝授权返回 401。
- 新增路由时，在 `web/routers/` 导出 `router` 并在 `create_app()` 中注册。服务可以接收客户端参数，保持独立于 FastAPI。默认入口 `applemusic.web.app:app` 继续供 CLI 和桌面端使用。

## 本地验证

使用 `create_app(engine_provider=...)` 注入返回 `(client, engine)` 的函数，可以离线测试接口。使用 `with TestClient(app)` 验证服务关闭时的任务清理。示例见 [test_web_runtime.py](../tests/test_web_runtime.py)。

```powershell
python -m pip install -r requirements.txt pytest beautifulsoup4 playwright pyinstaller
python -m playwright install chromium
python -m pytest -q
python run.py web --no-browser
```

Windows 下可用 `python build_exe.py` 生成单文件程序。静态文件仍放在 `applemusic/web/static/`，由打包脚本一并收集。
