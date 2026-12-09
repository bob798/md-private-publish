# Markdown 私有发布

在本机准备可交给 Codex 编辑的 Markdown，再将编辑稿发布成带客户初始密码的 PDF。Python 3.10+。发布需要 Pandoc、LibreOffice 和中文字体。

## 准备目录

创建两个已存在的独立目录。私有目录保存原件、脱敏规则、发布状态和成品 PDF。编辑目录只保存交给 Codex 的副本。用权限隔离的账号或容器运行 Codex，并只给它编辑目录，避免本机代理以当前账号读取私有目录。此工具检查目录布局，操作系统权限由部署环境提供。

私有目录中的 `脱敏规则.md`：

| 项目 ID | 原件相对路径 | 字段名 |
| --- | --- | --- |
| customer-a | 客户A.md | WordPress 后台密码 |
| customer-a | 客户A.md | 飞书 Webhook |

原件示例（假密码）：

```markdown
# 客户交付说明

- WordPress 后台密码：Example-Password
- 飞书 Webhook：https://example.invalid/example
```

每个项目配置一份原件。字段必须是单行 `字段名：值` 或普通 Markdown 列表项，每个字段只能出现一次。首批文档请复核其他未登记的密码、截图、表格和代码块。程序会挡住已登记凭据值在副本里重复出现的情况。

## 两条命令

从有权读取原件的发布终端运行。可把第一条接到本地启动脚本或快捷指令，再启动隔离的 Codex 会话。

```sh
python3 publish.py prepare --job customer-a --private ~/private-docs --work ~/codex-edit
python3 publish.py publish --job customer-a --private ~/private-docs --work ~/codex-edit \
  --output ~/private-docs/customer-a.pdf
```

在两条命令之间让 Codex 编辑 `~/codex-edit/customer-a.md`，保留凭据行和占位符。如果 macOS 找不到 `soffice`，发布时加 `--office /Applications/LibreOffice.app/Contents/MacOS/soffice`。检测到原件或规则变更、占位符移位或成品同名时会停止。下一轮可把旧编辑稿和对应的私有发布状态存档后重新准备。成品由你检查后发送。

发布将凭据回填到 Pandoc 的文本节点，再生成 PDF。Pandoc 生成的临时 DOCX 和 LibreOffice 的私有配置都在私有目录中，退出时清理。当前版本支持常规标题、列表和表格，暂不处理图片、原始 HTML、原始 TeX 或自定义文档元数据。命令只报告状态，不输出密码。应用默认用原件作为凭据来源，无需单独配置密码库。
