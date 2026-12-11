# 平台知识包

本目录由维护者根据源码和已核对资料维护，不接收聊天自动改写。资料描述平台结构与操作含义，不能证明当前设备或服务状态。真实 DeepSeek API 仍按用户决定关闭。

## 运行方式

`agent/service.initialize()` 在每个新 AgentRun 中自动加载 `platform_profile`，再按本次问题的中英俄关键词最多选择两个详细主题。每次加载只读取白名单资料及其限定来源指纹，不遍历仓库，不读取私有配置或日志。支持中文、英语、俄语；语言沿用页面设置，不自动检测用户输入。

目录内容为：平台概要、页面导航、数据字典、预测流程、计算任务、故障排查。第一版是固定主题关键词检索，没有向量库、嵌入模型或微调。它不替代事件、测量、预测和作业工具。现已补充受限系统状态和错误摘要工具；查询已有心跳与失败类别，不读取原始日志。当前工具集为operator-tools-v3-rootcause。

自动加载明确保存为 `kind=context, tool_name=platform_knowledge` 的步骤及证据，不计作模型发起的工具调用。上下文包含知识版本、清单SHA、文档SHA、来源文件名和捕获时间；同一任务续跑保持原快照，新任务重新读取当前版本。旧任务通过原有证据接口可追溯，不依赖磁盘上仍保留旧版本文件。

引用格式为 `step` 加 `data.documents[index].facts.fact_name`。版本、SHA、来源文件名和整段对象不可作为回答事实的引用路径。数值和单位校验保持原规则，文本中的数字不会成为可用的测量数值证据。上述检查验证结构与字段支持性，不证明模型的语义结论正确。

## 预算与不一致处理

本地文档单文件最多32KiB；每次实际装入的知识上下文最多12KiB，仍受整个任务原有48KiB输入上限约束。超过上限不静默截掉必需知识。

文档与指纹不一致、来源变动、文件缺失或工具集版本不符时，任务在模型请求前失败，错误码包括 `knowledge_hash_mismatch`、`knowledge_source_changed`、`knowledge_unavailable`、`knowledge_invalid`。不自动刷新哈希来掩盖过期资料。维护者应先对照变动源文件重新审核知识。

从项目根目录检查：

```powershell
.\.venv\Scripts\python.exe scripts/update_agent_knowledge.py
```

审核并备份修改后，使用**新的**知识版本和实际审核日期刷新清单，再运行上面的只读检查：

```powershell
.\.venv\Scripts\python.exe scripts/update_agent_knowledge.py --write --version platform-2026-10-24.1 --reviewed-on 2026-10-24
```

这里的日期是命令用法示例，不表示已完成后续日期审核。变更内容或来源却继续使用同一版本会被拒绝。新增受控文档/来源需同时审核 loader 的白名单。

## 验证与边界

隔离SQLite测试 `assistant.knowledge` 覆盖新会话装载、三语、主题选择、来源漂移、快照版本、权限、数字/单位与元数据引用限制。不得在默认主数据库上直接运行测试，按项目验证记录设置明确隔离环境。

实际聊天浏览器验证可从项目根目录运行：

```powershell
.\.venv\Scripts\python.exe scripts/verify_agent.py --knowledge-browser --output tmp/knowledge-browser-new-run
```

输出目录必须不存在。它使用新临时库、合成账号、随机本机端口与固定假客户端，验证普通页面机器人内提问、三语资料显示和知识证据展开；不消耗DeepSeek额度，不证明真实模型理解效果。

用户可双击根目录“启动Agent离线演练.cmd”，打开右下角机器人，输入“这个系统做什么？”、“预测数据从哪里来？”或“预测不更新应该查哪里？”。这些是固定离线机制示例；任意提问与真实推理质量仍需后续授权真实联调验证。
