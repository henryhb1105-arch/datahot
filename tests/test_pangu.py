import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from pangu import pangu  # noqa: E402


class PanguTests(unittest.TestCase):
    def test_cjk_latin_spacing(self):
        self.assertEqual(pangu("为AI Agent整理Dataverse数据"), "为 AI Agent 整理 Dataverse 数据")
        self.assertEqual(pangu("把非结构化数据纳入DAG"), "把非结构化数据纳入 DAG")
        self.assertEqual(pangu("DataHot收录"), "DataHot 收录")

    def test_url_untouched(self):
        self.assertEqual(pangu("见https://example.com/a中文"), "见https://example.com/a中文")

    def test_no_change(self):
        self.assertEqual(pangu("纯中文标题"), "纯中文标题")
        self.assertEqual(pangu(""), "")


if __name__ == "__main__":
    unittest.main()
