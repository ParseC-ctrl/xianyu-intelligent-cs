# xianyu-intelligent-cs 开发与部署入口

Windows 默认部署使用 Docker Desktop 的 Linux 容器和 Windows PowerShell；先读 `WINDOWS-DEPLOYMENT.md`、`SOURCE-REVISION.txt`、`docs/CUSTOMER-KNOWLEDGE.md`，确认 Docker Desktop 环境与已有数据后部署。旧版 WSL 原生 Engine 部署说明保留在 `WINDOWS-DEPLOYMENT-WSL.md`。日常启动不依赖进入 WSL，Docker Desktop 底层后端可根据系统选择 Hyper-V 等受支持方案。

- 使用 `desktop-linux` context、`compose.customer.yml` 和 `compose.desktop.yml`，不要误用通用 Compose 或未知 daemon。运行副本使用本地 Windows 文件系统，保留已有数据卷和密钥。
- 原 WSL Engine 和 Docker Desktop 的卷独立。迁移前盘点、停止旧客服、备份原卷和主密钥，并核验目标卷为空；不要自动覆盖已有部署或并行连接同一账号。迁移工作需读取旧环境，完成后启动无需依赖旧发行版。
- 当前共享目录是后续开发和升级的主目录，统一名称 `xianyu-intelligent-cs`；远程为公开源码仓库 `ParseC-ctrl/xianyu-intelligent-cs`，通过 HTTPS 管理。保留 GPL-3.0-only 及上游署名。不要用上游源码覆盖定制功能。
- 在主目录修改并提交源码，Windows 运行副本从同一版本部署，不维护另一套分叉代码。离线包不带 Git 历史；需要 Git 管理时使用本项目仓库。业务 Excel、真实 FAQ、凭据和运行数据禁止提交远程。
- 检查是否已有同名 Compose 项目及数据卷，保留已有数据。不要 `down -v`，不要删数据库、重新生成已有主密钥或擅自重置管理员密码。
- 本包没有 Mac 的 Cookie、API Key、管理员密码、加密主密钥、Colima DNS 覆盖、数据库或聊天记录。真实 Excel 和店铺 FAQ 只存在使用者本地目录，禁止进入公开仓库、历史提交、Release、Actions 附件或截图。部署生成 Windows 自己的配置和管理员凭据。
- 全新 Desktop 部署使用 `Start-DockerDesktop.ps1 -Initialize -Build`；准备了私有资料后可加 `-SeedKnowledge`，仅向空知识库导入资料。凭据保存在 `.local/windows-admin.json`，不把明文密码或模型 Key 放入日志、Git、对话报告。
- 如果已有管理员而凭据不匹配，保留文件与卷并说明需要现有管理员凭据，不绕过登录或重置数据。
- 先完成本地健康检查、知识查询、账号页和配置读取验收。不要自动开始闲鱼客服、扫码、同步商品或发送买家消息。需要真实账号验证时由用户扫码。
- 用户在 Windows 配置 DeepSeek Key。客服试答明确“仅试答，不发送闲鱼”后才可按用户授权运行模型测试。首次只使用测试账号；同一个账号不要在 Mac/Windows 同时运行客服。
- 正常续期已有调度。账号页轮询只能读本地 `/api/bot/status`，不得用额外闲鱼请求做保活或探测。
- 常规可逆的安装、初始化、检查可持续执行。需要用户真实扫码、模型 Key、Windows 管理员权限或重启时，说明具体缺失项，并继续能独立完成的步骤。不要把“容器启动成功”当作账号与自动回复都已验收。
- 收尾报告 Docker context、项目实际路径、Compose 状态、访问地址、凭据文件位置、已完成/未完成检查和必须由用户处理的事项。不要声称已在真实 Windows 上通过了本包尚未执行的检查。

- 客服面向买家的转接提示统一使用“我看看哈”，不出现人工客服、转人工、待处理队列等系统术语；后台接管和状态功能保留，商品材质名称不得因此误改。语气轻快亲切，区分致谢、确认与“那好吧”等接受情绪，避免冷淡收尾、重复规则和催单。

- 公开源码只使用合成测试数据。修改后运行 tests/public-data-contract.py；不要推送私有归档分支、使用 git push --all/--mirror，或公开本地业务迁移包。

- 已配置 `.local/faq-sync.json` 的部署通过 `Start-DockerDesktop.ps1`（旧 WSL 部署通过 `scripts/customer.sh start`）自动同步私有 FAQ；源文件按 ID 管理对应条目，其他已有问答必须保留。源文件不可用时不得静默跳过或把同步失败报告为部署成功；不得自动恢复接管会话或将真实政策移入公开仓库。

- 客服专用模式仅手动同步商品资料，历史定时配置不得继续提交任务。账号授权与客服启停分开：扫码成功不自动启动客服，最近授权时间不冒充令牌续期时间。

## 实验功能发布限制

未读会话同步和读取平台聊天历史属于本地实验，未经用户另行明确授权，不得进入正式分支或 Windows 更新。发布时从远程正式版本移植已验收的修复，检查最终 diff 及新增提交历史，禁止整段合入包含实验代码的本地开发分支。真实会话测试数据仅私有保存。
