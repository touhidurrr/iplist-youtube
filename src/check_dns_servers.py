import asyncio

from yaml import load

import constants

try:
  from yaml import CLoader as Loader
except ImportError:
  from yaml import Loader


async def check_dns_ip(group, resolver):
  try:
    conn = asyncio.open_connection(resolver, port=853)
    _, out = await asyncio.wait_for(conn, timeout=10)
    out.close()
    await out.wait_closed()
    print(f'✅ {resolver} ({group})')
  except Exception as e:
    print(f'❌ {resolver} ({group}), Error: {e}')


async def launch():
  with open(constants.DNS_RESOLVER_LIST_PATH, mode='r', encoding='utf-8') as f:
    resolver_groups = load(f, Loader=Loader)

  tasks = [
      check_dns_ip(group, resolver)
      for group, resolvers in resolver_groups.items()
      for resolver in resolvers
  ]

  await asyncio.gather(*tasks)


def main():
  asyncio.run(launch())


if __name__ == "__main__":
  main()
