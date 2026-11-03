# Prospector

Prospector 是一款支持多品牌和中英文界面的 B2B 拓客桌面工具，帮助整理公司名单、研究联系人、比较线索优先级，并生成可导出的外联文案。

维护者：Ambermori。许可证：[MIT](LICENSE)。

## 功能

- **品牌设置**：为不同品牌保存产品事实、研究规则和线索评估标准；可选使用 AI 从官网起草品牌资料。
- **公司池**：查询法国官方企业登记，或从 CSV / Excel 导入公司名单；维护已有客户排除名单。
- **联系人研究**：按目标角色在 LinkedIn 查找联系人，并可使用 AI 网页搜索补充资料。
- **线索优先级**：结合业务标准、证据和信息缺口评估线索，给出分档及下一步建议。
- **外联与导出**：使用自行编写的邮件和 LinkedIn 模板，填充变量并导出 Excel / Markdown。应用不会自动发送外联消息。
- **语言切换**：支持 English 和简体中文界面；语言设置不会翻译业务数据或模板正文。

## 环境

当前开发和验证环境为 Windows。部分功能依赖 Windows API、Microsoft Edge 和 PowerShell；macOS / Linux 尚未验证。

需要 Python 3.10 或更高版本。pywebview 的 Windows 窗口需要系统具备可用的 WebView2 Runtime。LinkedIn 功能需要 Microsoft Edge 及用户自行登录的账号。

## 安装

在项目根目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

依赖尚未锁定版本；本次检查使用 Python 3.14。Playwright 使用系统 Edge，此处不需要另外下载 Chromium。

## 配置

首次使用时复制示例；已有配置时不要重复复制覆盖：

```powershell
Copy-Item config/config.example.yaml config/config.yaml
Copy-Item config/secrets.example.yaml config/secrets.yaml
```

在 `config/secrets.yaml` 中填写自己的 `aihubmix_api_key`。在 `config/config.yaml` 中设置服务地址及账号实际可用的搜索、写作模型。示例模型名对应当前代码配置，不保证每个账号可用；搜索功能要求服务支持 Responses API 和相应网页搜索工具。

AI 请求可能产生费用。`prices` 仅用于本地成本估算，不是实时账单；示例中留空，实际费用以服务商记录为准。

## 启动与使用

```powershell
.\.venv\Scripts\python.exe -m app.main
```

首次启动会创建空白品牌和本地数据目录。请填写自己的品牌资料、公司名单、目标角色与外联模板。仓库不分发本地客户资料、登录状态、业务导出或历史演示数据。

操作指南：[English](PLAYBOOK.md) / [简体中文](PLAYBOOK.zh.md)。

LinkedIn 浏览器模块目前仍将登录配置保存在项目同级的 `linkedin_job_filter/data/edge_profile`，并使用本机调试端口 `9334`。它不是仓库内的可分发数据；首次使用需要登录，且不应与占用同一浏览器配置的其他工具同时运行。

`scripts/start_app.vbs` 使用系统 PATH 中的 `pythonw`。如只在 `.venv` 中安装依赖，请先使用上面的启动命令；静默启动器不会自动选择该虚拟环境。

## 数据与网络

品牌、客户、线索、浏览器状态、AI 调用记录和导出文件位于本机。`.gitignore` 排除 `data/`、`logs/`、本地配置、密钥和临时截图；不要将这些目录另行打包上传。

本地存储不代表离线运行：官方登记查询会访问外部服务，AI 功能会将相应研究输入发送给配置的服务商，LinkedIn 功能会打开外部网站。研究结果与联系人信息需要人工核对。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

单元测试使用临时品牌目录和固定测试样本，不需要真实 API Key。`tests/check_ui_browser.py` 是单独运行的浏览器检查脚本，不属于上述默认测试命令。

`tests/fixtures` 中的公开样本用于回归测试，不是可用客户名单或真实业务证据；详见[样本说明](tests/fixtures/README.md)。

## 许可证与第三方组件

Prospector 自有代码按 [MIT License](LICENSE) 提供，版权署名为 Ambermori。依赖、系统组件和外部服务保留各自的许可与使用条款，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
