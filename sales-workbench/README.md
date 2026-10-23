# 企业客户查询工作台 0.4.0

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

## 客户记录与跟进

每家客户可维护采购状态、采购明细和多位对接联系人。这些人工录入的联系人及采购数据保存在上述客户数据库中，安装包升级或卸载后仍会保留。

首页“客户列表”可按公司名称搜索并分页查看全部企业、最新 AI 产品推荐与采购状态，点击任一企业即可进入详细页面。

## 销售跟进（0.4.0）

- 首页显示今日新增公司、今日新增联系人、今日待办和已逾期事项；点击新增数量可选日期查看明细。
- 新增统计按北京时间的首次建档日期计算，重复查询不重复计数；统计对象为当前保留的档案，删除联系人会影响该日联系人数量。新增联系人不等同于已加微信。
- 公司详情顶部支持独立的跟进阶段、回访安排和沟通时间线。沟通记录支持新增、修改与删除；历史联系人姓名保留，不随联系人删除而消失。
- 回访支持完成、延期、取消。完成时可同时记录沟通并安排下次回访，整体保存，重复完成不会重复产生记录。
- 工作台内提醒以北京时间日期分为今日和逾期（此前日期）。关闭程序不推送系统通知，再次打开显示待处理事项；已采购客户也可安排回访。
- 客户列表保留名称搜索和每页 20 家分页，增加跟进阶段筛选与最早待处理回访时间。
- 升级自动追加字段与数据表，不删除现有客户、联系人、采购数据和 AI 分析。升级前建议退出程序并备份 `%LOCALAPPDATA%\CompanyLookupMVP`。
- 沟通内容与回访记录仅在本机保存，不自动发送到 DeepSeek。本版不包含自动拨号或桌面通知。

## DeepSeek 产品推荐设置

1. 在首页点击“AI 设置”。
2. 填写并保存自己的 DeepSeek API Key，也可在该页测试连接或删除已保存的 Key。
3. 打开客户详情，点击“生成产品建议”，查看基于企业基础信息和内置安科瑞产品目录生成的推荐。

调用 DeepSeek 时只发送从企业查询结果得到的基础字段（企业名称、所属行业、经营范围、企业规模）和程序内置的产品目录。人工录入的联系人、采购状态和采购明细绝不发送给 DeepSeek，也不会发送给企业信息来源。

DeepSeek 按每台电脑单独配置和计费：每台电脑都需要使用者自己的 DeepSeek 账户与 API Key，调用费用由 DeepSeek 计入该 Key 所属账户。API Key 仅保存在本机，并使用 Windows DPAPI 按“当前用户”加密；其他 Windows 用户无法直接解密。请勿共享 Key 文件，并在不再使用时从“AI 设置”删除。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests\company.test.js
node --check app\static\app.js
node --check app\static\company.js
```

自动测试全部离线运行，只使用脱敏样本和替身，不调用真实 DeepSeek API，也不访问真实企业信息网站。
