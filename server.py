import asyncio

from server.app import parse_args, run_server


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run_server(args.host, args.port))
