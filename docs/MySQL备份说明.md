# MySQL 备份、恢复与运行边界

更新：2026-10-09。本文说明已实现的本地 SQLite/MySQL 运行支持；不代表工厂部署、现场数据接入或生产恢复演练已经完成。

## 备份

管理员在系统设置中创建备份，或从项目目录执行：

```powershell
.\.venv\Scripts\python.exe backend/manage.py backup_database
```

命令使用当前 Django 数据库配置。SQLite 保存 `.sqlite3` 在线快照；MySQL 使用安装在本机的 `mysqldump` 保存 `.sql`。默认输出到项目 `backups`，同时生成 SHA256 清单和校验记录。`--directory` 可指定其他备份目录。

MySQL 工具优先使用 `BOILER_MYSQL_BIN` 指定的目录，其次查找 PATH，再查找 Windows 的标准 MySQL 安装目录。非标准安装可以在启动环境中设置，例如：

```powershell
$env:BOILER_MYSQL_BIN='C:/Program Files/MySQL/MySQL Server 8.4/bin'
```

连接口令不进入命令行、子进程环境变量、日志或 API 返回值。短期客户端配置文件位于临时目录，Windows 使用仅文件所有者和 SYSTEM 可访问的受保护 ACL，其他系统使用 0700 目录 / 0600 文件；执行结束或失败后清理。备份 SQL 本身含业务记录，应按敏感业务资料保管。

MySQL 使用 `--single-transaction --quick` 对 InnoDB 表导出一致性快照，不锁定业务表。备份期间不得运行表结构迁移；非 InnoDB 表不在此一致性保证范围。备份包括本应用数据库的表结构和数据，不包括 MySQL 用户与授权、触发器、存储过程、事件、模型文件、原始数据文件或本地密钥。

## 校验含义

SQLite 校验包括文件哈希、SQLite 完整性和表记录数。MySQL 校验包括命令成功、dump 完成标记、表清单与文件 SHA256；返回 `verification: checksum` 和 `restore_tested: false`，不会把文件校验称为一次恢复演练。健康接口读取已记录的校验状态，不在每次轮询时扫描完整备份。

代码测试已在独立 MySQL 测试库完成一次实际导出、修改记录、恢复及中文/俄文 JSON 对照。该测试证明当前工具链的基本恢复流程能运行，不能替代以后每一份业务备份的定期恢复演练。

## 恢复

恢复会替换同名表的内容，必须有明确恢复意图，并先停止本项目网页服务和 worker：

```powershell
.\Stop-Demo.ps1
.\.venv\Scripts\python.exe backend/manage.py backup_database --restore 'backups/实际备份文件名.sql' --destination boiler_platform
```

必须把示例文件名换成实际备份。`--destination` 必须严格等于当前配置的数据库名称，且备份清单中的库名一致。MySQL 恢复仅接受当前项目配置备份目录及其 `pre-restore` 子目录中的 SQL，不接收任意下载文件或其他数据库的 dump。恢复账号应保持仅本项目库权限。

工具会检查本地网页端口、守护进程锁和 worker 锁，先在 `backups/pre-restore` 保留恢复前的数据。目标库若存在快照没有的额外表，会停止并要求人工处理，不静默留下混合版本。成功后重新连接并检查表清单、统计记录数。

**MySQL 的表结构恢复不是事务操作。** 中途失败时数据库可能只有部分内容，命令会报错并保留恢复前备份。此时应保持服务停止，排查后显式恢复，不能把报错当成自动回滚成功。成功恢复之后再启动平台，检查登录、历史实验、运行数据及任务状态。

## 锁和扩展边界

worker 锁按数据库类型、服务器、端口和库名区分，不包含账号或口令；SQLite 保留升级前的锁名。守护进程状态显示 MySQL 服务地址，不把库名解释成 SQLite 文件路径。

当前 worker 仍是**单台主机、单 worker**设计。更换 MySQL 不会自动提供多主机任务调度。若以后多台应用服务器共用一个数据库，需要增加数据库级租约/分布式队列及对应的恢复协调。
