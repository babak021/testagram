from django.test import SimpleTestCase
from insights import viz


class Viz(SimpleTestCase):
    def test_gauge_verdict_matches_range_and_bar_never_overflows(self):
        cur = {"sends": 0.1, "likes_r": 3.0, "saves_r": 1.2, "eng": 22.9}
        g = {x["label"]: x for x in viz.gauges(cur)}
        self.assertEqual(g["ارسال برای دیگران"]["tone"], "err")
        self.assertEqual(g["لایک"]["verdict"], "معمولی")        # 2-8 normal, 3 is below the midpoint
        self.assertEqual(g["نرخ تعامل کل"]["verdict"], "عالی")
        self.assertTrue(all(0 <= x["p"] <= 100 for x in g.values()))

    def test_chart_peak_dot_is_inside_box_and_empty_series_is_none(self):
        c = viz.chart([0, 0, 9, 0, 0], list("abcde"))
        self.assertEqual(c["pdate"], "c"); self.assertTrue(0 <= c["px"] <= 100 and 0 <= c["py"] <= 100)
        self.assertIsNone(viz.chart([0, 0, 0], list("abc")))
