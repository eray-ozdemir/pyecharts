import copy
import json
import pickle
import re
import unittest
from decimal import Decimal
from itertools import permutations
from unittest.mock import patch

import numpy as np

from pyecharts import options as opts
from pyecharts.charts import Bar, Funnel, Grid, Timeline
from pyecharts.commons.utils import JsCode
from pyecharts.faker import Faker


class TestFunnelChart(unittest.TestCase):
    def test_funnel_shows_items_added_before_rendering(self):
        items = [opts.FunnelItem("A", 1)]
        chart = Funnel().add("a", items)
        items.append(opts.FunnelItem("B", 2))
        data = json.loads(chart.dump_options())["series"][0]["data"]
        self.assertEqual(["A", "B"], [item["name"] for item in data])

    def test_funnel_shows_items_added_to_an_empty_list(self):
        items = []
        chart = Funnel().add("a", items)
        items.append(opts.FunnelItem("A", 1))
        data = json.loads(chart.dump_options())["series"][0]["data"]
        self.assertEqual(["A"], [item["name"] for item in data])

    def test_funnel_does_not_change_the_given_pairs(self):
        pairs = [("A", 1), opts.FunnelItem("B", 2)]
        before = list(pairs)
        Funnel().add("a", pairs)
        self.assertEqual(before, pairs)

    def test_funnel_dict_items(self):
        item = {"name": "A", "value": 1, "itemStyle": {"color": "red"}}
        chart = Funnel().add("a", [item, ("B", 2), opts.FunnelItem("C", 3)])
        data = json.loads(chart.dump_options())["series"][0]["data"]
        self.assertEqual([item, {"name": "B", "value": 2}], data[:2])
        self.assertEqual(["A", "B", "C"], chart.options["legend"][0]["data"])
        self.assertEqual("C", data[2]["name"])

    def test_funnel_max(self):
        def get_max(data, **kwargs):
            chart = Funnel().add("a", data, **kwargs)
            return json.loads(chart.dump_options())["series"][0].get("max")

        visits = [("Visit", 10000), ("Cart", 5000), ("Order", 2000), ("Pay", 1000)]
        self.assertEqual(10000, get_max(visits))
        # Other values that ECharts reads as numbers, next to some that it doesn't
        for data in (
            [opts.FunnelItem("A", 250), {"name": "B", "value": 50}],
            [("A", "250"), ("B", None), ("C", "-"), ("D", float("nan"))],
            [("A", Decimal(250)), ("B", float("inf")), ("C", 10**340)],
            [("A", [250, 900]), ("B", [])],
            # The integers of NumPy are sent as null
            [("A", 250), ("B", np.int64(900))],
        ):
            with self.subTest(data=data):
                self.assertEqual(250, get_max(data))

        self.assertEqual(100, get_max([("A", 80), ("B", 40)]))
        self.assertEqual(100, get_max([]))
        self.assertEqual(100, get_max(visits, max_=100))
        self.assertIsNone(get_max(visits, max_=None))

    def test_funnel_max_of_strings(self):
        for text, expected in (
            # JavaScript reads these as numbers
            ("1000", 1000),
            ("\u00a0+1.e3\n", 1000),
            ("0x400", 1024),
            ("0b1111101000", 1000),
            ("0O1750", 1000),
            # Python reads these as well, but JavaScript doesn't
            ("1_000", 100),
            ("0x4_00", 100),
            ("\uff11\uff10\uff10\uff10", 100),
            # Not a number, or too large for one
            ("1,000", 100),
            ("Infinity", 100),
            ("1e400", 100),
            ("0x" + "f" * 300, 100),
        ):
            with self.subTest(text=text):
                chart = Funnel().add("a", [("A", 80), ("B", 20), ("C", text)])
                series = json.loads(chart.dump_options())["series"]
                self.assertEqual(expected, series[0]["max"])

    def test_funnel_max_of_the_encoded_value(self):
        first_is_high = [("A", [1000, 80]), ("B", [500, 20])]
        second_is_high = [("A", [80, 1000]), ("B", [20, 400])]
        numbers = [("A", 1000), ("B", 500)]
        for data, encode, expected in (
            (first_is_high, {"value": 0}, 1000),
            (first_is_high, {"value": 1}, 100),
            (second_is_high, {"value": 0}, 100),
            (second_is_high, {"value": 1}, 1000),
            (second_is_high, {"value": [1]}, 1000),
            # Without a value, ECharts uses the first element
            (first_is_high, {"tooltip": [0, 1]}, 1000),
            (second_is_high, {"itemName": 0, "tooltip": [0, 1]}, 100),
            (numbers, {"tooltip": [0]}, 1000),
            (numbers, {"value": None}, 1000),
            (numbers, {"value": []}, 1000),
            # It isn't clear which the value is, so the maximum stays as it is
            (first_is_high, {"x": 0}, 100),
            (first_is_high, {"value": "score"}, 100),
            (first_is_high, {"value": 2}, 100),
            (first_is_high, {"value": [1, 0]}, 100),
            (first_is_high, {"value": np.int64(1)}, 100),
            (first_is_high, JsCode("{value: 1}"), 100),
        ):
            with self.subTest(data=data, encode=encode):
                chart = Funnel().add("a", data, encode=encode)
                series = json.loads(chart.dump_options_with_quotes())["series"]
                self.assertEqual(expected, series[0]["max"])

    @patch("pyecharts.render.engine.write_utf8_html_file")
    def test_funnel_max_of_items_changed_before_rendering(self, fake_writer):
        data = [{"name": "A", "value": 1000}, {"name": "B", "value": 500}]
        chart = Funnel().add("default", data).add("given", data, max_=2000)
        chart.add("set later", data).options["series"][2]["max"] = 400

        def render_max():
            chart.render()
            _, content = fake_writer.call_args[0]
            return [float(value) for value in re.findall(r'"max": ([\d.]+)', content)]

        self.assertEqual([1000, 2000, 400], render_max())
        data[0]["value"], data[1]["value"] = 80, 20
        self.assertEqual([100, 2000, 400], render_max())
        data.append({"name": "C", "value": 250})
        self.assertEqual([250, 2000, 400], render_max())

    def test_funnel_max_taken_from_another_chart(self):
        # It is an ordinary number in the options, also if it was left out
        saved = Funnel().add("a", [("A", 80)]).options["series"][0]["max"]
        self.assertIs(int, type(saved))
        for max_ in (saved, json.loads(json.dumps(saved)), copy.deepcopy(saved)):
            chart = Funnel().add("b", [("A", 1000), ("B", 500)], max_=max_)
            series = json.loads(chart.dump_options())["series"]
            self.assertEqual(100, series[0]["max"])

    def test_funnel_max_of_json_options(self):
        # JSON only has the number, so the rendered options have to be used for it
        chart = Funnel().add("a", [("A", 1000), ("B", 500)])
        rendered = chart.dump_options_with_quotes()
        raw = json.dumps(chart.options, default=lambda value: value.opts)
        for options, expected in ((rendered, 1000), (raw, 100)):
            other = Funnel()
            other.options = json.loads(options)
            series = json.loads(other.dump_options())["series"]
            self.assertEqual(expected, series[0]["max"])

    def test_funnel_max_in_a_timeline(self):
        high = [("A", [1000, 8]), ("B", [500, 2])]
        low = [("A", [80, 8]), ("B", [20, 2])]
        left_out = Funnel().add("a", high)
        given = Funnel().add("a", low, max_=100)

        def get_max(*charts):
            timeline = Timeline()
            for chart in charts:
                timeline.add(chart, str(len(timeline.options["options"])))
            frames = json.loads(timeline.dump_options_with_quotes())["options"]
            return [frame["series"][0].get("max") for frame in frames]

        charts = [left_out, Funnel().add("a", low), given]
        self.assertEqual([1000, 100, 100], get_max(*charts))
        # A funnel without a maximum keeps that of the frame shown before, which is 100
        none = Funnel().add("a", low, max_=None)
        empty = Funnel().add("a", low, max_="")
        for other in (none, empty):
            for charts in permutations([left_out, other, given]):
                expected = [None if chart is other else 100 for chart in charts]
                self.assertEqual(expected, get_max(*charts))
        self.assertEqual(1000, left_out.get_options()["series"][0]["max"])

        # It keeps `encode` as well, so this has to be the same in all frames
        for encode, other_encode, expected in (
            ({"value": 0}, {"value": 0}, 1000),
            ({"value": 0}, {"value": 1}, 100),
            (None, {"value": 1}, 100),
            (None, {"x": 0}, 100),
            (None, JsCode("{value: 1}"), 100),
        ):
            first = Funnel().add("a", high, encode=encode)
            second = Funnel().add("a", low, encode=other_encode)
            self.assertEqual([expected, 100], get_max(first, second))

        # A frame that was changed by hand can have nothing but data
        for series in ([{"data": [80, 20]}], JsCode("[{data: [80, 20]}]")):
            timeline = Timeline().add(left_out, "1").add(left_out, "2")
            timeline.options["options"][1]["series"] = series
            frames = json.loads(timeline.dump_options_with_quotes())["options"]
            self.assertEqual(100, frames[0]["series"][0]["max"])

    def test_funnel_max_with_hidden_items(self):
        data = [("Total", 5000), ("A", 80), ("B", 40)]
        for legend_opts, expected in (
            (opts.LegendOpts(selected_map={"Total": True}), 5000),
            (opts.LegendOpts(selected_map={"Total": False}), 100),
            (opts.LegendOpts(selected_mode="single"), 100),
        ):
            chart = Funnel().add("a", data).set_global_opts(legend_opts=legend_opts)
            timeline = Timeline().add(chart, "1")
            for options in (chart.get_options(), timeline.get_options()["options"][0]):
                self.assertEqual(expected, options["series"][0]["max"])

    def test_funnel_max_in_other_charts_and_copies(self):
        data = [("A", 1000), ("B", 500)]
        chart = Funnel().add("left out", data).add("given", data, max_=100)
        for name in ("set", "updated", "merged"):
            chart.add(name, data)
        chart.options["series"][2]["max"] = 100
        chart.options["series"][3].update(max=100, z=3)
        chart.options["series"][4] |= {"max": 100}
        expected = [1000, 100, 100, 100, 100]

        def get_max(options):
            series = [s for s in options["series"] if s["type"] == "funnel"]
            return [item["max"] for item in series]

        for other in (
            chart,
            copy.copy(chart),
            copy.deepcopy(chart),
            pickle.loads(pickle.dumps(chart)),
            Grid().add(chart, opts.GridOpts()),
            Grid().add(Bar(), opts.GridOpts()).add(chart, opts.GridOpts()),
            Bar().overlap(chart),
        ):
            self.assertEqual(expected, get_max(json.loads(other.dump_options())))

        small = Funnel().add("small", [("A", 80), ("B", 20)])
        timeline = Timeline().add(chart, "1").add(small, "2")
        frames = json.loads(timeline.dump_options())["options"]
        self.assertEqual(expected, get_max(frames[0]))
        self.assertEqual([100], get_max(frames[1]))

    def test_custom_legend_entries(self):
        first = {"name": "A", "icon": "circle"}
        entries = [first, "B", "A", {"name": "A", "icon": "rect"}]
        chart = Funnel().set_global_opts(legend_opts={"data": entries})
        chart.add("next", [("A", 1), ("C", 2), ("C", 3)])
        self.assertEqual(chart.options["legend"][0]["data"], [first, "B", "C"])
        self.assertEqual(first["icon"], "circle")

    @patch("pyecharts.render.engine.write_utf8_html_file")
    def test_funnel_base(self, fake_writer):
        c = Funnel().add("商品", [list(z) for z in zip(Faker.choose(), Faker.values())])
        c.render()
        _, content = fake_writer.call_args[0]
        self.assertEqual(c.theme, "white")
        self.assertEqual(c.renderer, "canvas")

    @patch("pyecharts.render.engine.write_utf8_html_file")
    def test_funnel_item_base(self, fake_writer):
        funnel_item = [
            opts.FunnelItem(name=d[0], value=d[1])
            for d in list(zip(Faker.choose(), Faker.values()))
        ]
        c = (
            Funnel()
            .add("商品", funnel_item)
            .set_global_opts(title_opts=opts.TitleOpts(title="Funnel-基本示例"))
        )
        c.render()
        _, content = fake_writer.call_args[0]
        self.assertEqual(c.theme, "white")
        self.assertEqual(c.renderer, "canvas")

    def test_funnel_legend_keeps_data_order(self):
        names = ["Visit", "Cart", "Order", "Pay", "Ship", "Review", "Return"]
        c = (
            Funnel()
            .add("a", [(name, 1) for name in names])
            .add("b", [("Cart", 1), ("Refund", 1)])
        )
        self.assertEqual(c.options["legend"][0]["data"], names + ["Refund"])

        c = Funnel().add("a", [(3, 30), (1, 20), (2, 10)])
        self.assertEqual(c.options["legend"][0]["data"], [3, 1, 2])
