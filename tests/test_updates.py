import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
import update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        network = patch('requests.sessions.Session.request', side_effect=AssertionError('Unexpected real network request'))
        network.start()
        self.addCleanup(network.stop)

    def missing_tkinter(self):
        real_import = builtins.__import__
        def importing(name, *args, **kwargs):
            if name == 'tkinter':
                raise ImportError('offline missing tkinter')
            return real_import(name, *args, **kwargs)
        return patch('builtins.__import__', side_effect=importing)

    def fake_tkinter(self):
        module = types.ModuleType('tkinter')
        module.TclError = type('TclError', (Exception,), {})
        module.Tk = Mock()
        module.messagebox = Mock()
        return module

    def test_module_import_does_not_require_tkinter(self):
        spec = importlib.util.spec_from_file_location('update_without_tk', Path(update.__file__))
        with self.missing_tkinter():
            spec.loader.exec_module(importlib.util.module_from_spec(spec))

    def test_missing_tkinter_uses_terminal_choice(self):
        for answer, expected in [('y', True), ('Y', True), ('n', False), ('', False)]:
            with self.subTest(answer=answer), self.missing_tkinter(), \
                 patch.object(sys, 'stdin', Mock(isatty=Mock(return_value=True))), patch('builtins.input', return_value=answer):
                self.assertEqual(update._ask_for_update('https://example.invalid/release'), expected)

    def test_installed_tkinter_without_display_uses_terminal(self):
        tk = self.fake_tkinter()
        tk.Tk.side_effect = tk.TclError('no display')
        with patch.dict(sys.modules, {'tkinter': tk}), \
             patch.object(sys, 'stdin', Mock(isatty=Mock(return_value=True))), patch('builtins.input', return_value='y') as ask:
            self.assertTrue(update._ask_for_update('https://example.invalid/release'))
            ask.assert_called_once()

    def test_noninteractive_input_is_not_consumed_by_update_prompt(self):
        with self.missing_tkinter(), patch.object(sys, 'stdin', Mock(isatty=Mock(return_value=False))), patch('builtins.input') as ask:
            self.assertFalse(update._ask_for_update('https://example.invalid/release'))
            ask.assert_not_called()

    def test_terminal_eof_and_read_errors_do_not_abort_startup(self):
        for error in (EOFError(), OSError()):
            with self.subTest(error=type(error).__name__), self.missing_tkinter(), \
                 patch.object(sys, 'stdin', Mock(isatty=Mock(return_value=True))), patch('builtins.input', side_effect=error):
                self.assertFalse(update._ask_for_update('https://example.invalid/release'))

    def test_gui_choice_closes_root(self):
        tk = self.fake_tkinter()
        tk.messagebox.askyesno.return_value = True
        with patch.dict(sys.modules, {'tkinter': tk}), patch('builtins.input') as ask:
            self.assertTrue(update._ask_for_update('https://example.invalid/release'))
            tk.Tk.return_value.destroy.assert_called_once()
            ask.assert_not_called()

    def test_cleanup_error_does_not_mask_gui_choice(self):
        tk = self.fake_tkinter()
        tk.messagebox.askyesno.return_value = False
        tk.Tk.return_value.destroy.side_effect = tk.TclError('already destroyed')
        with patch.dict(sys.modules, {'tkinter': tk}):
            self.assertFalse(update._ask_for_update('https://example.invalid/release'))

    def test_version_request_has_a_timeout(self):
        result = Mock()
        result.json.return_value = {'tag_name': 'v1.3.0'}
        with patch('update.requests.get', return_value=result) as get:
            self.assertEqual(update.get_latest_release('owner/repo'), {'tag_name': 'v1.3.0'})
            self.assertEqual(get.call_args.kwargs['timeout'], (10, 20))

    def test_malformed_or_unavailable_release_returns_none(self):
        for error in (ValueError('HTML'), requests.Timeout('offline')):
            with self.subTest(error=type(error).__name__), patch('update.requests.get', side_effect=error):
                self.assertIsNone(update.get_latest_release('owner/repo'))

    def test_successful_update_check_does_not_open_browser_after_declining(self):
        with patch('update.get_latest_release', return_value={'tag_name': 'v9.0.0', 'html_url': 'https://example.invalid/release'}), \
             patch('update._ask_for_update', return_value=False), patch('update.webbrowser.open') as open_browser:
            update.check_for_updates('v1.3.0')
            open_browser.assert_not_called()
