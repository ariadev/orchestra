import os
import unittest
from unittest.mock import patch

import httpx

from tools.research import calculate, read, search


URL = 'https://example.com/article'


@patch.dict(os.environ, TAVILY_API_KEY='mock-secret')
@patch('tools.research.httpx.post')
class ResearchTests(unittest.TestCase):
    def test_search(self, post):
        post.return_value.json.return_value = {'results': [
            {'title': 'Title', 'url': URL, 'content': 'snippet'},
            {'url': 'file:///local', 'content': 'unsafe'},
        ]}
        self.assertEqual(search('  query  '), {'content': f'Title\n{URL}\nsnippet'})
        self.assertEqual(post.call_args.args, ('https://api.tavily.com/search',))
        request = post.call_args.kwargs
        self.assertEqual(request['headers']['Authorization'], 'Bearer mock-secret')
        self.assertEqual(request['json']['query'], 'query')
        self.assertNotIn('mock-secret', str(request['json']))
        self.assertGreater(request['timeout'], 0)

    def test_extract(self, post):
        post.return_value.json.return_value = {'results': [{'raw_content': 'a' * 20000}]}
        self.assertEqual(read(URL), {'source': URL, 'content': 'a' * 12000})
        self.assertEqual(post.call_args.args, ('https://api.tavily.com/extract',))
        self.assertEqual(post.call_args.kwargs['json']['urls'], [URL])

    def test_empty_results(self, post):
        post.return_value.json.return_value = {'results': [], 'failed_results': [{'error': 'secret'}]}
        self.assertIn('No search results', search('query')['content'])
        with self.assertRaisesRegex(RuntimeError, '^No page content available.$'):
            read(URL)

    def test_safe_errors(self, post):
        post.side_effect = [httpx.ReadTimeout('mock-secret'), ValueError('mock-secret')]
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, '^Tavily request failed.$'):
                search('query')
        post.side_effect = None
        post.return_value.json.return_value = {'error': 'mock-secret'}
        with self.assertRaisesRegex(RuntimeError, '^Tavily request failed.$'):
            read(URL)

    def test_invalid_inputs_never_post(self, post):
        for url in ('file:///etc/passwd', 'http://localhost', 'https://[::1]', 'http://127.1',
                    'http://169.254.169.254', 'http://10.0.0.1', 'https://user:pass@example.org',
                    'https://[', 'https://host.com:99999', 'http://127%2e0.0.1', None):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(url)
        for query in ('  ', 'a' * 401, None):
            with self.assertRaises(ValueError):
                search(query)
        os.environ.pop('TAVILY_API_KEY')
        with self.assertRaises(RuntimeError):
            search('query')
        post.assert_not_called()


class CalculatorTests(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(calculate(' -(2 + 3) * 2**3 / 4 '), {'content': '-10.0'})
        self.assertEqual(calculate('17 // 3 - 10 % 3'), {'content': '4'})

    def test_rejects_non_arithmetic_and_excessive_work(self):
        for expression in ('', None, 'True', '2j', '"x" * 99', 'a', '().__class__',
                           '__import__("os")', '1/0', '(-1)**0.5', '1e500', '9**9**9',
                           '1' * 257, '+' * 100 + '1', '10**100 * 2'):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                calculate(expression)
