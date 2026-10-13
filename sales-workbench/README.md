# 企业客户查询工作台

本地 Windows 工作台：输入公司名称后，通过本机浏览器登录会话查询企业信息，并保存为本地客户档案。

## 首次准备

在本目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

本机需要安装 Microsoft Edge。浏览器登录状态和失败诊断图保存在 `data/`，该目录不会进入 Git；采购记录和联系人数据保存在 `%LOCALAPPDATA%\CompanyLookupMVP\workbench.db`。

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

系统不保存账号密码。浏览器登录状态位于 `data/browser-profile/`，请像保护登录账号一样保护该目录。

## Windows 安装包

双击最新的 `企业客户查询工作台-Setup-<版本号>.exe` 覆盖安装。

## 本地销售记录

采购记录和联系人数据保存在 `%LOCALAPPDATA%\CompanyLookupMVP\workbench.db`，安装包升级后会保留。该数据只用于本地客户跟进，不会发送给企业信息来源。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check app\static\app.js
```

自动测试只使用脱敏样本，不访问真实企业信息网站。
