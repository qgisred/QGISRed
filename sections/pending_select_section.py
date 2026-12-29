# -*- coding: utf-8 -*-
from contextlib import suppress

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QPushButton

from ..compat import QGIS_INFO


class PendingSelectSection:
    """Properties, Tree and the Scenario manager leave their state in the DLL while the user picks on the map.

    No other QGISRed tool may run in between, so the toolbar is disabled until the pick ends; and if the
    user leaves the pick for another map tool, the dialog comes back instead of staying half-open.

    A pick of several elements has no click that ends it: it shows a notice with a button to go back, and
    may keep enabled the action that opens its dialog.
    """

    _pendingSelect = None

    def beginPendingSelect(self, toolKey, reopen, alsoKeep=(), notice=None):
        self.endPendingSelect()
        tool = self.myMapTools.get(toolKey)
        keep = [tool.action() if tool is not None else None] + list(alsoKeep)
        disabled = [
            action for action in self.actions
            if not any(action is kept for kept in keep) and action.isEnabled()
        ]
        for action in disabled:
            action.setEnabled(False)
        self._pendingSelect = {"toolKey": toolKey, "reopen": reopen, "disabled": disabled, "notice": None}
        if notice is not None:
            self._pendingSelect["notice"] = self._showPendingNotice(*notice)
        with suppress(Exception):
            self.iface.mapCanvas().mapToolSet.connect(self._onPendingSelectToolSet)

    def endPendingSelect(self):
        pending = self._pendingSelect
        if pending is None:
            return
        self._pendingSelect = None
        with suppress(Exception):
            self.iface.mapCanvas().mapToolSet.disconnect(self._onPendingSelectToolSet)
        if pending.get("notice") is not None:
            with suppress(Exception):
                self.iface.messageBar().popWidget(pending["notice"])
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

    def _showPendingNotice(self, text, buttonText):
        bar = self.iface.messageBar()
        widget = bar.createMessage("QGISRed", text)
        button = QPushButton(buttonText, widget)
        button.clicked.connect(self._returnFromPendingSelect)
        widget.layout().addWidget(button)
        bar.pushWidget(widget, QGIS_INFO, 0)
        return widget

    def _returnFromPendingSelect(self, _checked=False):
        pending = self._pendingSelect
        if pending is None:
            return
        reopen = pending["reopen"]
        self.endPendingSelect()
        QTimer.singleShot(0, reopen)
