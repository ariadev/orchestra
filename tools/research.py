"""Synchronous research tools. Only the fixed Tavily API receives HTTP requests."""

import ast
import ipaddress
import operator
import os
import re
from urllib.parse import urlsplit

import httpx


def _tavily(endpoint: str, **payload) -> list[dict]:
    key = os.getenv('TAVILY_API_KEY', '').strip()
    if not key:
        raise RuntimeError('TAVILY_API_KEY is not configured.')
    try:
        response = httpx.post(
            f'https://api.tavily.com/{endpoint}', json=payload, timeout=15,
            headers={'Authorization': f'Bearer {key}'},
        )
        response.raise_for_status()
        data = response.json()
        rows = data.get('results') if isinstance(data, dict) else None
        if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
            return rows
    except (httpx.HTTPError, ValueError, RecursionError):
        pass  # Never expose response bodies, headers or transport diagnostics.
    raise RuntimeError('Tavily request failed.')


def _public_url(url: str) -> bool:
    if not isinstance(url, str) or len(url) > 2048 or re.search(r'[\s\\\x00-\x1f]', url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme not in ('http', 'https') or not host or '@' in parts.netloc
                or '%' in host or parts.port == 0):
            return False
    except ValueError:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # Require a DNS name, excluding local suffixes and alternate numeric IP forms.
        labels = host.rstrip('.').split('.')
        return (len(labels) >= 2 and labels[-1] not in {'localhost', 'local', 'internal'}
                and labels[-1][0:1].isalpha()
                and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                        for label in labels))
    return address.is_global and not address.is_multicast


def search(query: str) -> dict[str, str]:
    """Search the web for a short query and return up to five cited snippets."""
    if not isinstance(query, str) or not query.strip() or len(query) > 400 or '\0' in query:
        raise ValueError('Provide a search query of 1 to 400 characters.')
    rows = _tavily('search', query=query.strip(), search_depth='basic', max_results=5)
    snippets = []
    for row in rows[:5]:
        url, text, title = row.get('url'), row.get('content'), row.get('title')
        if _public_url(url) and isinstance(text, str) and text.strip():
            heading = title[:200] if isinstance(title, str) else ''
            snippets.append(f'{heading}\n{url}\n{text.strip()[:1200]}'.strip())
    return {'content': '\n\n'.join(snippets) or 'No search results found.'}


def read(url: str) -> dict[str, str]:
    """Extract text from a public HTTP or HTTPS page via Tavily."""
    if not _public_url(url):
        raise ValueError('Provide a public HTTP or HTTPS URL without credentials.')
    rows = _tavily('extract', urls=[url], extract_depth='basic')
    text = rows[0].get('raw_content') if rows else None
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError('No page content available.')
    return {'content': text.strip()[:12000], 'source': url}


_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
           ast.Mod: operator.mod, ast.Pow: operator.pow}


def _number(node: ast.AST) -> int | float:
    if isinstance(node, ast.Constant):
        value = node.value
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _number(node.operand)
        if isinstance(node.op, ast.USub):
            value = -value
    elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _number(node.left), _number(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError
        value = _BINARY[type(node.op)](left, right)
    else:
        raise ValueError
    if type(value) not in (int, float) or not abs(value) <= 10**100:
        raise ValueError
    return value


def calculate(expression: str) -> dict[str, str]:
    """Evaluate bounded numeric arithmetic with +, -, *, /, //, %, ** and parentheses."""
    try:
        if not isinstance(expression, str) or len(expression) > 256:
            raise ValueError
        tree = ast.parse(expression.strip(), mode='eval')
        if sum(1 for _ in ast.walk(tree)) > 80:
            raise ValueError
        return {'content': str(_number(tree.body))}
    except (ArithmeticError, SyntaxError, ValueError, RecursionError):
        raise ValueError('Invalid or out-of-range arithmetic expression.') from None
