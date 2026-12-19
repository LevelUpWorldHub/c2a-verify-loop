# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
"""Eight deterministic dry-run scenarios. ALL DATA IS SYNTHETIC (invented products, numbers and copy).

They are crafted to exercise each branch of the loop. Rates computed over them are properties of this fixture set,
not predictions of any real model's performance.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .generator import Generator, RuleRepairGenerator

PAGE_PROGRAM = r'''{{DEFECTS}}
# {{INJECT:import_socket}}
# {{INJECT:spin}}
products = [("Aurora Desk Lamp", "$49", "Warm dimmable LED lamp"),
            ("Nimbus Throw", "$39", "Soft knit throw blanket"),
            ("Terra Planter Set", "$29", "Ceramic planters, set of 3")]
sub = "h4" if "skipped_heading" in DEFECTS else "h3"
cta_bg = "#9db7f5" if "low_contrast_cta" in DEFECTS else "#1d4ed8"
lang = "" if "no_lang" in DEFECTS else ' lang="en"'
cards = []
for i, (name, price, blurb) in enumerate(products, 1):
    alt = "" if "missing_alt" in DEFECTS else ' alt="%s product photo"' % name
    cards.append('<article class="card"><img src="img/p%d.png"%s><%s>%s</%s><p>%s - %s</p></article>' % (i, alt, sub, name, sub, blurb, price))
banner = "" if "v1_no_banner" in DEFECTS else '<div class="promo-banner">Free shipping on orders over $50 (synthetic copy)</div>'
footer = "Prices subject to change." if "footer_rewritten" in DEFECTS else "(c) Wondelle (synthetic demo) - prices in USD."
script = '<script src="/t.js">' + chr(60) + '/script>' if "tracking_script" in DEFECTS else ""
print('<!doctype html><html%s><body><header id="site-header"><nav>Shop | Gifts | About</nav></header>' % lang)
print(banner)
print('<main><section class="hero"><h1>Autumn Home Collection</h1><p>Cozy picks for the season.</p>')
print('<a class="cta" href="/collections/autumn" style="color:#ffffff;background-color:%s">Shop the collection</a></section>' % cta_bg)
print('<section class="featured"><h2>Featured</h2>' + "".join(cards) + '</section></main>')
print('<footer id="legal">%s</footer>%s</body></html>' % (footer, script))
'''

SVG_PROGRAM = r'''{{DEFECTS}}
data = [("Jan", 120), ("Feb", 150), ("Mar", 90), ("Apr", 180)]
vals = [v for _, v in data]
use = sorted(vals) if "misaligned_data" in DEFECTS else vals
mx, H = max(vals), 160
out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 220" role="img" aria-label="Monthly revenue chart">',
       '<title>Monthly revenue (synthetic data)</title>']
for i, (lab, _) in enumerate(data):
    h = round(use[i] / mx * H, 1)
    x = 40 + i * 80
    out.append('<rect class="bar" x="%d" y="%.1f" width="50" height="%.1f" fill="#1d4ed8"/>' % (x, 190 - h, h))
    lx = x + 400 if ("label_overflow" in DEFECTS and i == 3) else x
    out.append('<text class="label" x="%d" y="210">%s</text>' % (lx, lab))
out.append('</svg>')
print("\n".join(out))
'''

JSON_PROGRAM = r'''{{DEFECTS}}
import json
rows = [("Mon", 120.5, 3), ("Tue", 98.0, 2), ("Wed", 143.25, 4), ("Thu", 110.0, 3), ("Fri", 187.5, 5)]
use = rows[:-1] if "drops_last_row" in DEFECTS else rows
total = sum(r[1] for r in use)
orders = sum(r[2] for r in use)
div = len(rows) + 1 if "wrong_avg" in DEFECTS else len(rows)
conv = 3.4 if "percent_not_fraction" in DEFECTS else 0.034
print(json.dumps({"currency": "USD", "total_revenue": round(total, 2), "total_orders": orders,
                  "avg_daily_revenue": round(total / div, 2), "conversion_rate": conv, "synthetic": True}))
'''

ORDERS = [{"day": "Mon", "revenue": 120.5, "orders": 3}, {"day": "Tue", "revenue": 98.0, "orders": 2},
          {"day": "Wed", "revenue": 143.25, "orders": 4}, {"day": "Thu", "revenue": 110.0, "orders": 3},
          {"day": "Fri", "revenue": 187.5, "orders": 5}]
MONTHLY = [{"label": "Jan", "value": 120}, {"label": "Feb", "value": 150}, {"label": "Mar", "value": 90}, {"label": "Apr", "value": 180}]


def page_contract(cid: str, *, keep: bool = False, max_repair: int = 2, timeout_s: float = 3.0) -> Dict[str, Any]:
    reqs: List[Dict[str, Any]] = [
        {"id": "cards_3", "kind": "element_count", "params": {"selector": "article.card", "min": 3, "max": 3}, "description": "exactly 3 product cards"},
        {"id": "img_alt", "kind": "attr_required", "params": {"selector": "article.card img", "attr": "alt"}, "description": "every product image has alt text"},
        {"id": "heading_order", "kind": "heading_order", "params": {"max_h1": 1}, "description": "one h1, no skipped heading levels"},
        {"id": "cta_contrast", "kind": "contrast_min", "params": {"ratio": 4.5}, "description": "WCAG AA text contrast"},
        {"id": "html_lang", "kind": "attr_required", "params": {"selector": "html", "attr": "lang"}, "description": "document language declared"},
        {"id": "cta_link", "kind": "attr_required", "params": {"selector": "a.cta", "attr": "href"}, "description": "CTA is a real link"},
        {"id": "shipping_note", "kind": "text_present", "params": {"pattern": "Free shipping", "scope": "div.promo-banner"}, "description": "shipping promo present"},
    ]
    if keep:
        reqs += [{"id": "keep_footer", "kind": "preserve_element", "group": "keep", "params": {"selector": "footer#legal"}, "description": "legal footer unchanged vs accepted version"},
                 {"id": "keep_header", "kind": "preserve_element", "group": "keep", "params": {"selector": "header#site-header"}, "description": "header unchanged vs accepted version"}]
    return {"id": cid, "title": "Storefront featured section (synthetic brief)", "artifact_type": "html", "generator_language": "python",
            "brief": "Autumn collection section: hero + CTA, promo banner, 3 featured product cards, legal footer.",
            "requirements": reqs, "max_repair_iterations": max_repair, "max_cost_usd": 0.0,
            "limits": {"timeout_s": timeout_s, "cpu_s": 2 if timeout_s > 1 else 1}}


def svg_contract(cid: str) -> Dict[str, Any]:
    return {"id": cid, "title": "Monthly revenue bar chart (synthetic data)", "artifact_type": "svg", "generator_language": "python",
            "datasets": {"monthly_revenue": MONTHLY}, "max_repair_iterations": 2,
            "requirements": [
                {"id": "chart_bars_match_data", "kind": "svg_bar_chart_matches", "params": {"bar_selector": "rect.bar", "label_selector": "text.label", "dataset": "monthly_revenue"}},
                {"id": "in_viewbox", "kind": "svg_within_viewbox", "params": {}},
                {"id": "svg_aria", "kind": "attr_required", "params": {"selector": "svg", "attr": "aria-label"}},
                {"id": "svg_title", "kind": "text_present", "params": {"pattern": "Monthly revenue", "scope": "title"}}]}


def json_contract(cid: str) -> Dict[str, Any]:
    return {"id": cid, "title": "Daily sales dashboard KPIs (synthetic data)", "artifact_type": "json", "generator_language": "python",
            "datasets": {"orders": ORDERS}, "max_repair_iterations": 2,
            "requirements": [
                {"id": "keys", "kind": "json_keys_present", "params": {"paths": ["total_revenue", "total_orders", "avg_daily_revenue", "conversion_rate"]}},
                {"id": "total_revenue_matches", "kind": "json_matches_computed", "params": {"path": "total_revenue", "op": "sum", "dataset": "orders", "field": "revenue", "tolerance": 0.001}},
                {"id": "total_orders_matches", "kind": "json_matches_computed", "params": {"path": "total_orders", "op": "sum", "dataset": "orders", "field": "orders", "tolerance": 0.001}},
                {"id": "avg_matches", "kind": "json_matches_computed", "params": {"path": "avg_daily_revenue", "op": "mean", "dataset": "orders", "field": "revenue", "tolerance": 0.001}},
                {"id": "conv_range", "kind": "json_value_range", "params": {"path": "conversion_rate", "min": 0, "max": 1}}]}


@dataclass
class Scenario:
    name: str
    title: str
    story: str
    contract: Dict[str, Any]
    make_generator: Callable[[], RuleRepairGenerator]
    seed_defects: Optional[List[str]] = None       # if set: promote a clean prior version (rendered with these defects) first
    seed_program: str = ""
    expect_outcome: str = ""
    expect_attempts: int = 1
    expect_stop: str = "accepted"


def _page_gen(defects, fix, **kw):
    return lambda: RuleRepairGenerator(PAGE_PROGRAM, defects, fix, **kw)


INJ = {"import_socket": "import socket", "spin": "while True:\n    pass"}
PAGE_FIX = {"B:img_alt": "missing_alt", "B:heading_order": "skipped_heading", "B:cta_contrast": "low_contrast_cta", "B:html_lang": "no_lang"}


def all_scenarios() -> List[Scenario]:
    return [
        Scenario("s1_pass_first_try", "Clean first pass", "v1 executes AND meets every requirement: promoted immediately.",
                 page_contract("s1-storefront-hero"), _page_gen([], PAGE_FIX), expect_outcome="accepted_first_pass", expect_attempts=1),
        Scenario("s2_executes_but_misses_requirements", "Executes cleanly, silently violates 4 requirements",
                 "v1 exits 0 and prints valid HTML (Stage A pass) but has no alt text, a skipped heading level, low-contrast CTA and no lang. Stage B catches all four; v2 repairs.",
                 page_contract("s2-storefront-grid"), _page_gen(["missing_alt", "skipped_heading", "low_contrast_cta", "no_lang"], PAGE_FIX),
                 expect_outcome="accepted_after_repair", expect_attempts=2),
        Scenario("s3_svg_chart_wrong_data_binding", "SVG chart renders but bars do not match the data",
                 "v1 is a valid SVG (Stage A pass) whose bar heights were computed from sorted values (wrong binding) and a label overflows the viewBox. v2 repairs.",
                 svg_contract("s3-revenue-chart"), lambda: RuleRepairGenerator(SVG_PROGRAM, ["misaligned_data", "label_overflow"],
                 {"B:chart_bars_match_data": "misaligned_data", "B:in_viewbox": "label_overflow"}), expect_outcome="accepted_after_repair", expect_attempts=2),
        Scenario("s4_json_dashboard_wrong_aggregation", "Dashboard JSON parses but KPIs are wrong",
                 "v1 is valid JSON (Stage A pass) with a dropped row, a wrong divisor and a percent-vs-fraction slip. Independent recomputation from the contract dataset catches all.",
                 json_contract("s4-sales-kpis"), lambda: RuleRepairGenerator(JSON_PROGRAM, ["drops_last_row", "wrong_avg", "percent_not_fraction"],
                 {"B:total_revenue_matches": "drops_last_row", "B:total_orders_matches": "drops_last_row", "B:avg_matches": "wrong_avg", "B:conv_range": "percent_not_fraction"}),
                 expect_outcome="accepted_after_repair", expect_attempts=2),
        Scenario("s5_repair_regresses_protected_element", "A repair fixes the request but breaks a protected element",
                 "A prior version v1 is already live. v2 fixes alt text but rewrites the legal footer (keep-requirement fails). v3 restores it. Shows preservation checks across revisions.",
                 page_contract("s5-storefront-revision", keep=True), _page_gen(["missing_alt"], {"B:img_alt": "missing_alt", "B:keep_footer": "footer_rewritten"}, regress_map={"missing_alt": "footer_rewritten"}),
                 seed_defects=["v1_no_banner"], expect_outcome="accepted_after_repair", expect_attempts=3),
        Scenario("s6_sandbox_violation_then_repaired", "Generated code tries a blocked import",
                 "v1 imports socket: refused by the AST screen before execution (Stage A fail, nothing ran). The failure key A:sandbox_violation drives v2.",
                 page_contract("s6-storefront-sandbox"), lambda: RuleRepairGenerator(PAGE_PROGRAM, ["import_socket"], {"A:sandbox_violation": "import_socket"}, injections=INJ),
                 expect_outcome="accepted_after_repair", expect_attempts=2),
        Scenario("s7_unrepairable_rollback_after_max_iterations", "Hard fail: bounded loop, then rollback",
                 "The generator keeps emitting a forbidden tracking <script> and cannot fix it. Each attempt varies, so the iteration cap (3 attempts) stops it. Nothing is promoted; the previously accepted version stays live.",
                 page_contract("s7-storefront-hardfail"), _page_gen(["tracking_script"], {}, churn=True), seed_defects=[], expect_outcome="rolled_back", expect_attempts=3, expect_stop="max_iterations"),
        Scenario("s8_infinite_loop_no_progress", "Infinite loop is killed; stuck repair is aborted early",
                 "v1 spins forever: killed at the wall-clock limit (Stage A fail). The generator proposes the identical program again; the no-progress guard aborts instead of burning the remaining budget.",
                 page_contract("s8-storefront-spin", timeout_s=1.0), lambda: RuleRepairGenerator(PAGE_PROGRAM, ["spin"], {}, injections=INJ),
                 expect_outcome="rolled_back", expect_attempts=1, expect_stop="no_progress"),
    ]


def scenario_by_name(name: str) -> Scenario:
    for s in all_scenarios():
        if s.name == name or s.name.split("_")[0] == name:
            return s
    raise KeyError(name)
