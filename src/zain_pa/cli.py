"""zain-pa [serve|web|login|check|config]

  serve   local MCP server for Claude Desktop (stdio)
  web     hosted MCP connector (Render); see README
"""

from __future__ import annotations

import json
import os
import shutil
import sys


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "serve":
        from .server import run

        run()
    elif cmd == "web":
        from .web import serve

        serve()
    elif cmd == "login":
        from .auth import login, token_path

        login()
        print(f"Signed in. Token saved to {token_path()}")
    elif cmd == "check":
        from . import classroom as cr
        from .auth import classroom_service

        print(cr.list_classes(classroom_service()))
    elif cmd == "config":
        exe = shutil.which("zain-pa") or os.path.abspath(sys.argv[0])
        print(json.dumps({"mcpServers": {"zain-pa": {"command": exe, "args": ["serve"]}}}, indent=2))
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
