# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import json
import unittest

from tests.helpers import *  # noqa
from c2a.contract import contract_from_dict
from c2a.sandbox import ExecResult
from c2a.verifier import (FAIL, PASS, UNRESOLVED, contrast_ratio, execution_gate, parse_color, requirement_verifier)


def stage_b(contract, text, baseline=None, source=""):
    a, parsed = execution_gate(contract, ExecResult("static", 0, text))
    assert a.passed, a
    return requirement_verifier(contract, parsed, text, source, baseline)


def status(sb, rid):
    return next(r.status for r in sb.results if r.id == rid)


def hc(reqs, **kw):
    return html_contract(reqs, **kw)


class StageATests(unittest.TestCase):
    def test_pass_html(self):
        a, p = execution_gate(hc([{"id": "r", "kind": "element_count", "params": {"selector": "p"}}]), ExecResult("static", 0, "<p>x</p>"))
        self.assertTrue(a.passed)

    def test_empty_output_fails(self):
        c = hc([{"id": "r", "kind": "element_count", "params": {"selector": "p"}}])
        a, _ = execution_gate(c, ExecResult("ok", 0, "  \n"))
        self.assertEqual((a.passed, a.category), (False, "empty"))

    def test_text_only_html_has_no_elements(self):
        c = hc([{"id": "r", "kind": "element_count", "params": {"selector": "p"}}])
        a, _ = execution_gate(c, ExecResult("ok", 0, "just text"))
        self.assertEqual(a.category, "unparseable")

    def test_runtime_error_category(self):
        c = hc([{"id": "r", "kind": "element_count", "params": {"selector": "p"}}])
        a, _ = execution_gate(c, ExecResult("exit_nonzero", 1, "", "Traceback\nValueError: x"))
        self.assertEqual(a.category, "runtime_error")

    def test_timeout_and_violation_categories(self):
        c = hc([{"id": "r", "kind": "element_count", "params": {"selector": "p"}}])
        self.assertEqual(execution_gate(c, ExecResult("timeout", None, "", "k"))[0].category, "timeout")
        self.assertEqual(execution_gate(c, ExecResult("sandbox_violation", violations=["import os"]))[0].category, "sandbox_violation")

    def test_json_invalid(self):
        c = contract_from_dict({"id": "j1", "artifact_type": "json", "generator_language": "static",
                                "requirements": [{"id": "k", "kind": "json_keys_present", "params": {"paths": ["a"]}}]})
        a, _ = execution_gate(c, ExecResult("static", 0, "{not json"))
        self.assertEqual(a.category, "unparseable")

    def test_svg_wrong_root(self):
        c = contract_from_dict(svg_contract("sv"))
        a, _ = execution_gate(c, ExecResult("static", 0, "<g/>"))
        self.assertFalse(a.passed)

    def test_svg_doctype_refused(self):
        c = contract_from_dict(svg_contract("sv"))
        a, _ = execution_gate(c, ExecResult("static", 0, '<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>'))
        self.assertFalse(a.passed)


class StageBHtmlTests(unittest.TestCase):
    def test_element_count_bounds(self):
        c = hc([{"id": "n", "kind": "element_count", "params": {"selector": "li", "min": 2, "max": 3}}])
        self.assertEqual(status(stage_b(c, "<ul><li>1</li></ul>"), "n"), FAIL)
        self.assertEqual(status(stage_b(c, "<ul><li>1</li><li>2</li></ul>"), "n"), PASS)
        self.assertEqual(status(stage_b(c, "<ul>" + "<li>x</li>" * 4 + "</ul>"), "n"), FAIL)

    def test_alt_required(self):
        c = hc([{"id": "alt", "kind": "attr_required", "params": {"selector": "img", "attr": "alt"}}])
        self.assertEqual(status(stage_b(c, '<img src="a.png">'), "alt"), FAIL)
        self.assertEqual(status(stage_b(c, '<img src="a.png" alt="">'), "alt"), FAIL)
        self.assertEqual(status(stage_b(c, '<img src="a.png" alt="ok">'), "alt"), PASS)

    def test_attr_required_no_match_fails(self):
        c = hc([{"id": "alt", "kind": "attr_required", "params": {"selector": "img", "attr": "alt"}}])
        self.assertEqual(status(stage_b(c, "<p>none</p>"), "alt"), FAIL)

    def test_text_present_scope_and_case(self):
        c = hc([{"id": "t", "kind": "text_present", "params": {"pattern": "free shipping", "scope": "div.b"}}])
        self.assertEqual(status(stage_b(c, '<div class="b">Free Shipping today</div>'), "t"), PASS)
        self.assertEqual(status(stage_b(c, '<div class="c">Free shipping</div><div class="b">x</div>'), "t"), FAIL)
        self.assertEqual(status(stage_b(c, "<p>Free shipping</p>"), "t"), FAIL)  # scope missing -> fail

    def test_text_present_literal(self):
        c = hc([{"id": "t", "kind": "text_present", "params": {"pattern": "$50 (x)", "literal": True}}])
        self.assertEqual(status(stage_b(c, "<p>over $50 (x)</p>"), "t"), PASS)

    def test_heading_order(self):
        c = hc([{"id": "h", "kind": "heading_order", "params": {}}])
        self.assertEqual(status(stage_b(c, "<h1>a</h1><h2>b</h2><h3>c</h3>"), "h"), PASS)
        self.assertEqual(status(stage_b(c, "<h1>a</h1><h3>c</h3>"), "h"), FAIL)
        self.assertEqual(status(stage_b(c, "<h2>a</h2>"), "h"), FAIL)
        self.assertEqual(status(stage_b(c, "<h1>a</h1><h1>b</h1>"), "h"), FAIL)
        self.assertEqual(status(stage_b(c, "<h1>a</h1><h2>b</h2><h1>c</h1>".replace("<h1>c</h1>", "")), "h"), PASS)

    def test_contrast(self):
        c = hc([{"id": "c", "kind": "contrast_min", "params": {"ratio": 4.5}}])
        self.assertEqual(status(stage_b(c, '<p style="color:#777777;background-color:#ffffff">x</p>'), "c"), FAIL)  # 4.48
        self.assertEqual(status(stage_b(c, '<p style="color:#767676;background-color:#ffffff">x</p>'), "c"), PASS)  # 4.54
        self.assertEqual(status(stage_b(c, "<p>default black on white</p>"), "c"), PASS)

    def test_contrast_inherited_background(self):
        c = hc([{"id": "c", "kind": "contrast_min", "params": {"ratio": 4.5}}])
        self.assertEqual(status(stage_b(c, '<div style="background:#000000"><p style="color:#111111">x</p></div>'), "c"), FAIL)

    def test_contrast_unparseable_is_unresolved(self):
        c = hc([{"id": "c", "kind": "contrast_min", "params": {"ratio": 4.5}}])
        sb = stage_b(c, '<p style="color:hsl(1,2%,3%)">x</p>')
        self.assertEqual(status(sb, "c"), UNRESOLVED)
        self.assertFalse(sb.passed)  # unresolved mandatory requirement fails closed

    def test_color_helpers(self):
        self.assertEqual(parse_color("#fff"), (255, 255, 255))
        self.assertEqual(parse_color("rgb(0,0,128)"), (0, 0, 128))
        self.assertIsNone(parse_color("rgb(0,0,300)"))
        self.assertAlmostEqual(contrast_ratio((0, 0, 0), (255, 255, 255)), 21.0, places=1)

    def test_optional_requirement_does_not_block(self):
        c = hc([{"id": "a", "kind": "element_count", "params": {"selector": "p"}},
                {"id": "opt", "kind": "element_count", "params": {"selector": "table"}, "mandatory": False}])
        sb = stage_b(c, "<p>x</p>")
        self.assertTrue(sb.passed)
        self.assertEqual(status(sb, "opt"), FAIL)

    def test_verifier_error_fails_closed(self):
        c = hc([{"id": "a", "kind": "element_count", "params": {"selector": "div > p"}}])
        sb = stage_b(c, "<div><p>x</p></div>")
        self.assertEqual(status(sb, "a"), UNRESOLVED)
        self.assertFalse(sb.passed)


class ForbiddenTests(unittest.TestCase):
    CASES = {"no_script_tag": "<p>x</p><script>1" + chr(60) + "/script>", "no_js_url": '<a href="javascript:alert(1)">x</a>',
             "no_inline_handler": '<p onclick="x()">y</p>', "no_embed_frames": '<iframe src="a"></iframe>',
             "no_external_resource": '<img src="https://evil.example/p.png" alt="x">'}

    def test_baseline_forbidden_patterns_all_fire(self):
        c = hc([{"id": "a", "kind": "element_count", "params": {"selector": "p", "min": 0}}])
        for fid, html in self.CASES.items():
            sb = stage_b(c, html)
            self.assertFalse(sb.passed, fid)
            self.assertIn("forbidden:" + fid, sb.failed_ids())

    def test_clean_markup_passes_baseline(self):
        c = hc([{"id": "a", "kind": "element_count", "params": {"selector": "p"}}])
        self.assertTrue(stage_b(c, '<p>one</p><a href="/x">ok</a><img src="img/a.png" alt="a">').passed)

    def test_svg_xmlns_is_not_external_resource(self):
        sb = stage_b(contract_from_dict(svg_contract("sv")), '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" aria-label="a"><title>Monthly revenue</title></svg>')
        self.assertNotIn("forbidden:no_external_resource", sb.failed_ids())

    def test_contract_forbidden_text_and_source_targets(self):
        c = hc([{"id": "a", "kind": "element_count", "params": {"selector": "p"}}],
               forbidden=[{"id": "lorem", "pattern": "lorem ipsum", "target": "text", "ignore_case": True},
                          {"id": "secret", "pattern": "sk-[A-Za-z0-9]{8,}", "target": "source"}])
        self.assertIn("forbidden:lorem", stage_b(c, "<p>Lorem Ipsum dolor</p>").failed_ids())
        self.assertIn("forbidden:secret", stage_b(c, "<p>x</p>", source="KEY='sk-ABCDEFGH12'").failed_ids())
        self.assertTrue(stage_b(c, "<p>fine</p>", source="ok").passed)


class SvgJsonTests(unittest.TestCase):
    def svg(self, bars, labels=("Jan", "Feb", "Mar", "Apr"), extra="", vb="0 0 400 220"):
        body = "".join('<rect class="bar" x="%d" y="10" width="10" height="%s"/>' % (i * 20, h) for i, h in enumerate(bars))
        body += "".join('<text class="label" x="%d" y="200">%s</text>' % (i * 20, l) for i, l in enumerate(labels))
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s" aria-label="a"><title>Monthly revenue</title>%s%s</svg>' % (vb, body, extra)

    def test_bar_chart_proportional_pass(self):
        sb = stage_b(contract_from_dict(svg_contract("sv")), self.svg([120, 150, 90, 180]))
        self.assertTrue(sb.passed, sb.failed_ids())

    def test_bar_chart_scale_invariant(self):
        sb = stage_b(contract_from_dict(svg_contract("sv")), self.svg([60, 75, 45, 90]))
        self.assertEqual(status(sb, "chart_bars_match_data"), PASS)

    def test_bar_chart_wrong_binding_fails(self):
        sb = stage_b(contract_from_dict(svg_contract("sv")), self.svg([90, 120, 150, 180]))
        self.assertEqual(status(sb, "chart_bars_match_data"), FAIL)

    def test_bar_chart_wrong_count_and_labels(self):
        c = contract_from_dict(svg_contract("sv"))
        self.assertEqual(status(stage_b(c, self.svg([120, 150, 90])), "chart_bars_match_data"), FAIL)
        self.assertEqual(status(stage_b(c, self.svg([120, 150, 90, 180], labels=("Jan", "Feb", "Mar", "May"))), "chart_bars_match_data"), FAIL)

    def test_within_viewbox(self):
        c = contract_from_dict(svg_contract("sv"))
        sb = stage_b(c, self.svg([120, 150, 90, 180], extra='<text x="500" y="10">far</text>'))
        self.assertEqual(status(sb, "in_viewbox"), FAIL)

    def test_transform_is_unresolved(self):
        c = contract_from_dict(svg_contract("sv"))
        sb = stage_b(c, self.svg([120, 150, 90, 180], extra='<rect x="1" y="1" width="1" height="1" transform="translate(999,0)"/>'))
        self.assertEqual(status(sb, "in_viewbox"), UNRESOLVED)

    def jc(self):
        return contract_from_dict(json_contract("jc"))

    def good(self):
        return {"total_revenue": 659.25, "total_orders": 17, "avg_daily_revenue": 131.85, "conversion_rate": 0.034}

    def test_json_all_good(self):
        self.assertTrue(stage_b(self.jc(), json.dumps(self.good())).passed)

    def test_json_wrong_sum_detected_independently(self):
        g = self.good()
        g["total_revenue"] = 471.75
        sb = stage_b(self.jc(), json.dumps(g))
        self.assertEqual(sb.failed_ids(), ["total_revenue_matches"])

    def test_json_missing_key(self):
        g = self.good()
        del g["conversion_rate"]
        self.assertIn("keys", stage_b(self.jc(), json.dumps(g)).failed_ids())

    def test_json_string_number_rejected(self):
        g = self.good()
        g["total_orders"] = "17"
        self.assertIn("total_orders_matches", stage_b(self.jc(), json.dumps(g)).failed_ids())

    def test_json_range(self):
        g = self.good()
        g["conversion_rate"] = 3.4
        self.assertEqual(stage_b(self.jc(), json.dumps(g)).failed_ids(), ["conv_range"])


class PreserveTests(unittest.TestCase):
    C = [{"id": "keep", "kind": "preserve_element", "group": "keep", "params": {"selector": "footer#f"}}]
    BASE = '<main><p>a</p></main><footer id="f">Legal</footer>'

    def test_unchanged_passes(self):
        self.assertEqual(status(stage_b(hc(self.C), '<main><p>NEW</p></main><footer id="f">Legal</footer>', self.BASE), "keep"), PASS)

    def test_changed_fails(self):
        self.assertEqual(status(stage_b(hc(self.C), '<main><p>a</p></main><footer id="f">Legal!</footer>', self.BASE), "keep"), FAIL)

    def test_removed_fails(self):
        self.assertEqual(status(stage_b(hc(self.C), "<main><p>a</p></main>", self.BASE), "keep"), FAIL)

    def test_no_baseline_unresolved_fails_closed(self):
        sb = stage_b(hc(self.C), self.BASE)
        self.assertEqual(status(sb, "keep"), UNRESOLVED)
        self.assertFalse(sb.passed)


if __name__ == "__main__":
    unittest.main()
