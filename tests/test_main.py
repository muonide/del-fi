"""Tests for main.py — logging, --check, command line."""

import contextlib
import io
import logging
import os
import sys
import tempfile
import unittest
import unittest.mock

import main
from del_fi.node import build_node
from tests._support import FakeEngine, TempDirTest, make_config


class TestLogFormatter(unittest.TestCase):
    def _logger(self):
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        handler.setFormatter(main._DelFiFormatter())
        logger = logging.getLogger(f"test_main.{id(buf)}")
        logger.addHandler(handler)
        logger.propagate = False
        return logger, buf

    def test_plain_message_has_timestamp_prefix(self):
        logger, buf = self._logger()
        logger.warning("radio not connected")
        self.assertRegex(buf.getvalue(), r"^\[\d\d:\d\d:\d\d\] radio not connected\n$")

    def test_exception_includes_traceback(self):
        logger, buf = self._logger()
        try:
            {}["missing"]
        except KeyError:
            logger.exception("disk cache save failed")
        out = buf.getvalue()
        self.assertIn("disk cache save failed", out)
        self.assertIn("Traceback (most recent call last)", out)
        self.assertIn("KeyError: 'missing'", out)


class TestSetupLogging(unittest.TestCase):
    def test_simulator_logs_to_the_file_only(self):
        root = logging.getLogger()
        before, level = list(root.handlers), root.level
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "logs", "delfi.log")
            try:
                main.setup_logging("info", path, simulator=True)
                logging.getLogger("del_fi.test").info("hello")
                added = [h for h in root.handlers if h not in before]
            finally:
                for h in list(root.handlers):
                    if h not in before:
                        root.removeHandler(h)
                        h.close()
                root.setLevel(level)
            with open(path, encoding="utf-8") as f:
                self.assertIn("hello", f.read())
        self.assertEqual(len(added), 1)


class TestNode(TempDirTest):
    """node.py: a model server that starts after Del-Fi is still found."""

    def test_engine_that_comes_up_later_is_used(self):
        node = build_node(make_config(self.tmp))
        node.cfg["engine"] = "auto"
        late = FakeEngine()
        with unittest.mock.patch("del_fi.node.create_engine", return_value=late):
            node.check_models()
        self.assertIs(node.engine, late)
        self.assertEqual(len(late.calls), 1)                 # loaded before anyone asks
        self.assertIn("0.8", node.router.respond("!a", "how long is the cedar trail?")[0])

    def test_chat_turned_off_stays_off(self):
        node = build_node(make_config(self.tmp))
        node.check_models()
        self.assertFalse(node.engine.available)


class TestCheck(TempDirTest):
    def check(self, files):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main.run_check(make_config(self.tmp, files))
        return code, out.getvalue()

    def test_shows_the_menus(self):
        code, out = self.check(None)
        self.assertEqual(code, 0)
        self.assertIn("   2 Cedar Trail loop", out)

    def test_nothing_to_read(self):
        code, out = self.check({})
        self.assertEqual(code, 1)
        self.assertIn("Nothing to read yet", out)


class TestCommandLine(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="delfi-main-")
        self.config = os.path.join(self.tmpdir, "config.yaml")
        with open(self.config, "w", encoding="utf-8") as f:
            f.write('node_name: "T"\nmodel: "gemma4:e4b"\n')
        root = logging.getLogger()
        handlers, level = list(root.handlers), root.level
        delfi_level = logging.getLogger("del_fi").level

        def restore():
            for h in list(root.handlers):
                if h not in handlers:
                    root.removeHandler(h)
            root.setLevel(level)
            logging.getLogger("del_fi").setLevel(delfi_level)

        self.addCleanup(restore)

    def _main(self, *args):
        with unittest.mock.patch.object(sys, "argv", ["main.py", "--config", self.config, *args]), \
                unittest.mock.patch("del_fi.bench.run", return_value=0) as run, \
                self.assertRaises(SystemExit) as exit_:
            main.main()
        return exit_.exception.code, run

    def test_bench_with_questions_and_model(self):
        code, run = self._main("--bench", "questions.txt", "--model", "gemma3:1b")
        self.assertEqual(code, 0)
        cfg, path = run.call_args.args
        self.assertEqual(path, "questions.txt")
        self.assertEqual(cfg["model"], "gemma3:1b")
        self.assertEqual(logging.getLogger("del_fi").level, logging.WARNING)

    def test_bench_without_a_file_uses_topics(self):
        code, run = self._main("--bench")
        self.assertEqual(run.call_args.args[1], "")
        self.assertEqual(run.call_args.args[0]["model"], "gemma4:e4b")


if __name__ == "__main__":
    unittest.main()
