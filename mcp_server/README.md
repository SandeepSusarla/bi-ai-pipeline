# MCP server: ask the marts from Claude Desktop or Claude Code

[MCP](https://modelcontextprotocol.io) (Model Context Protocol) is a standard way to give an AI app a tool. The app starts
this program on your own machine and talks to it over stdin and stdout, so no port is open.

| Tool | What it does | Costs |
|------|--------------|-------|
| `ask_marts` | Question in, reviewed answer out: the same path as the Streamlit app | about 4 Claude calls |
| `query_marts` | Runs a SELECT that the client wrote, after the guard and the reviewer accept it | 1 Claude call |
| `describe_marts` | Tables, columns and metric definitions | nothing |

It is read-only: the Snowflake user `ASKDATA_SVC` has the role REPORTER only, and `apps/ask_data/guard.py` refuses anything
but one SELECT on `ANALYTICS.MARTS`. Spending stops at $0.50 per start (`MCP_LIMIT_USD` in `.env` changes that).

**A limit to know:** with `query_marts`, Claude Desktop writes the final text itself. Our reviewer sees the SQL and the result,
not that text. Use `ask_marts` when the wording must be checked too.

## Before you start
The app must work first: `infra/snowflake/15` has run, `.env` has the `ASK_SNOWFLAKE_*` lines and `ANTHROPIC_API_KEY`, and
`make dbt-parse` has written the manifest.

## Claude Desktop on Windows, project in WSL
1. In Claude Desktop: **Settings > Developer > Edit Config**. It opens `claude_desktop_config.json`.
2. Add this. Replace `<you>` with your WSL user name, and `Ubuntu` if `wsl -l` shows another name:
   ```json
   {
     "mcpServers": {
       "olist-marts": {
         "command": "wsl.exe",
         "args": [
           "-d", "Ubuntu",
           "--cd", "/home/<you>/projects/bi-ai-pipeline",
           "/home/<you>/.local/bin/uv", "run", "--no-sync", "python", "-m", "mcp_server.server"
         ]
       }
     }
   }
   ```
3. Quit Claude Desktop from the system tray and start it again. The tools appear in the chat's tools menu.
4. Ask: *"Use olist-marts: what was the on-time delivery rate in November 2017?"*

No key goes into this file: the server reads `.env` in the project folder.

## Claude Code
```bash
claude mcp add olist-marts -- uv run --no-sync python -m mcp_server.server
```
Run it in the project folder. `/mcp` shows whether it is connected.

## If it doesn't work
- **"Server disconnected":** run `make mcp` in WSL. It should wait silently; an error shows the cause. Stop it with Ctrl+C.
- **`uv: not found`:** use the full path from `which uv`.
- **"... is not set":** that line is missing in `.env`.
