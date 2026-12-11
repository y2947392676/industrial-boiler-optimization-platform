# Local read-only MCP server

This is the stdio service, using the official Python MCP SDK; the current lock version is available in requirements.lock.txt.

Open only list_events, get_event_vidence, get_measurements, get_forecast_status. Rejecting the source of the live; Replay must also have a set-up metadata.public_agent_vidence=true set by the administrator, not all historical replays can be considered public.(a) Not inherit the identity of the web page login; No Get_job, proposal, confirmation, session or model call is provided. Do not start any other Platform processes, do not open the network listening, and do not automatically register with other assistants.

Operation: use of this project `.venv/Scripts/python.exe` Execute this Directory `server.py`. Creates the stdio channel by calling its own MCP client; the log does not write stdout. The normal platform database configuration is read only by the service side and does not provide a password or configuration file to the client.

Protocol validation portal is a project `scripts/check_agent_mcp.py --database <隔离SQLite路径> --output <结果JSON路径>`. The test does not call any models.

Client connection tool output may enter the context of the client's model; this service does not authorize the sending of plant live data to a third-party model and is currently open for public/historical/image reading only.
