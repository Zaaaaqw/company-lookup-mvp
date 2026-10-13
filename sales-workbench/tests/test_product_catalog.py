import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.product_catalog import catalog_by_name, load_product_catalog


REQUIRED_CATEGORIES = {
    "电力监控",
    "电能计量",
    "电能质量",
    "电气安全",
    "能效管理",
    "新能源",
    "智能照明",
}
REQUIRED_NAMES = {
    "APView电能质量在线监测",
    "ADL400三相导轨式电能表",
    "ADW300三相物联网电能表",
    "AAFD-40故障电弧探测器",
    "ARCM300T智慧用电在线监控装置",
    "AM5SE新能源保护测控装置",
    "AIM-D100-TS储能直流绝缘监测仪",
    "ASL120 KNX智能照明",
    "AEV汽车充电桩",
    "Acrel-5000建筑能耗分析管理系统",
}
FIELDS = {"name", "category", "summary", "scenarios", "source_url"}


class ProductCatalogTest(unittest.TestCase):
    def test_catalog_contains_required_fields_unique_names_and_categories(self):
        products = load_product_catalog()

        self.assertGreaterEqual(len(products), 20)
        self.assertEqual(len(products), len({item["name"] for item in products}))
        self.assertTrue(REQUIRED_CATEGORIES.issubset({item["category"] for item in products}))
        for item in products:
            self.assertEqual(set(item), FIELDS)
            for value in item.values():
                self.assertIsInstance(value, str)
                self.assertTrue(value.strip())
            self.assertTrue(item["source_url"].startswith("https://www.acrel.cn/"))

    def test_catalog_includes_required_official_products_and_name_index(self):
        products = load_product_catalog()
        indexed = catalog_by_name()

        self.assertTrue(REQUIRED_NAMES.issubset(indexed))
        self.assertEqual(
            indexed["Acrel-5000建筑能耗分析管理系统"]["source_url"],
            "https://www.acrel.cn/dxal/?id=190&type=detail",
        )
        self.assertEqual(len(indexed), len(products))
        for product in products:
            self.assertEqual(indexed[product["name"]], product)

    def test_loader_rejects_invalid_catalog_structure(self):
        valid_item = {
            "name": "产品",
            "category": "类别",
            "summary": "简介",
            "scenarios": "场景",
            "source_url": "https://www.acrel.cn/product/?type=detail&id=1",
        }
        invalid_catalogs = [
            {"products": [valid_item]},
            ["not-an-object"],
            [{**valid_item, "extra": "unexpected"}],
            [{**valid_item, "summary": 1}],
            [{**valid_item, "scenarios": " "}],
            [{**valid_item, "source_url": "https://example.com/product/1"}],
            [valid_item, valid_item.copy()],
        ]

        for payload in invalid_catalogs:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / "catalog.json"
                    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                    with patch("app.product_catalog.CATALOG_PATH", path):
                        with self.assertRaisesRegex(ValueError, "安科瑞产品知识库格式无效"):
                            load_product_catalog()


if __name__ == "__main__":
    unittest.main()
