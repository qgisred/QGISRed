# -*- coding: utf-8 -*-
from contextlib import suppress

from qgis.PyQt.QtCore import QTimer


class PendingSelectSection:
    """Properties and Tree leave their state in the DLL while the user picks an element on the map.

    No other QGISRed tool may run in between, so the toolbar is disabled until the pick ends; and if the
    user leaves the pick for another map tool, the dialog comes back instead of staying half-open.
    """

    _pendingSelect = None

    def beginPendingSelect(self, toolKey, reopen):
        self.endPendingSelect()
        tool = self.myMapTools.get(toolKey)
        keep = tool.action() if tool is not None else None
        disabled = [action for action in self.actions if action is not keep and action.isEnabled()]
        for action in disabled:
            action.setEnabled(False)
        self._pendingSelect = {"toolKey": toolKey, "reopen": reopen, "disabled": disabled}
        with suppress(Exception):
            self.iface.mapCanvas().mapToolSet.connect(self._onPendingSelectToolSet)

    def endPendingSelect(self):
        pending = self._pendingSelect
        if pending is None:
            return
        self._pendingSelect = None
        with suppress(Exception):
            self.iface.mapCanvas().mapToolSet.disconnect(self._onPendingSelectToolSet)
        for action in pending["disabled"]:
            with suppress(RuntimeError):
                action.setEnabled(True)

    def _onPendingSelectToolSet(self, newTool, _oldTool=None):
        pending = self._pendingSelect
        if pending is None:
            return
        if newTool is not None and newTool is self.myMapTools.get(pending["toolKey"]):
            return
        reopen = pending["reopen"]
        self.endPendingSelect()
        QTimer.singleShot(0, reopen)
