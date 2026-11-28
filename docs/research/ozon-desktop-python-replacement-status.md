# 桌面应用是否已 100% 替换 Python 研究

- 研究位置遵循仓库既有约定，写入 `docs/research/`，文件名使用 kebab-case。
- 结论基于当前仓库源码、Tauri 配置、PyInstaller 生成 spec 以及现有 ARM64 macOS `.app` 产物。未运行业务流程，也未读取任何 `.env` 值。

## 结论

**没有 100% 替换 Python。** 当前桌面版是 Tauri 启动壳 + Vite/TypeScript 启动页 + PyInstaller 打包的 Python 本地后端。Python 源码仍是业务运行时，Tauri Rust 代码负责定位、启动、健康检查和回收后端进程。

生产安装版的实际链路不依赖用户系统 Python。它依赖 `.app` 内置的 PyInstaller 后端及其 Python 3.13 运行时。开发模式仍直接依赖系统 `python3` 和项目依赖。

## 实际运行链

```text
用户启动 .app
  -> Contents/MacOS/ozon-pipeline-desktop（Tauri/Rust）
  -> 加载已构建的 desktop/dist 前端启动页
  -> Rust start_backend 选择 Contents/Resources/backend/ozon-backend/ozon-backend
  -> 启动内置 PyInstaller 后端，并传入端口、OZON_RUNTIME_ROOT、OZON_DESKTOP
  -> desktop_backend.py 的冻结入口
  -> runtime.py 初始化运行时目录
  -> 默认 runpy 执行 review_server
  -> review_server 及 Python 业务模块提供本地 HTTP 工作台和业务流程
```

## 分层证据

### 前端

[desktop/package.json](../../desktop/package.json#L7-L12) 的 `build` 运行 `tsc --noEmit && vite build`，`desktop:build` 先运行 `backend:build` 再运行 `tauri build`。 [desktop/src-tauri/tauri.conf.json](../../desktop/src-tauri/tauri.conf.json#L6-L10) 把 `../dist` 配置为 `frontendDist`。

前端启动入口 [desktop/src/main.ts](../../desktop/src/main.ts#L1-L2) 使用 `@tauri-apps/api/core` 的 `invoke`。 [desktop/src/main.ts](../../desktop/src/main.ts#L21-L37) 先调用 `has_config`，随后调用 `start_backend`，取得本地 URL 后通过 `window.location.replace(url)` 打开本地工作台。现有构建输出 [desktop/dist/index.html](../../desktop/dist/index.html#L1-L9) 只是编译后的启动页资源。

### Tauri 启动层

开发构建的 [desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#L22-L33) 直接运行 `python3 desktop_backend.py`，所以开发模式明确仍使用系统 Python。

发布构建的 [desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#L36-L58) 从 `app.path().resource_dir()/backend/ozon-backend/ozon-backend` 定位内置后端，并在文件不存在时直接报错。启动函数 [desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#L181-L255) 选择端口，设置 `OZON_RUNTIME_ROOT`、`OZON_DESKTOP` 和 `PYTHONUNBUFFERED`，spawn 子进程，轮询本地端口健康状态并在退出时回收进程。 [desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#L257-L276) 注册启动命令，并在 Tauri 退出事件中 kill/wait 后端进程。

这证明 Tauri 主要承担窗口、配置导入、进程生命周期和 IPC 启动协调。业务后端由被启动的独立程序提供。

### 内置后端与 Python 业务入口

[desktop/scripts/build-backend.mjs](../../desktop/scripts/build-backend.mjs#L20-L28) 创建 `desktop/.backend-venv`，检查或安装 PyInstaller、`oss2`、Pillow、requests、keyring 等依赖。[desktop/scripts/build-backend.mjs](../../desktop/scripts/build-backend.mjs#L40-L52) 使用 PyInstaller `--onedir`，输出到 `desktop/src-tauri/resources/backend`，并加入隐藏模块 `review_server`、requests、keyring 以及 keyring 的全部资源。[desktop/scripts/build-backend.mjs](../../desktop/scripts/build-backend.mjs#L54-L68) 把 prompts、fonts、vendor 1688 脚本和业务 data 打包，并以仓库根目录的 `desktop_backend.py` 为入口。[desktop/scripts/build-backend.mjs](../../desktop/scripts/build-backend.mjs#L70-L73) 最后检查 `ozon-backend` 可执行文件确实生成。

生成的 [desktop/.pyinstaller/ozon-backend.spec](../../desktop/.pyinstaller/ozon-backend.spec#L11-L24) 把 `desktop_backend.py` 放入 PyInstaller `Analysis`，再由 `PYZ`、`EXE` 和 `COLLECT` 组成 onedir 产物。[desktop/.pyinstaller/ozon-backend.spec](../../desktop/.pyinstaller/ozon-backend.spec#L26-L51) 保留名为 `ozon-backend` 的可执行文件和 `_internal` 收集目录。仓库声明的后端依赖也直接包含 `pyinstaller`、`oss2`、`requests`、`keyring` 和 `Pillow`，见 [desktop/backend-requirements.txt](../../desktop/backend-requirements.txt#L1-L5)。

[desktop_backend.py](../../desktop_backend.py#L1-L6) 的模块说明直接写明它是“PyInstaller 单一入口”，并导入 `runtime`。[desktop_backend.py](../../desktop_backend.py#L8-L20) 允许指定的 Python worker 模块和 vendor Python 脚本通过 `runpy` 执行。[desktop_backend.py](../../desktop_backend.py#L23-L41) 在无 worker 参数时设置 `review_server.py` 为 argv 并执行 `runpy.run_module("review_server")`。因此桌面生产后端的默认 HTTP 服务仍由 Python `review_server` 启动。

[runtime.py](../../runtime.py#L7-L16) 通过 `sys._MEIPASS` 识别冻结资源根目录并定位打包数据。[runtime.py](../../runtime.py#L19-L30) 创建用户可写数据目录，并在冻结模式下调整 PATH。[runtime.py](../../runtime.py#L33-L43) 在冻结模式下使用 `sys.executable --worker-module/--worker-script` 继续执行内置 Python worker，且源码注释明确写着“不依赖系统 Python”。这属于 Python 运行时的进程编排，而非仅保留的迁移遗留代码。

### 真实业务模块

桌面后端入口默认执行 `review_server`，并通过 `runpy` 继续调用 Python worker。PyInstaller 生成的实际可执行文件字符串包含 `content_agent`、`image_worker`、`listing_worker`、`pipeline`、`review_server`、`runtime`、`selection_runner`、`sourcing_agent` 和 `desktop_backend`。这些名称来自对现有产物 `desktop/src-tauri/target/release/bundle/macos/Ozon 运营助手.app/Contents/Resources/backend/ozon-backend/ozon-backend` 的 `strings` 检查。

业务入口和模块名称还与 PyInstaller 构建配置相互印证。 [desktop/.pyinstaller/ozon-backend.spec](../../desktop/.pyinstaller/ozon-backend.spec#L11-L23) 的分析入口是 `desktop_backend.py`，而 [desktop_backend.py](../../desktop_backend.py#L40-L41) 明确将 `review_server` 作为默认服务模块运行。也就是说，TypeScript 启动页和 Rust 壳没有替换 Python 业务模块。

## 最新 `.app` 产物核查

核查对象为

`desktop/src-tauri/target/release/bundle/macos/Ozon 运营助手.app`

其主要事实如下。

- `Contents/MacOS/ozon-pipeline-desktop` 是 ARM64 Mach-O。
- `Contents/Resources/backend/ozon-backend/ozon-backend` 是 ARM64 Mach-O。
- `Contents/Resources/backend/ozon-backend` 目录大小约 158 MB，包含后端可执行文件及 `_internal` 目录。
- `_internal/libpython3.13.dylib` 存在，约 5.8 MB。
- `_internal/python3.13/` 存在并包含 53 个文件及 `lib-dynload`。
- `_internal/base_library.zip` 存在，约 1.4 MB。
- `_internal` 还包含 Python 生态和业务资源目录，例如 `PIL`、`Crypto`、`keyring`、`aliyunsdkcore`、`prompts`、`data`、`fonts` 和 `vendor/1688-product-find`。
- `strings` 检查后端可执行文件可见 PyInstaller loader 的 `PYZ`、`_MEIPASS`、`libpython3.13.dylib` 以及 Python 业务模块名。

因此，**构建产物明确包含 Python 解释器运行时**，至少包括 `libpython3.13.dylib`、标准库归档和 Python 扩展目录。它不是仅把 Python 源码当静态数据放进安装包，也不是由系统 Python 提供业务执行环境。

`.app` 内没有证据表明安装版需要系统 Python。相反，发布 Rust 路径直接执行 `.app` Resources 下的 `ozon-backend`，而 PyInstaller 产物本身带有 Python runtime。需要系统 Python 的路径只出现在开发构建分支 [desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#L22-L33) 和构建机上的 [desktop/scripts/build-backend.mjs](../../desktop/scripts/build-backend.mjs#L8-L28)，它们分别用于开发启动和生成安装产物。

## 最终判断

| 问题 | 判断 |
|---|---|
| 桌面应用是否已经 100% 替换全部 Python 代码 | **否** |
| 前端是否是 TypeScript/Vite | 是，负责启动页和 Tauri IPC 调用 |
| Tauri 是否承担主要业务逻辑 | 否，当前 Rust 代码承担启动、健康检查、配置路径和进程生命周期 |
| 内置后端是否仍为 Python 业务 | 是，`desktop_backend.py` 默认运行 `review_server`，并继续调度 Python worker |
| 安装版是否包含 Python 解释器/runtime | 是，`.app` 内存在 `libpython3.13.dylib`、`python3.13` 和 PyInstaller loader 证据 |
| 安装版是否依赖用户系统 Python | **从发布启动路径看不依赖**，使用 `.app` 内置 runtime |
| 开发模式是否依赖系统 Python | 是，Rust debug 分支执行 `python3` |

所以准确表述是：**Python 业务被封装进桌面安装包，但没有被替换。当前桌面版是带内置 Python 运行时的 Tauri + PyInstaller 架构。**
