import re
from html.parser import HTMLParser
from typing import Dict, Iterable, List, Optional, Union
from urllib.parse import urlparse


class PageChangedError(ValueError):
    pass


class _Node:
    def __init__(self, tag: str, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or [])
        self.parent = parent
        self.children: List[Union["_Node", str]] = []

    def text(self) -> str:
        if "v-btn-copy" in self.attrs.get("class", "").split():
            return ""
        parts = [child.text() if isinstance(child, _Node) else child for child in self.children]
        return re.sub(r"\s+", " ", " ".join(parts)).strip()

    def descendants(self, tags: Optional[set] = None) -> Iterable["_Node"]:
        for child in self.children:
            if isinstance(child, _Node):
                if tags is None or child.tag in tags:
                    yield child
                yield from child.descendants(tags)


class _TreeParser(HTMLParser):
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("document")
        self.current = self.root
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, attrs, self.current)
        self.current.children.append(node)
        if tag in {"script", "style", "noscript"}:
            self.ignored_depth += 1
        if tag not in self.VOID_TAGS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        node = self.current
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is self.root:
            return
        if tag in {"script", "style", "noscript"} and self.ignored_depth:
            self.ignored_depth -= 1
        self.current = node.parent

    def handle_data(self, data):
        if not self.ignored_depth and data.strip():
            self.current.children.append(data)


def _tree(html: str) -> _Node:
    parser = _TreeParser()
    parser.feed(html)
    parser.close()
    return parser.root


def _element_children(node: _Node) -> List[_Node]:
    return [child for child in node.children if isinstance(child, _Node)]


def _pairs(node: _Node) -> Dict[str, str]:
    pairs = {}
    for container in [node, *node.descendants()]:
        children = _element_children(container)
        for index, child in enumerate(children[:-1]):
            if child.tag == "dt" and children[index + 1].tag == "dd":
                pairs.setdefault(child.text().rstrip("：:"), children[index + 1].text())
        if container.tag == "tr":
            cells = [child for child in children if child.tag in {"th", "td"}]
            for index in range(0, len(cells) - 1, 2):
                pairs.setdefault(
                    cells[index].text().rstrip("：:"), cells[index + 1].text()
                )
    return pairs


def _adjacent_pairs(node: _Node, allowed_labels: set) -> Dict[str, str]:
    pairs = {}
    for container in [node, *node.descendants()]:
        children = _element_children(container)
        for index, child in enumerate(children[:-1]):
            label = child.text().rstrip("：:")
            if label not in allowed_labels:
                continue
            value = children[index + 1].text()
            if value:
                pairs.setdefault(label, value)
    return pairs


def _candidate_container(link: _Node) -> _Node:
    node = link.parent
    while node.parent is not None and node.tag not in {"li", "article", "tr"}:
        node = node.parent
    return node


def parse_search_results(html: str) -> list:
    root = _tree(html)
    candidates = []
    seen = set()
    for link in root.descendants({"a"}):
        href = link.attrs.get("href", "")
        path = urlparse(href).path
        if not re.fullmatch(r"/company/[^/]+", path) or path in seen:
            continue
        name = link.text()
        if not name:
            continue
        fields = _pairs(_candidate_container(link))
        candidates.append(
            {
                "name": name,
                "status": fields.get("经营状态", ""),
                "legal_representative": fields.get("法定代表人", fields.get("法人", "")),
                "region": fields.get("所在地区", fields.get("地区", "")),
                "credit_code": fields.get("统一社会信用代码", ""),
                "url": path,
            }
        )
        seen.add(path)
    return candidates


DETAIL_LABELS = {
    "统一社会信用代码": "credit_code",
    "经营状态": "status",
    "法定代表人": "legal_representative",
    "法人": "legal_representative",
    "注册资本": "registered_capital",
    "成立日期": "established_at",
    "所属行业": "industry",
    "行业": "industry",
    "企业规模": "company_size",
    "注册地址": "address",
    "地址": "address",
    "经营范围": "business_scope",
    "联系电话": "phone",
    "电话": "phone",
    "电子邮箱": "email",
    "邮箱": "email",
    "官网": "website",
    "公司官网": "website",
}


def parse_company_detail(html: str, source_url: str) -> dict:
    root = _tree(html)
    fields = _pairs(root)
    recognized_labels = set(DETAIL_LABELS) | {"企业名称", "曾用名"}
    for label, value in _adjacent_pairs(root, recognized_labels).items():
        fields.setdefault(label, value)
    headings = [node.text() for node in root.descendants({"h1"}) if node.text()]
    name = fields.get("企业名称", "") or (headings[0] if headings else "")
    credit_code = fields.get("统一社会信用代码", "")
    if not name or not credit_code:
        raise PageChangedError("Company name or unified credit code was not found")

    company = {
        "credit_code": "",
        "name": name,
        "former_names": [],
        "status": "",
        "legal_representative": "",
        "registered_capital": "",
        "established_at": "",
        "industry": "",
        "company_size": "",
        "address": "",
        "business_scope": "",
        "phone": "",
        "email": "",
        "website": "",
        "risk_summary": {},
        "source_url": source_url,
        "extra_data": {},
    }
    for label, key in DETAIL_LABELS.items():
        if label in fields:
            company[key] = fields[label]

    former_names = fields.get("曾用名", "")
    if former_names:
        company["former_names"] = [
            item.strip() for item in re.split(r"[、,，;；]", former_names) if item.strip()
        ]

    recognized = recognized_labels
    for label, value in fields.items():
        if label in recognized:
            continue
        if label.endswith("风险") and re.fullmatch(r"\d+", value.replace(",", "")):
            company["risk_summary"][label] = int(value.replace(",", ""))
        else:
            company["extra_data"][label] = value
    return company
