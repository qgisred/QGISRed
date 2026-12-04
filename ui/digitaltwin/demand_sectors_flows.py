# -*- coding: utf-8 -*-
import os
import tempfile
from contextlib import contextmanager

from ..analysis.qgisred_results_binary import getOut_StatLinksProperties


def flow_signs(out_path):
    """Predominant direction of each link: +1 when the mean flow goes from its start node to its end node, -1 the other way."""
    signs = {}
    for link_id, properties in getOut_StatLinksProperties(out_path, "Average").items():
        flow = (properties or {}).get("Flow")
        value = flow.get("Value") if flow else None
        if value is not None and value != 0:
            signs[link_id] = 1 if value > 0 else -1
    return signs


@contextmanager
def flows_option(options, out_path):
    """The options with the flows file the DLL reads, which is removed when the block ends."""
    handle, path = tempfile.mkstemp(suffix=".txt", prefix="DemandSectorsFlows_")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            for link_id, sign in flow_signs(out_path).items():
                file.write("{}\t{}\n".format(link_id, sign))
        yield "{};flowsFile={}".format(options, path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
