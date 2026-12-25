"""backend.utils.logger 的最小真实测试。

零第三方依赖、不联网、不需要 API Key：
    python -m unittest tests.test_logger -v
或（装了 pytest 时）：
    pytest tests/test_logger.py -v
"""

import logging
import unittest

from backend.utils.logger import LOG_DATE_FORMAT, LOG_FORMAT, get_logger, setup_logging


class TestLogger(unittest.TestCase):
    def test_get_logger_returns_named_logger(self):
        logger = get_logger("tests.test_logger")
        self.assertIsInstance(logger, logging.Logger)
        self.assertEqual(logger.name, "tests.test_logger")

    def test_get_logger_same_name_same_instance(self):
        self.assertIs(get_logger("tests.same"), get_logger("tests.same"))

    def test_log_format_contains_core_fields(self):
        for field in ("%(asctime)s", "%(levelname)", "%(name)s", "%(message)s"):
            self.assertIn(field, LOG_FORMAT)
        # 格式串能被 logging.Formatter 正常使用
        formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
        record = logging.LogRecord(
            name="tests.fmt", level=logging.INFO, pathname=__file__,
            lineno=1, msg="hello", args=(), exc_info=None,
        )
        rendered = formatter.format(record)
        self.assertIn("INFO", rendered)
        self.assertIn("tests.fmt", rendered)
        self.assertIn("hello", rendered)

    def test_setup_logging_suppresses_noisy_libraries(self):
        setup_logging()
        for name in ("chromadb", "httpx", "httpcore"):
            self.assertEqual(logging.getLogger(name).level, logging.WARNING)


if __name__ == "__main__":
    unittest.main()
