import unittest
from pathlib import Path

from app.parser import PageChangedError, parse_company_detail, parse_search_results


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class SearchParserTest(unittest.TestCase):
    def test_no_result_returns_empty_list(self):
        self.assertEqual(parse_search_results("<main>暂无相关企业</main>"), [])

    def test_one_result_returns_candidate_fields(self):
        html = """
        <main><article>
          <a href="/company/one">单一示例有限公司</a>
          <dl><dt>经营状态</dt><dd>存续</dd><dt>法定代表人</dt><dd>王五</dd></dl>
        </article></main>
        """

        candidates = parse_search_results(html)

        self.assertEqual(
            candidates,
            [
                {
                    "name": "单一示例有限公司",
                    "status": "存续",
                    "legal_representative": "王五",
                    "region": "",
                    "credit_code": "",
                    "url": "/company/one",
                }
            ],
        )

    def test_multiple_results_are_parsed_in_order(self):
        candidates = parse_search_results(load_fixture("search-results.html"))

        self.assertEqual([item["credit_code"] for item in candidates], ["TEST001", "TEST002"])
        self.assertEqual(candidates[0]["name"], "示例科技（上海）有限公司")
        self.assertEqual(candidates[1]["region"], "江苏省苏州市")
        self.assertEqual(candidates[1]["url"], "/company/beta")

    def test_related_detail_links_are_not_company_candidates(self):
        html = """
        <main>
          <a href="/company/one">单一示例有限公司</a>
          <a href="/detail/company/qx-risk/one">10 条自身风险</a>
          <a href="/detail/company/brand/one">示例品牌</a>
        </main>
        """

        candidates = parse_search_results(html)

        self.assertEqual([item["url"] for item in candidates], ["/company/one"])


class DetailParserTest(unittest.TestCase):
    def test_div_label_value_pairs_are_parsed(self):
        html = """
        <main><h1>卡片示例有限公司</h1>
          <div><span>统一社会信用代码：</span><div>
            <span>91370000EXAMPLE01</span><span class="v-btn-copy">复制</span>
          </div></div>
          <div><span>联系电话：</span><div>0531-12345678</div></div>
          <div><div>电子邮箱：</div><div>sales@example.invalid</div></div>
        </main>
        """

        company = parse_company_detail(html, "https://example.invalid/company/card")

        self.assertEqual(company["credit_code"], "91370000EXAMPLE01")
        self.assertEqual(company["phone"], "0531-12345678")
        self.assertEqual(company["email"], "sales@example.invalid")

    def test_complete_detail_returns_company_fields(self):
        company = parse_company_detail(
            load_fixture("company-detail.html"), "https://example.invalid/company/alpha"
        )

        self.assertEqual(company["name"], "示例科技（上海）有限公司")
        self.assertEqual(company["former_names"], ["上海旧示例科技有限公司", "示例电子有限公司"])
        self.assertEqual(company["credit_code"], "TEST001")
        self.assertEqual(company["legal_representative"], "张三")
        self.assertEqual(company["registered_capital"], "1,000万元人民币")
        self.assertEqual(company["business_scope"], "软件开发；信息技术咨询服务。")
        self.assertEqual(company["risk_summary"], {"经营风险": 2, "司法风险": 1})
        self.assertEqual(company["extra_data"], {"参保人数": "128人"})
        self.assertEqual(company["source_url"], "https://example.invalid/company/alpha")

    def test_missing_optional_fields_return_empty_values(self):
        html = """
        <main><h1>精简示例有限公司</h1>
        <dl><dt>统一社会信用代码</dt><dd>TEST003</dd></dl></main>
        """

        company = parse_company_detail(html, "https://example.invalid/company/3")

        self.assertEqual(company["phone"], "")
        self.assertEqual(company["former_names"], [])
        self.assertEqual(company["risk_summary"], {})
        self.assertEqual(company["extra_data"], {})

    def test_all_label_value_pairs_in_a_table_row_are_parsed(self):
        html = """
        <main><h1>示例有限公司</h1><table><tr>
          <td>统一社会信用代码</td><td>TEST004</td>
          <td>经营状态</td><td>存续</td>
          <td>成立日期</td><td>2020-01-02</td>
        </tr></table></main>
        """

        company = parse_company_detail(html, "https://example.invalid/company/1")

        self.assertEqual(company["status"], "存续")
        self.assertEqual(company["established_at"], "2020-01-02")

    def test_first_basic_field_value_is_not_overwritten_by_later_tables(self):
        html = """
        <main><h1>示例有限公司</h1><table>
          <tr><td>统一社会信用代码</td><td>TEST005</td></tr>
          <tr><td>成立日期</td><td>2020-01-02</td></tr>
          <tr><td>成立日期</td><td>疑似关联类型</td></tr>
        </table></main>
        """

        company = parse_company_detail(html, "https://example.invalid/company/1")

        self.assertEqual(company["established_at"], "2020-01-02")

    def test_changed_detail_page_raises_page_changed(self):
        with self.assertRaises(PageChangedError):
            parse_company_detail(
                load_fixture("changed-detail.html"), "https://example.invalid/company/1"
            )

    def test_h1_only_detail_raises_page_changed(self):
        with self.assertRaises(PageChangedError):
            parse_company_detail(
                "<main><h1>尚未加载完成有限公司</h1></main>",
                "https://example.invalid/company/loading",
            )


if __name__ == "__main__":
    unittest.main()
