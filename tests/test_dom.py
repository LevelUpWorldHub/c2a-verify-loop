# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import unittest

from tests.helpers import *  # noqa
from c2a.dom import XmlRejected, parse_html, parse_svg, select

H = '<html lang="en"><body><div id="a" class="x y"><h1>Title</h1><img src="p.png" alt="p"><p>one <b>two</b></p></div><div class="x"><p>three</p></div></body></html>'


class DomTests(unittest.TestCase):
    def setUp(self):
        self.r = parse_html(H)

    def test_tag_select(self):
        self.assertEqual(len(select(self.r, "p")), 2)

    def test_class_and_id(self):
        self.assertEqual(len(select(self.r, ".x")), 2)
        self.assertEqual(len(select(self.r, "div#a")), 1)
        self.assertEqual(len(select(self.r, "div.x.y")), 1)

    def test_descendant(self):
        self.assertEqual([n.text() for n in select(self.r, "div.x p")], ["one two", "three"])
        self.assertEqual(len(select(self.r, "#a p")), 1)

    def test_attr_selector(self):
        self.assertEqual(len(select(self.r, "img[alt]")), 1)
        self.assertEqual(len(select(self.r, "img[alt=p]")), 1)
        self.assertEqual(len(select(self.r, "img[alt=q]")), 0)

    def test_void_elements_do_not_nest(self):
        self.assertEqual(len(select(self.r, "div#a > p".replace(" > ", " "))), 1)
        img = select(self.r, "img")[0]
        self.assertEqual(img.children, [])

    def test_text_and_case(self):
        r = parse_html("<DIV CLASS='K'><H1>Hi</H1></DIV>")
        self.assertEqual(select(r, "h1")[0].text(), "Hi")
        self.assertEqual(len(select(r, "div.K")), 1)

    def test_unclosed_tags_tolerated(self):
        r = parse_html("<div><p>a<p>b</div>")
        self.assertEqual(len(select(r, "p")), 2)

    def test_outer_is_attr_order_insensitive(self):
        a = select(parse_html('<i id="1" class="c">t</i>'), "i")[0].outer()
        b = select(parse_html('<i class="c" id="1">t</i>'), "i")[0].outer()
        self.assertEqual(a, b)

    def test_svg_parse_namespaced(self):
        r = parse_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect class="bar" height="3"/></svg>')
        self.assertEqual(select(r, "rect.bar")[0].attrs["height"], "3")
        self.assertIn("viewbox", r.children[0].attrs)

    def test_svg_rejects_doctype_and_entities(self):
        with self.assertRaises(XmlRejected):
            parse_svg('<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>')

    def test_svg_rejects_malformed(self):
        with self.assertRaises(XmlRejected):
            parse_svg("<svg><rect></svg>")

    def test_bad_selector(self):
        with self.assertRaises(ValueError):
            select(self.r, "div > p")


if __name__ == "__main__":
    unittest.main()
