import json
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from app.ai_client import AIClientError, analyze_company, build_request, test_connection


class FakeResponse:
    def __init__(self, payload):
        self.body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.body


class AIClientTest(unittest.TestCase):
    def setUp(self):
        self.catalog = [
            {
                "name": f"产品{i}",
                "category": f"官方类别{i}",
                "summary": f"简介{i}",
                "scenarios": f"场景{i}",
                "source_url": f"https://www.acrel.cn/product/{i}",
            }
            for i in range(1, 7)
        ]
        self.company = {
            "name": "示例制造公司",
            "industry": "制造业",
            "business_scope": "生产电气设备",
            "company_size": "100-499人",
            "purchase_status": "已采购",
            "purchase_items": [{"item_name": "秘密采购", "amount": "88888"}],
            "contacts": [
                {"name": "张经理", "contact": "secret-phone", "needs": "秘密需求"}
            ],
        }

    def _api_response(self, analysis):
        return FakeResponse(
            {"choices": [{"message": {"content": json.dumps(analysis, ensure_ascii=False)}}]}
        )

    def _valid_analysis(self):
        return {
            "business_summary": "业务概述",
            "potential_needs": ["需求一"],
            "recommendations": [],
            "sales_questions": ["问题一"],
            "disclaimer": "仅供参考",
        }

    def test_prompt_excludes_manual_sales_data(self):
        payload = build_request(self.company, self.catalog)

        serialized = json.dumps(payload, ensure_ascii=False)
        self.assertIn("生产电气设备", serialized)
        self.assertIn("产品1", serialized)
        for private_value in (
            "张经理",
            "secret-phone",
            "秘密需求",
            "已采购",
            "秘密采购",
            "88888",
        ):
            self.assertNotIn(private_value, serialized)

    @patch("app.ai_client.urlopen")
    def test_analysis_uses_fixed_request_and_filters_recommendations(self, urlopen):
        analysis = self._valid_analysis()
        analysis["recommendations"] = [
            {
                "name": f"产品{i}",
                "category": "模型类别",
                "source_url": "https://untrusted.invalid",
                "reason": f"理由{i}",
            }
            for i in range(1, 7)
        ] + [{"name": "未知产品", "reason": "未知理由"}]
        urlopen.return_value = self._api_response(analysis)

        result = analyze_company("sk-private", self.company, self.catalog)

        request = urlopen.call_args.args[0]
        request_payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 60)
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-private")
        self.assertNotIn("sk-private", request.data.decode("utf-8"))
        self.assertEqual(request_payload["model"], "deepseek-flash")
        self.assertEqual(request_payload["response_format"], {"type": "json_object"})
        self.assertEqual([item["name"] for item in result["recommendations"]], [
            "产品1",
            "产品2",
            "产品3",
            "产品4",
            "产品5",
        ])
        self.assertEqual(result["recommendations"][0]["category"], "官方类别1")
        self.assertEqual(
            result["recommendations"][0]["source_url"],
            "https://www.acrel.cn/product/1",
        )
        self.assertEqual(result["recommendations"][0]["reason"], "理由1")

    @patch("app.ai_client.urlopen")
    def test_analysis_rejects_each_invalid_top_level_type(self, urlopen):
        invalid_values = {
            "business_summary": [],
            "potential_needs": "需求",
            "recommendations": {},
            "sales_questions": "问题",
            "disclaimer": [],
        }

        for field, invalid_value in invalid_values.items():
            with self.subTest(field=field):
                analysis = self._valid_analysis()
                analysis[field] = invalid_value
                urlopen.return_value = self._api_response(analysis)
                with self.assertRaisesRegex(AIClientError, "DeepSeek 返回数据格式无效"):
                    analyze_company("sk-private", self.company, self.catalog)

    @patch("app.ai_client.urlopen")
    def test_analysis_rejects_missing_or_extra_top_level_fields(self, urlopen):
        for analysis in (
            {key: value for key, value in self._valid_analysis().items() if key != "disclaimer"},
            {**self._valid_analysis(), "unexpected": "value"},
        ):
            with self.subTest(fields=set(analysis)):
                urlopen.return_value = self._api_response(analysis)
                with self.assertRaisesRegex(AIClientError, "DeepSeek 返回数据格式无效"):
                    analyze_company("sk-private", self.company, self.catalog)

    @patch("app.ai_client.urlopen")
    def test_analysis_discards_recommendations_without_a_string_catalog_name(self, urlopen):
        analysis = self._valid_analysis()
        analysis["recommendations"] = [
            {"name": ["产品1"]},
            {"name": None},
            "产品1",
            {"name": "产品1", "reason": "有效"},
        ]
        urlopen.return_value = self._api_response(analysis)

        result = analyze_company("sk-private", self.company, self.catalog)

        self.assertEqual(len(result["recommendations"]), 1)
        self.assertEqual(result["recommendations"][0]["name"], "产品1")

    @patch("app.ai_client.urlopen")
    def test_http_statuses_have_specific_sanitized_messages(self, urlopen):
        expected = {
            401: "DeepSeek API Key 无效",
            403: "DeepSeek API Key 无效",
            429: "DeepSeek 请求过于频繁，请稍后重试",
        }

        for status, message in expected.items():
            with self.subTest(status=status):
                urlopen.side_effect = HTTPError(
                    "https://api.deepseek.com/chat/completions",
                    status,
                    "sk-private header detail",
                    {"X-Secret": "sk-private"},
                    None,
                )
                with self.assertRaisesRegex(AIClientError, f"^{message}$") as caught:
                    analyze_company("sk-private", self.company, self.catalog)
                self.assertNotIn("sk-private", str(caught.exception))

    @patch("app.ai_client.urlopen")
    def test_other_network_and_json_errors_are_sanitized(self, urlopen):
        failures = [
            URLError("socket failed with sk-private"),
            ValueError("invalid header containing sk-private"),
            HTTPError(
                "https://api.deepseek.com/chat/completions",
                500,
                "server leaked sk-private",
                {"X-Secret": "sk-private"},
                None,
            ),
        ]

        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                urlopen.side_effect = failure
                with self.assertRaisesRegex(
                    AIClientError, "^DeepSeek 服务请求失败，请稍后重试$"
                ) as caught:
                    analyze_company("sk-private", self.company, self.catalog)
                self.assertNotIn("sk-private", str(caught.exception))

        urlopen.side_effect = None
        urlopen.return_value = FakeResponse({"choices": [{"message": {"content": "sk-private{"}}]})
        with self.assertRaisesRegex(
            AIClientError, "^DeepSeek 返回数据格式无效$"
        ) as caught:
            analyze_company("sk-private", self.company, self.catalog)
        self.assertNotIn("sk-private", str(caught.exception))

    @patch("app.ai_client.urlopen")
    def test_connection_uses_minimal_fixed_json_request(self, urlopen):
        urlopen.return_value = self._api_response({})

        self.assertIsNone(test_connection("sk-private"))

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-private")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 60)
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertNotIn("company", json.dumps(payload))
        self.assertNotIn("catalog", json.dumps(payload))


if __name__ == "__main__":
    unittest.main()
