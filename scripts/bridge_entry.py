import argparse
import asyncio
import multiprocessing
import sys

if __name__ == '__main__':
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--profile')
    target.add_argument('--url', help='HTTP MCP server URL; enroll in the browser without a registration GUI')
    args = parser.parse_args()
    from windows_computer_mcp.bridge import run
    from windows_computer_mcp.connector import run_url
    try:
        asyncio.run(run_url(args.url) if args.url else run(args.profile))
    except Exception:
        print('MCP connection failed. Check the server and Windows login session, then reconnect.', file=sys.stderr)
        raise SystemExit(1)
