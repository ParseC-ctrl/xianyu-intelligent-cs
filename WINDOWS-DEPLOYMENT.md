# Windows Docker Desktop 部署与 Agent 交接

项目使用 Linux 容器。在 Windows 安装 Docker Desktop 后，通过 Windows PowerShell 和 `docker.exe` 直接部署、启动和更新，日常操作不需要进入 WSL 发行版，也不需要在发行版安装 Docker Engine。

Docker Desktop 本身需要 Linux 容器后端。默认后端可能使用 WSL 2；如果机器支持、并且希望连底层也不使用 WSL，可选择 Docker Desktop 的 Hyper-V 后端（具体取决于 Windows 版本、虚拟化能力和 Docker Desktop 安装方式）。先确认 Docker Desktop 可运行且为 Linux 容器模式，再执行本项目命令。参考 [Docker Desktop Windows 安装文档](https://docs.docker.com/desktop/setup/install/windows-install/)。不要选择 Windows containers。

本文件适用于 Docker Desktop 的 `desktop-linux` context。不同 Docker 引擎的数据卷互不相通；迁移时不要删除、覆盖或假定已有数据会自动迁移。

## 管理多个闲鱼账号

用同一个工作台账号登录，在「账号连接」选择「添加店铺」，填写便于辨认的名字，再用对应的闲鱼号扫码。通过顶部店铺标签切换账号，在「客服工作台」单独启动或暂停所选店铺。新店铺需要准备自己的知识库和客服设置；在系统设置中保存的统一模型连接可供同一工作台账号下的店铺使用。

「账号连接」展示当前店铺的最近续期和断线记录。遇到「等待重试」可保持客服运行；提示登录失效时重新扫码。扫码完成后手动启动该店客服。Windows 默认允许同时运行 3 个客服进程，可在 `config/customer.env` 中设置 `SAAS_MAX_BOTS` 后用现有脚本更新。已在数据库保存的运行配额优先。

## 前置条件

1. Windows 安装并启动 Docker Desktop，切换到 Linux containers。确认当前用户有权访问 Docker Desktop；不要公开 Docker daemon TCP 接口。
2. Windows 安装 Git 和 Python 3.9 或更新版本（用 `py -3 --version` 或 `python --version` 验证）。重开 PowerShell 让 PATH 生效。初始化及 FAQ 同步只使用 Python 标准库。
3. 在 Windows 本地目录克隆公开仓库。例如：

```powershell
git clone https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git "$env:USERPROFILE\apps\xianyu-intelligent-cs"
Set-Location "$env:USERPROFILE\apps\xianyu-intelligent-cs"
docker --context desktop-linux info --format '{{.OSType}}'
docker --context desktop-linux compose version
```

第一条 Docker 命令应输出 `linux`。如 `desktop-linux` 不存在或服务未就绪，打开 Docker Desktop 并检查其设置；不要改用未知远程 daemon。

源码仓库不含真实 Excel、FAQ、尺码图、模型 Key、Cookie、管理员密码或数据库。自行通过本机私有路径准备资料，不上传公开仓库。可在运行副本内建立 `deployment-assets`，复制 `材质信息表.xlsx`、`customer-faqs.json`（首次初始化导入用）和 `customer-faq-updates.json`（后续合并用）。缺少资料时可先初始化管理员，再在工作台手动导入；尺码对照图需在工作台单独上传。

## 全新部署

仅在确认 Docker Desktop 中没有需要保留的旧数据，并且准备创建新店铺数据环境时运行：

```powershell
Set-Location "$env:USERPROFILE\apps\xianyu-intelligent-cs"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-DockerDesktop.ps1 -Initialize -Build
```

脚本生成本地 `config/customer.env`，构建容器，等待本地 API 就绪，并生成首个管理员凭据 `.local/windows-admin.json`。配置中有加密主密钥，文件和凭据都必须保存且保密；建议限制该目录的 Windows 用户访问权限。没有统一初始密码。工作台默认 `http://127.0.0.1:4173/xianyu-intelligent-cs/`，只监听本机。

如果已准备好两份 `deployment-assets/材质信息表.xlsx` 和 `deployment-assets/customer-faqs.json`，并希望只对空知识库导入，可以在首次运行时追加 `-SeedKnowledge`。任一文件不存在时不要使用此选项。若希望设置日后自动同步的私有 FAQ，可同时追加：

```powershell
-FaqSource "C:\实际私有目录\customer-faq-updates.json" -AccountKey default
```

需要直接复制运行时，参数写在同一条命令末尾；`-AccountKey` 必须是需要更新的实际店铺账户。已配置的 FAQ 源按 ID 合并，保留其他 FAQ；源文件不可用会报错，不会静默宣称更新成功。不要把真实 FAQ 放入 Git 或 Docker 构建上下文。

首次初始化不扫码、不同步闲鱼商品、不调用模型，也不启动闲鱼客服。先登录工作台，检查知识库、模型连接和商品资料；由用户自己扫码及明确启动客服。Docker Desktop 部署固定关闭客服进程自动恢复，容器重启后如需运行客服，应在工作台手动启动。

## 闲管家多店铺商品同步

保留 Windows 运行目录原有的 `config/customer.env` 和主密钥，在同一文件中配置以下字段。仅使用自研应用当前生效的凭据，目标店铺填写闲鱼会员名和数字会员 ID，昵称和管家商品 ID 均不适用。下列空值只用于说明字段名。

```dotenv
XIANYU_GUANJIA_APPID=
XIANYU_GUANJIA_AppSecret=
XIANYU_GUANJIA_TARGET_USERNAME=
XIANYU_GUANJIA_TARGET_USER_ID=
```

该文件只留在本地，Git 更新不会传输它。改完配置后重建并启动服务。管理员在“商品资料”点击“增量同步全部店铺”。首次扫码前可直接在默认工作区操作。客服暂停或登录过期也可同步。已绑定的工作区须与配置的目标店铺一致。使用 AI 自动回复时再核对账号连接状态，按需扫码并手动启动客服。首次建档按管家商品读取详情，后续复用已保存的归属和资料。只有目标店铺在售商品供客服使用。店铺授权到期或凭据异常时，请先检查授权再手动重试。商品同步不会切换到原闲鱼商品接口。

## 日常启动、更新和停止

在运行副本目录执行：

```powershell
# 启动已有容器，不重新构建
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-DockerDesktop.ps1 -Start

# 拉取远程 main，重新构建并启动，随后合并已配置的私有 FAQ
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-DockerDesktop.ps1 -Update

# 停止项目容器，保留数据和配置
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-DockerDesktop.ps1 -Stop
```

双击 `Start-DockerDesktop.cmd` 打开菜单，选择 1 启动、2 更新并启动、3 停止项目。启动器在 PowerShell 退出后显示结果，按回车关闭。停止操作不会删除容器数据或关闭 Docker Desktop；重新启动后需手动开启客服。脚本会等待 Docker Desktop 引擎就绪；如尚未运行，请先打开 Docker Desktop。更新要求 Git 的 `main` 分支、受信任的 origin、没有已跟踪文件的未提交修改，并只允许 fast-forward；出错时保留现有配置和数据，不强制覆盖。工作台浏览器自动打开，可加 `-NoBrowser`；自动化调用加 `-NoPause`。首次更新时，若尚无同步配置且项目内存在 `deployment-assets/customer-faq-updates.json`，自动配置并同步到 `default` 账户。若资料在其他位置或店铺不是 `default`，使用 `-FaqSource` 和 `-AccountKey` 指定；以后自动沿用已保存的配置。

如需仅重建本地当前代码（不拉取）：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-DockerDesktop.ps1 -Build`。查看状态：

```powershell
docker --context desktop-linux compose --env-file config/customer.env -f compose.customer.yml -f compose.desktop.yml ps
```

不要执行 `docker compose down -v`、删除数据卷、覆盖主密钥或重置已有管理员。

## 更新时 Git 报对象损坏

如果更新显示 `inflate: data stream error`、`unable to unpack` 或 `unable to read`，在**原 Windows 部署目录**双击 `Start-DockerDesktop.cmd`，选择 **4**。该操作把官方 main 分支克隆到 `%LOCALAPPDATA%\XianyuCS\project` 并检查 Git 对象，复制原有的 `config/customer.env`、已保存的 Windows 管理员凭据、FAQ 同步配置和 `deployment-assets`。原目录保留本地改动及历史文件，已存在的恢复目录会提示人工核对。

打开新目录后，双击其中的 `Start-DockerDesktop.cmd`，选择 **2**，在同一 Docker Desktop 引擎上重建并复用原数据卷。以后在该目录更新。已配置的 FAQ 会继续使用保存的路径，请保留对应的私有文件。

## 已有数据迁移

原 WSL Engine 的 `xianyu-intelligent-cs_customer-data` 与 Docker Desktop 的同名卷属于不同 daemon。旧账号、商品、FAQ、聊天和模型密钥都在旧卷；`config/customer.env` 的主密钥也必须配套。只复制源码或重新导入 Excel 不等于迁移。

由 Windows Agent 在用户指定迁移目标后执行：先确认旧、新 context 和项目，停止旧客服并停止旧容器；保留旧卷、旧配置与 `.local/windows-admin.json`，离线备份卷和这两份私有文件并验证备份可读。只在确认 Desktop 目标卷为空且没有需要保留的部署后，恢复备份，保留目录权限及原加密主密钥和管理员凭据。不要把任何备份放入 Git、公开路径或发到聊天。确认两边不会同时连接同一闲鱼号，检查本地管理员、知识库和模型配置；旧 Cookie 是否有效须由用户自行核验或重新扫码。迁移需要一次访问旧环境，完成后日常启动不依赖旧 WSL 发行版。

已有卷而找不到原 `config/customer.env` 时脚本会停止，不会自动生成替代密钥。目标已经有数据或凭据不匹配时，不要覆盖或重置，先保留双方数据并确认迁移方案。

## Mac 开发与 Windows 更新

Mac 上在正式代码的干净 Git 分支开发并验证，然后推送公开仓库的 `main`。未读消息同步实验及真实 FAQ、Excel、凭据、聊天数据只保存在本地，不进入公开提交。Windows 在实际部署目录运行 `Start-DockerDesktop.ps1`，选择 2 更新代码、重建并启动；如果脚本检测到代码修改或 Git 异常，先保留现场并排查，不强制覆盖本地文件。

## Windows Agent 验收

检查 Docker Desktop context、Linux 容器模式、脚本的退出码、Compose 服务状态和工作台本地 HTTP 响应。只检查必要的知识库状态和本地只读试答；不要自动扫码、同步商品、启动客服或向买家发消息。检查已有卷和秘钥是否保留，向用户报告运行目录、实际 context、访问地址、已完成检查及尚需用户处理的事项，不输出凭据、业务问答或聊天内容。
