#!/bin/python3
import asyncio
from ipaddress import IPv4Address, IPv6Address, ip_address
from os import getenv
from socket import AF_INET, AF_UNSPEC, SOCK_STREAM, getaddrinfo, has_ipv6
from urllib.request import urlretrieve as download

from dns import asyncquery, message, rdatatype

import constants

type IP = IPv4Address | IPv6Address
type IPList = list[IP]


def is_ip(val: str) -> bool:
  try:
    ip_address(val)
    return True
  except ValueError:
    return False


def is_global_ip(ip: IP) -> bool:
  if isinstance(ip, IPv6Address):
    if ip.ipv4_mapped is not None:
      return False
  return ip.is_global


async def get_resolver_ip(
    target: str,
    af: int = AF_UNSPEC,
    timeout: float = 10.0,
) -> str | None:
  try:
    _, writer = await asyncio.wait_for(
        asyncio.open_connection(
            host=target,
            port=853,
            family=af,
            happy_eyeballs_delay=0.25,
        ),
        timeout=timeout,
    )
    ip = writer.get_extra_info('peername')[0]
    writer.close()
    await writer.wait_closed()
    return ip
  except Exception:
    return None


async def resolve_resolvers(
    resolvers: dict[str, list[str]],
) -> list[tuple[str, str]]:
  filter_ipv6 = not has_ipv6 or getenv('GITHUB_ACTIONS') == 'true'
  if filter_ipv6:
    print('Disabling IPv6...')

  af = AF_INET if filter_ipv6 else AF_UNSPEC

  targets = [
      target
      for targets in resolvers.values()
      for target in targets
  ]

  print('Processing DoT resolvers...')

  ips = await asyncio.gather(
      *(get_resolver_ip(target, af=af) for target in targets)
  )

  return [
      (ip, target)
      for ip, target in zip(ips, targets)
      if ip is not None
  ]


async def get_ip_fetcher():
  from yaml import load
  try:
    from yaml import CLoader as Loader
  except ImportError:
    from yaml import Loader

  # load resolvers from dns_resolvers.yaml
  with open(constants.DNS_RESOLVER_LIST_PATH, mode='r', encoding='utf-8') as resolvers_file:
    dns_resolvers: dict[str, list[str]] = load(resolvers_file, Loader=Loader)

  resolvers = await resolve_resolvers(dns_resolvers)
  print(f'Loaded {len(resolvers)} DoT resolvers.')

  # Limit concurrent connections so 660 domains * 27 resolvers don't exhaust file descriptors
  sem = asyncio.Semaphore(512)

  async def query_resolver(
      ip: str,
      hostname: str,
      dns_msg: message.QueryMessage,
  ) -> list[IP]:
    async with sem:
      try:
        response = await asyncquery.tls(
            q=dns_msg,
            where=ip,
            server_hostname=hostname,
            timeout=10.0,
        )
        return [
            ip_address(rdata.to_text())
            for rrset in response.answer
            if rrset.rdtype in (rdatatype.A, rdatatype.AAAA)
            for rdata in rrset
        ]
      except Exception:
        return []

  # make ip_fetcher
  async def ip_fetcher(domain: str, query: str, ipList: IPList):
    dns_msg = message.make_query(domain, query)
    results = await asyncio.gather(
        *(query_resolver(ip, hostname, dns_msg) for ip, hostname in resolvers)
    )

    merged_ips = list({
        ip
        for resolver_ips in results
        for ip in resolver_ips
        if is_global_ip(ip)
    })

    print(domain, 'IN', query, merged_ips)
    ipList += merged_ips

  return ip_fetcher


def read_ips(
  ipv4List: list[IPv4Address] = [],
  ipv6List: list[IPv6Address] = []
) -> tuple[list[IPv4Address], list[IPv6Address]]:
  ipv4Set: set[IPv4Address] = set(ipv4List)
  ipv6Set: set[IPv6Address] = set(ipv6List)

  with open(constants.IPv4_LIST_PATH, mode='r', encoding='utf-8') as f:
    for ip in f.readlines():
      ip = ip.strip()
      try:
        ip = ip_address(ip)
        if ip.is_global:
          ipv4Set.add(ip)
      except ValueError:
        if ip != '':
          print(f'{ip} is not a valid IPv4 address!')

  with open(constants.IPv6_LIST_PATH, mode='r', encoding='utf-8') as f:
    for ip in f.readlines():
      ip = ip.strip()
      try:
        ip = ip_address(ip)
        if ip.is_global:
          ipv6Set.add(ip)
      except ValueError:
        if ip != '':
          print(f'{ip} is not a valid IPv6 address!')

  return list(ipv4Set), list(ipv6Set)


def download_youtubeparsed():
  url = 'https://raw.githubusercontent.com/nickspaargaren/no-google/master/categories/youtubeparsed'
  download(url, '.youtubeparsed')


def get_coroutines(
  ipv4List: list[IPv4Address],
  ipv6List: list[IPv6Address],
        ip_fetcher):

  coroutines = []

  with open('.youtubeparsed', mode='r', encoding='utf-8') as f:

    for url in f.readlines():
      url = url.strip()

      if url == '':
        continue

      if url.startswith('#'):
        continue

      coroutines.append(ip_fetcher(url, 'A', ipv4List))
      coroutines.append(ip_fetcher(url, 'AAAA', ipv6List))

  return coroutines


def write_ips(ipv4List: list[IPv4Address], ipv6List: list[IPv6Address]):
  ipv4List = list(filter(is_global_ip, ipv4List))
  ipv6List = list(filter(is_global_ip, ipv6List))

  ipv4List.sort()
  ipv6List.sort()

  with open(constants.IPv4_LIST_PATH, mode='w', encoding='utf-8') as f:
    f.write('\n'.join(map(str, ipv4List)) + '\n')

  with open(constants.IPv6_LIST_PATH, mode='w', encoding='utf-8') as f:
    f.write('\n'.join(map(str, ipv6List)) + '\n')


async def launch():
  # make a list of ips
  ipv4List, ipv6List = read_ips()

  # count and remember the number of previous entries
  previousIpv4s = len(ipv4List)
  previousIpv6s = len(ipv6List)

  # download youtubeparsed
  download_youtubeparsed()

  # get ip fetcher
  ip_fetcher = await get_ip_fetcher()

  # get coroutines
  coroutines = get_coroutines(ipv4List, ipv6List, ip_fetcher)

  # wait for coroutines to finish
  await asyncio.gather(*coroutines)

  # de-duplicate list entries
  ipv4List = list(set(ipv4List))
  ipv6List = list(set(ipv6List))

  # calculate and print changes
  print(f'Read {previousIpv4s} ipv4\'s from {constants.IPv4_LIST_PATH}')
  print('Number of new ipv4 addresses found:', len(ipv4List) - previousIpv4s)
  print(f'Read {previousIpv6s} ipv6\'s from {constants.IPv6_LIST_PATH}')
  print('Number of new ipv6 addresses found:', len(ipv6List) - previousIpv6s)

  # read ips again (resolves some errors)
  ipv4List, ipv6List = read_ips(ipv4List, ipv6List)

  # now write the ips in files
  write_ips(ipv4List, ipv6List)


def main():
  asyncio.run(launch())


if __name__ == '__main__':
  main()
