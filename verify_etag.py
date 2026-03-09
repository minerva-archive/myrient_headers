#!/usr/bin/env python3
# fetch a file from an url and compare the ETAG vs its MD5SUM
# it'll print if it matches or not, ignoring quotes around etag
# it streams into memory, so don't use on massive files.
import sys
import hashlib
import urllib.request
from urllib.parse import urlparse
from posixpath import basename

if len(sys.argv) != 2:
    print(f"Usage: {sys.argv[0]} <url>", file=sys.stderr)
    sys.exit(1)

url = sys.argv[1]

with urllib.request.urlopen(url) as response:
    etag = response.headers.get("ETag", "")
    final_url = response.url
    data = response.read()

md5 = hashlib.md5(data).hexdigest()
filename = basename(urlparse(final_url).path) or basename(urlparse(url).path)
match = etag.strip('"') == md5

print(f"URL:      {url}")
print(f"File:     {filename}")
print(f"ETag:     {etag or '(none)'}")
print(f"MD5:      {md5}")
print(f"Match:    {'yes' if match else 'no'}")
