import ctypes.util
import sys
import unittest
from unittest.mock import patch

from tools.analysis import chart, python, simulate


@unittest.skipUnless(sys.platform == 'linux' and ctypes.util.find_library('seccomp'),
                     'requires Linux libseccomp')
class SandboxTests(unittest.TestCase):
    def test_csv_analysis(self):
        documents = {'prices.csv': 'name,price\nTea,3\nCoffee,5\n'}
        result = python('''
import csv, io, statistics
rows = csv.DictReader(io.StringIO(documents['prices.csv']))
print(statistics.mean(int(row['price']) for row in rows))
''', documents)
        self.assertEqual(result, {'content': '4'})

    def test_kernel_denies_access(self):
        for code in ('open("/etc/passwd")', 'import socket; socket.socket()',
                     'import os; os.fork()', 'import os; os.listdir("/")'):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, 'PermissionError'):
                python(code, {})

    def test_limits(self):
        with self.assertRaisesRegex(ValueError, 'output limit'):
            python('print("x" * 40000)', {})
        with self.assertRaisesRegex(ValueError, 'MemoryError'):
            python('bytearray(256 << 20)', {})
        with self.assertRaisesRegex(RuntimeError, 'limit|timed out'):
            python('while True: pass', {})

    def test_clean_environment(self):
        with patch.dict('os.environ', {'TEST_SECRET': 'private'}):
            result = python('import os; print(os.getenv("TEST_SECRET"))', {})
        self.assertEqual(result['content'], 'None')


class AnalysisTests(unittest.TestCase):
    def test_unsupported_platform_fails_closed(self):
        with patch.object(sys, 'platform', 'win32'), patch('subprocess.run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Linux'):
                python('print(1)', {})
            run.assert_not_called()

    def test_chart(self):
        data = chart('Price', ['Tea', 'Coffee'], [3, 5])
        self.assertEqual(data['chart'], {'title': 'Price', 'labels': ['Tea', 'Coffee'], 'values': [3, 5]})
        for values in ([], [1, 2], [float('nan')], [True], ['0']):
            with self.subTest(values=values), self.assertRaises(ValueError):
                chart('Price', ['Tea'], values)

    def test_compounding(self):
        values = [10, 20]
        result = simulate(values, .5, 2)
        self.assertEqual(values, [10, 20])
        self.assertEqual(result['chart']['values'], [10, 20, 30, 45])
        self.assertEqual(result['chart']['labels'], ['1', '2', '+1', '+2'])
        self.assertIn('45', result['content'])
        for growth, periods in ((.1, 0), (.1, 1000), (float('inf'), 1), (1e308, 2)):
            with self.assertRaises(ValueError):
                simulate(values, growth, periods)
