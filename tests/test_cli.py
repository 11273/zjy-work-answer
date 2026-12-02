import os
from pathlib import Path
import subprocess
import sys
import unittest


class CommandLineTests(unittest.TestCase):
    def test_chinese_help_works_when_console_defaults_to_cp1252(self):
        environment = dict(os.environ, PYTHONIOENCODING='cp1252')
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / 'StartWork.py'), '--help'],
            env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', errors='replace'))
        text = result.stdout.decode('utf-8')
        self.assertIn('--check', text)
        self.assertIn('只读检查', text)
