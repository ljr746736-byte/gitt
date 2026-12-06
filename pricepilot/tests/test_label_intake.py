import io
import json
import unittest
from unittest.mock import patch
from backend import capture_scan, field_evidence, label_lookup, site_research

CODE = "3017620422003"


class LabelIntake(unittest.TestCase):
    def test_across_categories(self):
        cases = [
            ("品名：燕麦片\n净含量：500 g\n零售价：19.90", {"name":"燕麦片","spec":"500 g","tag_price":19.9}),
            ("品牌：北岸\n产品名称：机械键盘\n规格型号：K2 Pro", {"brand":"北岸","name":"机械键盘","style_code":"K2 Pro"}),
            ("Product name: Dish soap\nBrand: Clean\nCapacity: 500 ml", {"name":"Dish soap","brand":"Clean","spec":"500 ml"}),
            ("名称：绘本\nISBN-13: 978-0-306-40615-7", {"name":"绘本","barcode":"9780306406157"}),
            ("品名：螺丝刀\nSKU: T-09\n建议零售价：USD 12", {"name":"螺丝刀","style_code":"T-09"}),
            ("品名：纯棉短袖\n款号：TS-20\n吊牌价：89", {"name":"纯棉短袖","style_code":"TS-20","tag_price":89}),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(capture_scan.text_rows(text,"tag"),[expected])

    def test_barcode_leading_zeroes_and_validation(self):
        for value in ("0 36000 29145 2","96385074",CODE,"10012345000017"):
            self.assertIsNotNone(field_evidence.valid_gtin(value))
        for value in ("13800138000","4006381333932","1234","00000000","3017620422003x"):
            self.assertIsNone(field_evidence.valid_gtin(value))
        self.assertEqual(capture_scan.text_rows("0 36000 29145 2","tag"),[{"barcode":"036000291452"}])
        self.assertEqual(capture_scan.text_rows("快递地址：某街道\n电话 13800138000","tag"),[])

    def test_price_types_and_multi_invoice(self):
        rows=capture_scan.text_rows("品名：燕麦片\n采购单价：8\n数量：10\n合计：80\n品名：洗洁精\n采购单价：9\n数量：2","invoice")
        self.assertEqual(rows,[{"name":"燕麦片","unit_cost":8,"quantity":10},{"name":"洗洁精","unit_cost":9,"quantity":2}])
        self.assertEqual(capture_scan.text_rows("建议零售价：98\n合计：98","invoice"),[])
        self.assertEqual(capture_scan.text_rows("进货单价：2\n吊牌价：19","tag"),[{"tag_price":19}])

    def test_catalog_requires_returned_barcode(self):
        for code in (CODE,"96385074"):
            response={"status":1,"product":{"code":code,"product_name":"Nutella","quantity":"400 g"}}
            with patch.object(label_lookup,"urlopen",return_value=io.BytesIO(json.dumps(response).encode())):
                result=label_lookup.catalog(CODE)
                self.assertEqual(bool(result["items"]),code==CODE)
        with patch.object(label_lookup,"urlopen",side_effect=TimeoutError()):
            self.assertIn("连不上",label_lookup.catalog(CODE)["note"])

    def test_isbn_queries_matching_book_edition(self):
        code="9780132350884"
        with patch.object(label_lookup, "catalog_json", return_value={"title":"Clean Code","isbn_13":[code],"number_of_pages":431}) as fetch:
            book=label_lookup.catalog(code)["items"][0]
        self.assertEqual(book["source"],"Open Library")
        self.assertEqual(book["fields"]["spec"],"431 页")
        self.assertIn(code, fetch.call_args.args[0])

    def test_lookup_query_and_cited_offers(self):
        seen=[]
        def market(query,kind,refresh):
            seen.append(query)
            return {"snapshot":{"offers":[{"title":"北岸 K2 机械键盘","source":"示例商店","price":99,"url":"https://example.com/k2"},
                                          {"title":"手机壳","source":"示例商店","price":1,"url":"https://example.com/case"}]}}
        result=label_lookup.lookup({"name":"机械键盘","style_code":"K2","unit_cost":38,"phone":"13800138000"},market,("",None,None))
        self.assertEqual(seen,["机械键盘 K2"])
        self.assertEqual([item["title"] for item in result["items"]],["北岸 K2 机械键盘"])
        self.assertIn("候选",result["items"][0]["match"])
        self.assertFalse(label_lookup.fields_for_search({"name":"电话 13800138000","barcode":"1234"}))
        with patch.object(label_lookup,"web_lookup",return_value=[]):
            self.assertIn("没有找到",label_lookup.lookup({"name":"独家无货商品"},lambda *a: {},("",None,None))["note"])
        with patch.object(label_lookup,"web_lookup",side_effect=ValueError("offline")):
            data=label_lookup.lookup({"barcode":CODE},lambda *a: {"error":"offline"},("",None,None))
            self.assertEqual(data["items"],[])
            self.assertIn("暂不可用",data["note"])

    def test_retail_site_requires_actual_citation(self):
        text="K2 键盘（官网）"
        response={"status":"completed","output":[{"type":"web_search_call","status":"completed"},{"type":"message",
            "content":[{"type":"output_text","text":text,"annotations":[{"type":"url_citation","start_index":0,"end_index":len(text),"title":"品牌官网","url":"https://example.com/k2"}]}]}]}
        self.assertEqual(site_research.cited_lines(response),[])
        self.assertEqual(len(site_research.cited_lines(response,label_lookup.public_link)),1)
        response["output"][1]["content"][0]["annotations"]=[]
        self.assertEqual(site_research.cited_lines(response,label_lookup.public_link),[])

    def test_catalog_fields_remain_distinct_from_printed_fields(self):
        p,e={},{}
        field_evidence.capture(p,e,{"source":"tag","fields":{"name":"Nutella","barcode":CODE,"tag_price":25},
                                 "catalog_fields":{"name":"Nutella","barcode":CODE}})
        self.assertIn("Open Food Facts",e["sources"]["name"]["source"])
        self.assertEqual(e["sources"]["barcode"]["source"],"吊牌")
        self.assertEqual(p["barcode"],CODE)
        self.assertNotIn("unit_cost",p)
        with self.assertRaisesRegex(ValueError,"没有可保存"):
            field_evidence.capture(p,e,{"source":"tag","fields":{}})
