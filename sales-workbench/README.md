# 企业客户查询工作台

本地 Windows 工作台：输入公司名称后，通过本机浏览器登录会话查询企业信息，并保存为本地客户档案。

## 首次准备

在本目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

本机需要安装 Microsoft Edge。

## 本地数据目录

源码版运行目录位于仓库的 `data/`：客户数据库是 `data/workbench.db`，浏览器登录状态位于 `data/browser-profile/`，失败诊断图位于 `data/diagnostics/`。整个 `data/` 目录不会进入 Git。

Windows 安装版使用以下目录：

- 客户数据库：`%LOCALAPPDATA%\CompanyLookupMVP\workbench.db`
- 新建的浏览器登录状态：`%LOCALAPPDATA%\CompanyLookupMVP\browser-profile\`
- 失败诊断图：`%LOCALAPPDATA%\CompanyLookupMVP\diagnostics\`

从旧安装包升级时，程序会从 `<安装目录>\_internal\data\workbench.db`（旧包的实际位置）或兼容路径 `<安装目录>\data\workbench.db` 生成一致的数据库快照；旧库保留不删除。如果本地新 profile 尚不存在，而 `<安装目录>\_internal\data\browser-profile\` 或兼容路径中已有登录状态，程序会继续使用该旧 profile，避免要求重新登录；已存在的新 profile 始终优先且不会被覆盖。

## 启动

双击 `启动工作台.bat`。工作台会打开：

```text
http://127.0.0.1:5123/
```

服务只监听本机地址，局域网其他设备无法访问。

## 第一次查询

1. 输入公司名称并点击“查询企业”。
2. 页面提示登录时点击“打开登录页面”。
3. 在打开的 Microsoft Edge 中手动完成登录或验证。
4. 返回工作台点击“登录完成后重试”。
5. 有同名企业时，选择正确企业后进入客户详情。

系统不保存账号密码。浏览器登录状态的具体位置见“本地数据目录”，请像保护登录账号一样保护该目录。

## Windows 安装包

双击最新的 `企业客户查询工作台-Setup-<版本号>.exe` 覆盖安装。

## 本地销售记录

采购记录和联系人数据保存在上述客户数据库中，安装包升级后会保留。该数据只用于本地客户跟进，不会发送给企业信息来源。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check app\static\app.js
```

自动测试只使用脱敏样本，不访问真实企业信息网站。
