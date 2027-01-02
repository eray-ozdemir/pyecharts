import re
from decimal import Decimal
from math import isfinite

from ... import options as opts
from ... import types
from ...charts.chart import Chart, _name_value_items
from ...commons import utils
from ...globals import ChartType
from ...options.series_options import BasicOpts

_DEFAULT_MAX = 100
# Tells a maximum that was left out from an explicit 100
_LEFT_OUT = object()

# If `encode` has no other keys than these, ECharts draws the first element of a list
_VISUAL_KEYS = {
    "tooltip",
    "label",
    "itemName",
    "itemId",
    "itemGroupId",
    "itemChildGroupId",
    "seriesName",
}

# The strings that JavaScript reads as numbers, and the spaces it allows around them
_DECIMAL_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
_OTHER_NUMBER = re.compile(r"0([xX][0-9a-fA-F]+|[oO][0-7]+|[bB][01]+)")
_SPACES = " \t\n\v\f\r\u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    map(chr, range(0x2000, 0x200B))
)


class _FunnelSeries(dict):
    """
    The options of a series that know whether `max_` was left out.

    `max` is an ordinary 100 then, but the chart is rendered with the largest value if
    that is higher, because ECharts draws every value from the maximum up at full width.
    Setting `max` ends this, also if it is set to 100.

    Copies know it as well (`copy`, `deepcopy`, `pickle`), but JSON and `dict(series)`
    only have the 100.
    """

    def __init__(self, options=(), has_default_max: bool = False):
        super().__init__(options)
        self._has_default_max = has_default_max

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        if key == "max":
            self._has_default_max = False

    def update(self, *args, **kwargs):
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def __ior__(self, other):
        self.update(other)
        return self

    def copy(self):
        # Grid and overlap() use this
        return type(self)(self, self._has_default_max)

    def __reduce__(self):
        # The copy module would set `max` again without this
        return type(self), (dict(self), self._has_default_max)

    def rendered(self, chart_options: dict, frames: types.Sequence = ()) -> dict:
        options = dict(self)
        if not self._has_default_max or self.get("max") != _DEFAULT_MAX:
            return options
        largest = max(_get_drawn_values(self), default=_DEFAULT_MAX)
        if largest <= _DEFAULT_MAX or any(map(_hides_items, frames or [chart_options])):
            return options
        if not any(_leaves_out(frame, self.get("encode")) for frame in frames):
            options["max"] = largest
        return options


def _get_list(options, key: str) -> types.Sequence:
    value = options.get(key) if isinstance(options, dict) else None
    return value if isinstance(value, (list, tuple)) else [value]


def _hides_items(options) -> bool:
    """
    Whether the legend hides items from the start, so that ECharts doesn't draw them.
    """
    for legend in _get_list(options, "legend"):
        if isinstance(legend, (BasicOpts, dict)):
            selected = legend.get("selected") or {}
            if legend.get("selectedMode") == "single" or not isinstance(selected, dict):
                return True
            if not all(selected.values()):
                return True
    return False


def _leaves_out(frame, encode) -> bool:
    """
    Whether a funnel in this frame of a Timeline can get `max` or `encode` of another
    one. ECharts merges the frames, so a funnel keeps what it doesn't have itself.
    """
    for item in _get_list(frame, "series"):
        if not isinstance(item, dict):
            return True
        if item.get("type") in (None, ChartType.FUNNEL):
            if item.get("max") in (None, "") or item.get("encode") != encode:
                return True
    return False


def _get_value_index(encode, first_value) -> types.Optional[int]:
    """
    Get which element of a list ECharts draws, or None if it isn't clear.
    """
    encode = {} if encode is None else utils.remove_key_with_none_value(encode)
    if not isinstance(encode, dict):
        return None
    index = encode.pop("value", None)
    if isinstance(index, list) and len(index) < 2:
        index = index[0] if index else None
    if index is None:
        # The value was left out
        return 0 if _VISUAL_KEYS.issuperset(encode) else None
    # ECharts ignores an index that the first item doesn't have
    size = len(first_value) if isinstance(first_value, (list, tuple)) else 1
    return index if type(index) is int and index in range(size) else None


def _to_number(value) -> types.Optional[float]:
    """
    Convert a value as ECharts does, or return None if it isn't a finite number there.
    """
    if isinstance(value, str):
        # float() accepts other strings than JavaScript, such as "1_000"
        value = value.strip(_SPACES)
        if _OTHER_NUMBER.fullmatch(value):
            value = int(value, 0)
        elif not _DECIMAL_NUMBER.fullmatch(value):
            return None
    elif not isinstance(value, (int, float, Decimal)):
        # The integers of NumPy, for example, are sent as null
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def _get_drawn_values(series: dict) -> types.Sequence[types.Numeric]:
    """
    Get the values that ECharts draws, or none if it isn't clear which they are.
    """
    data = series.get("data")
    if not isinstance(data, types.Sequence) or not data:
        return []
    values = [
        item.get("value") if isinstance(item, (BasicOpts, dict)) else item
        for item in data
    ]
    index = _get_value_index(series.get("encode"), values[0])
    if index is None:
        return []

    result = []
    for value in values:
        if isinstance(value, (list, tuple)):
            value = value[index] if index < len(value) else None
        number = _to_number(value)
        if number is not None:
            result.append(number)
    return result


class Funnel(Chart):
    """
    <<< Funnel >>>

    Funnel diagram is suitable for one-way analysis of single process
    with standardized business process, long cycle and multiple links.
    Through comparison of business data of each link in the funnel,
    the link where the potential problems can be found intuitively,
    and then decisions can be made.

    Without `max_`, the maximum is 100 or the largest value, whichever is higher. It
    stays 100 if the legend hides items from the start, and in a Timeline if a frame has
    `max_=None` or another `encode`.

    `options` has 100 until the chart is rendered. Copies of the chart keep the automatic
    maximum. For JSON, use `dump_options()`, which has the final one.
    """

    def add(
        self,
        series_name: str,
        data_pair: types.Sequence[types.Union[types.Sequence, opts.FunnelItem, dict]],
        *,
        color: types.Optional[str] = None,
        color_by: types.Optional[str] = None,
        coordinate_system: types.Optional[str] = None,
        coordinate_system_usage: types.Optional[str] = None,
        coord: types.Union[types.Sequence, types.Numeric, str] = None,
        calendar_index: types.Optional[types.Numeric] = None,
        calendar_id: types.Optional[types.Numeric] = None,
        matrix_index: types.Optional[types.Numeric] = None,
        matrix_id: types.Optional[types.Numeric] = None,
        min_: types.Numeric = 0,
        max_: types.Optional[types.Numeric] = _LEFT_OUT,
        min_size: types.Union[str, types.Numeric] = "0%",
        max_size: types.Union[str, types.Numeric] = "100%",
        orient: str = "vertical",
        sort_: str = "descending",
        gap: types.Numeric = 0,
        is_legend_hover_link: bool = True,
        funnel_align: str = "center",
        label_opts: types.Label = opts.LabelOpts(),
        tooltip_opts: types.Tooltip = None,
        itemstyle_opts: types.ItemStyle = None,
        emphasis_opts: types.Emphasis = None,
        selected_mode: types.Union[bool, str] = False,
        z_level: types.Numeric = 0,
        z: types.Numeric = 2,
        pos_top: types.Union[str, types.Numeric, None] = None,
        pos_left: types.Union[str, types.Numeric, None] = None,
        pos_bottom: types.Union[str, types.Numeric, None] = None,
        pos_right: types.Union[str, types.Numeric, None] = None,
        width: types.Union[str, types.Numeric, None] = None,
        height: types.Union[str, types.Numeric, None] = None,
        dataset_index: types.Optional[types.Numeric] = None,
        encode: types.Union[types.JSFunc, dict, None] = None,
        markpoint_opts: types.MarkPoint = None,
        markline_opts: types.MarkLine = None,
        markarea_opts: types.MarkArea = None,
    ):
        self._append_color(color)
        # An empty sequence is kept as well, items can be added to it later
        data = _name_value_items(data_pair) or data_pair
        names = [item.get("name") for item in data]
        self._extend_unique_legend(name for name in names if name is not None)

        self.options.get("series").append(
            {
                "type": ChartType.FUNNEL,
                "name": series_name,
                "data": data,
                "colorBy": color_by,
                "coordinateSystem": coordinate_system,
                "coordinateSystemUsage": coordinate_system_usage,
                "coord": coord,
                "calendarIndex": calendar_index,
                "calendarId": calendar_id,
                "matrixIndex": matrix_index,
                "matrixId": matrix_id,
                "min": min_,
                "max": _DEFAULT_MAX if max_ is _LEFT_OUT else max_,
                "minSize": min_size,
                "maxSize": max_size,
                "orient": orient,
                "sort": sort_,
                "gap": gap,
                "legendHoverLink": is_legend_hover_link,
                "funnelAlign": funnel_align,
                "label": label_opts,
                "tooltip": tooltip_opts,
                "itemStyle": itemstyle_opts,
                "emphasis": emphasis_opts,
                "selectedMode": selected_mode,
                "zlevel": z_level,
                "z": z,
                "left": pos_left,
                "right": pos_right,
                "top": pos_top,
                "bottom": pos_bottom,
                "width": width,
                "height": height,
                "datasetIndex": dataset_index,
                "encode": encode,
                "markPoint": markpoint_opts,
                "markLine": markline_opts,
                "markArea": markarea_opts,
            }
        )
        if max_ is _LEFT_OUT:
            series = self.options["series"]
            series[-1] = _FunnelSeries(series[-1], has_default_max=True)
        return self
