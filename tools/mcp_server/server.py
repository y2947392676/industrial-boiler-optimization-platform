"""Local stdio MCP adapter. Only public read tools; no assistant/provider startup."""
import json
import os
from pathlib import Path
import sys
import anyio

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
import django
django.setup()
from django.db import close_old_connections,connections
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp import types
from assistant.agent.registry import TOOLS,execute
from assistant.agent.policy import ToolContext,AgentError

ALLOWED=('list_events','get_event_evidence','get_measurements','get_forecast_status')


async def list_tools(context,params):
    return types.ListToolsResult(tools=[types.Tool(name=name,description=TOOLS[name].description,inputSchema=TOOLS[name].schema,
        annotations=types.ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False)) for name in ALLOWED])


def invoke(name,args):
    close_old_connections()
    try:
        if name not in ALLOWED:raise AgentError('permission_denied',403)
        return execute(name,args,ToolContext(public_only=True))
    finally:connections.close_all()


async def call_tool(context,params):
    try:
        payload=await anyio.to_thread.run_sync(invoke,params.name,params.arguments or {})
        return types.CallToolResult(content=[types.TextContent(type='text',text=json.dumps(payload,ensure_ascii=False,allow_nan=False))],structuredContent=payload)
    except Exception as exc:
        code=exc.code if isinstance(exc,AgentError) else 'tool_unavailable'
        return types.CallToolResult(content=[types.TextContent(type='text',text=json.dumps({'error':code}))],isError=True)


async def main():
    server=Server('boiler-public-evidence',version='1.0.0',on_list_tools=list_tools,on_call_tool=call_tool,
                  get_tool_input_schema=lambda name:TOOLS[name].schema if name in ALLOWED else None)
    async with stdio_server() as (read,write):
        await server.run(read,write,server.create_initialization_options())


if __name__=='__main__':anyio.run(main)
