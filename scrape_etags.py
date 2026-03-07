#!/usr/bin/env python3

# This script recursively crawls a directory listing URL, collects ETag headers from files, and saves the results to a CSV file.
# Usage:
#   python3 scrape_etags.py [root_url] -o output.csv -w 8
#
#  The script uses a ThreadPoolExecutor to perform concurrent HEAD requests for files, and includes error handling and retries.
#  It also normalizes URLs and constrains traversal to the same host and /files subtree to avoid crawling unrelated links.
#  The output CSV includes columns for the original URL, final URL after redirects, ETag value, content length, last modified date, content type, and HTTP status code.
#  Note: This script relies on the structure of directory listings and may need adjustments for different server configurations or listing formats.

# Originally drafted by ChatGPT as a proof of concept based on the user's request to scrape ETag headers from a directory listing URL recursively.  

import csv
import sys
import time
import socket
import argparse
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, unquote
from urllib.request import (
    Request,
    build_opener,
    HTTPRedirectHandler,
    HTTPSHandler,
    HTTPHandler,
)
from urllib.error import HTTPError, URLError
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

DEFAULT_ROOT = "https://myrient.erista.me/files"
USER_AGENT = "etag-recursive-scraper/1.0 (+python stdlib)"
TIMEOUT = 30


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        href = dict(attrs).get("href")
        if href:
            self.links.append(href)


def normalize_url(url: str) -> str:
    """
    Normalize URLs a bit so our visited sets are cleaner.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path or "/"
    query = parts.query
    return f"{scheme}://{netloc}{path}" + (f"?{query}" if query else "")


def strip_etag(etag: str | None) -> str | None:
    if not etag:
        return None
    etag = etag.strip()
    if etag.startswith("W/"):
        etag = etag[2:].strip()
    if len(etag) >= 2 and etag[0] == '"' and etag[-1] == '"':
        etag = etag[1:-1]
    return etag


def same_tree(url: str, root: str) -> bool:
    """
    Keep traversal constrained to the same host + /files subtree.
    """
    u = urlsplit(url)
    r = urlsplit(root)
    if u.scheme not in ("http", "https"):
        return False
    if u.netloc.lower() != r.netloc.lower():
        return False
    return u.path == r.path or u.path.startswith(r.path.rstrip("/") + "/")


def make_opener():
    return build_opener(HTTPRedirectHandler(), HTTPHandler(), HTTPSHandler())


def http_get_text(opener, url: str, timeout: int = TIMEOUT) -> str:
    req = Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    with opener.open(req, timeout=timeout) as resp:
        ctype = resp.headers.get("Content-Type", "")
        if "text/html" not in ctype and "text/plain" not in ctype:
            # Directory listings are usually HTML, but some servers may serve plain text.
            pass
        return resp.read().decode("utf-8", errors="replace")


def head_file(opener, url: str, timeout: int = TIMEOUT):
    """
    HEAD the original URL; urllib will follow redirects.
    Returns metadata from the final response.
    """
    req = Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
    with opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        headers = resp.headers
        return {
            "url": url,
            "final_url": final_url,
            "etag": strip_etag(headers.get("ETag")),
            "content_length": headers.get("Content-Length"),
            "last_modified": headers.get("Last-Modified"),
            "content_type": headers.get("Content-Type"),
            "status": getattr(resp, "status", None),
        }


def parse_links(base_url: str, html: str) -> list[str]:
    parser = LinkParser()
    parser.feed(html)
    out = []

    for href in parser.links:
        href = href.strip()

        # Skip anchors, mailto, javascript, etc.
        if not href or href.startswith("#"):
            continue
        if href.startswith("mailto:") or href.startswith("javascript:"):
            continue

        absolute = normalize_url(urljoin(base_url, href))
        out.append(absolute)

    return out

# Some directory listings add query parameters for sorting, which we can ignore for traversal.
query_skips = ['C=M&O=D', 'C=M&O=A', 'C=S&O=D', 'C=S&O=A', 'C=N&O=A', 'C=N&O=D']
 
def split_links(links: list[str], root: str):
    dirs = []
    files = []

    for url in links:
        if not same_tree(url, root):
            continue

        parts = urlsplit(url)
        path = parts.path
        query = parts.query

        if query in query_skips:
            continue

        # Common directory-listing parent link
        if path.endswith("/../") or path.endswith("/.."):
            continue


        # Heuristic:
        # - trailing slash => directory page
        # - otherwise treat as file
        if path.endswith("/"):
            dirs.append(url)
        else:
            files.append(url)

    return dirs, files


def crawl(root: str, output_csv: str, workers: int = 8, delay: float = 0.0, max_retries: int = 3):
    opener = make_opener()

    visited_dirs = set()
    seen_files = set()
    pending_dirs = [normalize_url(root if root.endswith("/") else root + "/")]

    results_written = 0
    lock = Lock()

    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "url",
                "final_url",
                "etag",
                "content_length",
                "last_modified",
                "content_type",
                "status",
            ],
        )
        writer.writeheader()

        while pending_dirs:
            current_dir = pending_dirs.pop()
            if current_dir in visited_dirs:
                continue
            visited_dirs.add(current_dir)

            print(f"[DIR ] {current_dir}", file=sys.stderr)

            try:
                html = http_get_text(opener, current_dir)
            except Exception as e:
                print(f"[WARN] Failed to GET directory page: {current_dir} :: {e}", file=sys.stderr)
                continue

            links = parse_links(current_dir, html)
            dir_links, file_links = split_links(links, root)

            for d in dir_links:
                if d not in visited_dirs:
                    pending_dirs.append(d)

            todo = []
            for file_url in file_links:
                if file_url not in seen_files:
                    seen_files.add(file_url)
                    todo.append(file_url)

            if not todo:
                continue

            def worker(file_url: str):
                last_err = None
                for attempt in range(1, max_retries + 1):
                    try:
                        if delay:
                            time.sleep(delay)
                        return head_file(make_opener(), file_url)
                    except (HTTPError, URLError, socket.timeout, TimeoutError) as e:
                        last_err = e
                        time.sleep(min(2 ** (attempt - 1), 5))
                    except Exception as e:
                        last_err = e
                        break
                return {
                    "url": file_url,
                    "final_url": None,
                    "etag": None,
                    "content_length": None,
                    "last_modified": None,
                    "content_type": None,
                    "status": None,
                    "error": str(last_err) if last_err else "unknown error",
                }

            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = {ex.submit(worker, url): url for url in todo}
                for fut in as_completed(futures):
                    row = fut.result()
                    error = row.pop("error", None)

                    with lock:
                        writer.writerow(row)
                        f.flush()
                        results_written += 1

                    if error:
                        print(f"[ERR ] {row['url']} :: {error}", file=sys.stderr)
                    else:
                        print(
                            f"[FILE] {row['url']} -> etag={row['etag']!r} final={row['final_url']}",
                            file=sys.stderr,
                        )

    print(
        f"\nDone. Visited {len(visited_dirs)} directories, "
        f"processed {len(seen_files)} files, wrote {results_written} rows to {output_csv}",
        file=sys.stderr,
    )


def main():
    ap = argparse.ArgumentParser(
        description="Recursively collect ETag headers from files under a directory listing URL."
    )
    ap.add_argument(
        "root",
        nargs="?",
        default=DEFAULT_ROOT,
        help=f"Root URL to crawl (default: {DEFAULT_ROOT})",
    )
    ap.add_argument(
        "-o",
        "--output",
        default="etags.csv",
        help="Output CSV file (default: etags.csv)",
    )
    ap.add_argument(
        "-w",
        "--workers",
        type=int,
        default=8,
        help="Concurrent HEAD workers (default: 8)",
    )
    ap.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Delay in seconds before each HEAD request per worker (default: 0)",
    )
    ap.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Retries per file request (default: 3)",
    )
    args = ap.parse_args()

    crawl(
        root=args.root,
        output_csv=args.output,
        workers=args.workers,
        delay=args.delay,
        max_retries=args.retries,
    )


if __name__ == "__main__":
    main()
