# 译词库 · Translation KeepShelf

译词库是一款 Windows 便携翻译工具。它把译文、其他译法和英文命名建议保存在本机，方便重复查阅。版本为 0.1.0-beta.9。

## 使用便携版

将整个 TKS 文件夹解压到有写入权限的位置，运行 TKS.exe。程序自带 Python、Tk 和 SQLite 运行时。请保留旁边的 _internal 文件夹。

输入原文并选择翻译方向。普通翻译先查本地记录和组词参考，再查已启用的额外词库。需要模型时，在「API 设置」填写服务商、模型和自己的密钥。点击「用当前模型重译」会发送新的请求并保留不同的旧译法。服务费用由所选服务商决定。

- 译入英语时，可按文件、文件夹或人物用途生成英文全名、首字母缩写和易读短名。缺少对应命名建议时可能独立请求模型。
- 界面支持中文、English、日本語。词性和释义随界面语言显示。已有词条缺少对应释义时，可主动重译补充。
- 「数据」分别列出个人词库和额外词库的目录及容量。CC-CEDICT 支持中译英，Kaikki 中文维基词典索引支持日译中、韩译中。第三方词库由用户自行取得。安装说明见 EXTRA-DICTIONARY.md。
- 原文框中 Enter 翻译、Shift+Enter 换行、Alt+Enter 重译。全局唤回快捷键可自行启用。
- 模型请求会把所需文本发送到所选服务商。API Key 默认只在当前进程使用，选择记住后由 Windows 当前用户的 DPAPI 加密保存。译文库本身未加密。

## 从源码运行或构建

在 Windows x64 安装带 Tcl/Tk 的 CPython 3.14（本版构建环境为 3.14.9），于解压后的源码目录执行：

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

构建便携版时，在同一目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe build.py
```

输出位置为 dist/TKS。数据默认为软件旁的 data 文件夹。共享程序时，请使用干净构建的输出。源码入口为 app.py，词库查询见 engine.py，服务商适配见 services.py。

作者：神乐聪 / 神楽聡 / KaguraSatosi

## 许可

TKS 自有源码采用 MIT 许可，见 LICENSE。第三方组件见 THIRD-PARTY.md 及 notices 目录。
