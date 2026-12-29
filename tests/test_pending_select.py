# -*- coding: utf-8 -*-
import pytest

from QGISRed.sections import pending_select_section
from QGISRed.sections.pending_select_section import PendingSelectSection


class FakeAction:
    def __init__(self, enabled=True):
        self.enabled = enabled

    def isEnabled(self):
        return self.enabled

    def setEnabled(self, value):
        self.enabled = value


class FakeTool:
    def __init__(self, action=None):
        self._action = action

    def action(self):
        return self._action


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeCanvas:
    def __init__(self):
        self.mapToolSet = FakeSignal()


class FakeIface:
    def __init__(self):
        self.canvas = FakeCanvas()

    def mapCanvas(self):
        return self.canvas


class Plugin(PendingSelectSection):
    def __init__(self):
        self.iface = FakeIface()
        self.myMapTools = {}
        self.actions = []


@pytest.fixture
def scheduled(monkeypatch):
    queue = []
    monkeypatch.setattr(pending_select_section.QTimer, "singleShot", lambda delay, slot: queue.append(slot))
    return queue


@pytest.fixture
def plugin():
    plugin = Plugin()
    plugin.propertiesAction = FakeAction()
    plugin.otherAction = FakeAction()
    plugin.alreadyDisabled = FakeAction(False)
    plugin.actions = [plugin.propertiesAction, plugin.otherAction, plugin.alreadyDisabled]
    plugin.myMapTools["pointElement"] = FakeTool(plugin.propertiesAction)
    return plugin


def test_theToolbarIsDisabledExceptTheActiveToolWhileThePickIsPending(plugin):
    plugin.beginPendingSelect("pointElement", lambda: None)

    assert plugin.propertiesAction.enabled
    assert not plugin.otherAction.enabled


def test_endingThePickRestoresOnlyWhatItDisabled(plugin):
    plugin.beginPendingSelect("pointElement", lambda: None)

    plugin.endPendingSelect()

    assert plugin.otherAction.enabled
    assert not plugin.alreadyDisabled.enabled
    assert plugin.iface.canvas.mapToolSet.slots == []


def test_endingWithNothingPendingChangesNothing(plugin):
    plugin.endPendingSelect()

    assert plugin.otherAction.enabled


def test_aToolWithoutActionDisablesEveryButton(plugin):
    plugin.myMapTools["treeNode"] = FakeTool(None)

    plugin.beginPendingSelect("treeNode", lambda: None)

    assert not plugin.propertiesAction.enabled
    assert not plugin.otherAction.enabled


def test_leavingThePickForAnotherToolReopensTheDialog(plugin, scheduled):
    reopened = []
    plugin.beginPendingSelect("pointElement", lambda: reopened.append(True))

    plugin.iface.canvas.mapToolSet.emit(FakeTool(), plugin.myMapTools["pointElement"])
    assert reopened == []
    scheduled.pop()()

    assert reopened == [True]
    assert plugin.otherAction.enabled
    assert plugin.iface.canvas.mapToolSet.slots == []


def test_theSelectToolItselfBeingSetDoesNotReopen(plugin, scheduled):
    plugin.beginPendingSelect("pointElement", lambda: None)

    plugin.iface.canvas.mapToolSet.emit(plugin.myMapTools["pointElement"], None)

    assert scheduled == []
    assert not plugin.otherAction.enabled


def test_unsettingTheToolReopensTheDialog(plugin, scheduled):
    plugin.beginPendingSelect("pointElement", lambda: None)

    plugin.iface.canvas.mapToolSet.emit(None, plugin.myMapTools["pointElement"])

    assert len(scheduled) == 1


def test_afterTheEndAToolChangeDoesNothing(plugin, scheduled):
    plugin.beginPendingSelect("pointElement", lambda: None)
    plugin.endPendingSelect()

    plugin._onPendingSelectToolSet(FakeTool(), None)

    assert scheduled == []


def test_beginningAgainDoesNotStackTheConnection(plugin):
    plugin.beginPendingSelect("pointElement", lambda: None)
    plugin.beginPendingSelect("pointElement", lambda: None)

    assert len(plugin.iface.canvas.mapToolSet.slots) == 1
    plugin.endPendingSelect()
    assert plugin.otherAction.enabled


def _source(*parts):
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, *parts), encoding="utf-8") as handle:
        return handle.read()


def test_propertiesAndTreeBeginThePickAndEndItWhenTheyRunAgain():
    editing = _source("sections", "network_editing_section.py")
    tools = _source("sections", "tools_section.py")

    assert 'beginPendingSelect("pointElement"' in editing
    assert 'beginPendingSelect("treeNode"' in tools
    assert "def runProperties(self, point):\n        # Guard against calls during shutdown\n        if self.isUnloading:\n            return\n        self.endPendingSelect()" in editing
    assert "def runTree(self, point):\n        self.endPendingSelect()" in tools


def test_thePluginClassCarriesTheSection():
    assert "PendingSelectSection," in _source("qgisred.py")
    assert "self.endPendingSelect()" in _source("sections", "lifecycle_section.py")


class FakeMessageBar:
    def __init__(self):
        self.shown = []

    def createMessage(self, title, text):
        return {"title": title, "text": text, "layout": FakeLayout()}

    def pushWidget(self, widget, level, duration):
        self.shown.append(widget)

    def popWidget(self, widget):
        self.shown.remove(widget)


class FakeLayout:
    def __init__(self):
        self.widgets = []

    def addWidget(self, widget):
        self.widgets.append(widget)


class FakeButton:
    def __init__(self, text, parent):
        self.text = text
        self.clicked = FakeSignal()


@pytest.fixture
def noticePlugin(plugin, monkeypatch):
    bar = FakeMessageBar()
    plugin.iface.messageBar = lambda: bar
    monkeypatch.setattr(pending_select_section, "QPushButton", FakeButton)
    # The fake message is a dict; the section asks a widget for its layout.
    original = bar.createMessage

    class Message(dict):
        def layout(self):
            return self["layout"]

    bar.createMessage = lambda title, text: Message(original(title, text))
    return plugin


def test_anActionCanStayEnabledToGoBackToItsDialog(plugin):
    plugin.beginPendingSelect("pointElement", lambda: None, alsoKeep=[plugin.otherAction])

    assert plugin.propertiesAction.enabled
    assert plugin.otherAction.enabled

    plugin.endPendingSelect()
    assert plugin.otherAction.enabled


def test_aPickOfSeveralElementsShowsANoticeThatEndsWithIt(noticePlugin):
    bar = noticePlugin.iface.messageBar()

    noticePlugin.beginPendingSelect("pointElement", lambda: None, notice=("Select and go back", "Back"))

    assert [message["text"] for message in bar.shown] == ["Select and go back"]
    assert bar.shown[0]["layout"].widgets[0].text == "Back"

    noticePlugin.endPendingSelect()
    assert bar.shown == []


def test_theButtonOfTheNoticeGoesBackToTheDialog(noticePlugin, scheduled):
    bar = noticePlugin.iface.messageBar()
    reopened = []
    noticePlugin.beginPendingSelect(
        "pointElement", lambda: reopened.append(True), notice=("Select and go back", "Back"))

    bar.shown[0]["layout"].widgets[0].clicked.emit(False)
    scheduled.pop()()

    assert reopened == [True]
    assert bar.shown == []
    assert noticePlugin.otherAction.enabled
    assert noticePlugin.iface.canvas.mapToolSet.slots == []
