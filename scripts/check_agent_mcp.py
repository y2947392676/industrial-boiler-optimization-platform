"""Exercise the actual official MCP stdio protocol on an explicit fixture DB."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters,stdio_client

ROOT=Path(__file__).resolve().parents[1]


async def check(database,output):
    path=database.resolve()
    if not path.is_file() or path==ROOT/'backend/db.sqlite3' or 'implementation' not in path.parts:
        raise ValueError('Only an existing implementation fixture database is accepted')
    env=os.environ.copy()
    env.update(BOILER_DATABASE_PATH=str(path),BOILER_RUNTIME_DIR=str(output.parent/'mcp-run'),
               BOILER_ASSISTANT_CONFIG=str(output.parent/'no-provider.json'),BOILER_SECRET_KEY=secrets.token_urlsafe(64))
    proof={'transport':'actual MCP stdio','scope':'isolated fixture; no LLM','checks':[]}
    params=StdioServerParameters(command=sys.executable,args=[str(ROOT/'tools/mcp_server/server.py')],env=env,cwd=str(ROOT))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            tools=await client.list_tools()
            names={t.name for t in tools.tools}
            assert names=={'list_events','get_event_evidence','get_measurements','get_forecast_status'}
            proof['checks'].append('read-only tool list')
            for name,args in [('list_events',{}),('get_event_evidence',{'event':'rule:1'}),
                              ('get_measurements',{'point_id':1,'start_index':110,'count':12}),('get_forecast_status',{'point_id':1})]:
                result=await client.call_tool(name,args)
                assert not result.is_error,(name,result)
                proof['checks'].append('call '+name)
            result=await client.call_tool('propose_simulation',{'scenario':'surge','demand_scale':1,'seed':42,'horizon':30})
            assert result.is_error
            proof['checks'].append('proposal rejected')
    proof['status']='passed';output.write_text(json.dumps(proof,indent=2),encoding='utf-8')
    print('MCP protocol checks:',len(proof['checks']))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--database',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();anyio.run(check,args.database,args.output.resolve())
