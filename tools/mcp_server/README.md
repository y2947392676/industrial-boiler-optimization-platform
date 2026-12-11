# Boiler public evidence MCP

本机stdio服务，使用官方Python MCP SDK；当前锁定版本见requirements.lock.txt。

仅开放list_events、get_event_evidence、get_measurements、get_forecast_status。拒绝live来源；replay还须有管理员明确设置的metadata.public_agent_evidence=true，不能把所有历史回放都视为可公开。不继承网页登录身份；不提供get_job、提议、确认、会话或模型调用。不启动平台其他进程，不打开网络监听，不向其他助手自动登记。

运行：使用本项目`.venv/Scripts/python.exe`执行本目录`server.py`。由调用它的本机MCP客户端建立stdio通道；日志不写stdout。正常平台数据库配置仅由服务端读取，不能向客户端提供密码或配置文件。

协议验证入口为项目`scripts/check_agent_mcp.py --database <隔离SQLite路径> --output <结果JSON路径>`；该入口要求明确隔离路径，会拒绝项目主SQLite路径。测试不调用任何模型。

客户端连接工具输出可能进入客户端的模型上下文；本服务不等于授权向第三方模型发送工厂live数据，当前仅开放公开/历史/仿真读取。
