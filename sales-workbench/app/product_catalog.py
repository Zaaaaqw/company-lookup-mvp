import json
from pathlib import Path


CATALOG_PATH = Path(__file__).with_name("data") / "acrel_products.json"
FIELDS = {"name", "category", "summary", "scenarios", "source_url"}


def load_product_catalog() -> list[dict]:
    products = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    if not isinstance(products, list):
        raise ValueError("安科瑞产品知识库格式无效")

    names = set()
    for item in products:
        if (
            not isinstance(item, dict)
            or set(item) != FIELDS
            or any(not isinstance(value, str) or not value.strip() for value in item.values())
            or not item["source_url"].startswith("https://www.acrel.cn/")
            or item["name"] in names
        ):
            raise ValueError("安科瑞产品知识库格式无效")
        names.add(item["name"])
    return products


def catalog_by_name() -> dict[str, dict]:
    return {item["name"]: item for item in load_product_catalog()}
