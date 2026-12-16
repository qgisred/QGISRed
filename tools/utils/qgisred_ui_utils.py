# -*- coding: utf-8 -*-
from qgis.PyQt.QtWidgets import QFrame, QLabel, QHBoxLayout, QPushButton, QGridLayout
from qgis.PyQt.QtCore import Qt, QTimer
from ...compat import sip, QGIS_INFO, QGIS_WARNING, QGIS_CRITICAL, QGIS_SUCCESS

QGISRED_COMBO_STYLE = """
    QComboBox {
        background-color: white;
        color: #202020;
        combobox-popup: 0;
        border: 1px solid #bdbdbd;
        border-radius: 2px;
        padding: 0 4px 0 5px;
        min-height: 18px;
        max-height: 20px;
        font-size: 8pt;
    }
    QComboBox::drop-down {
        subcontrol-origin: padding;
        subcontrol-position: center right;
        width: 14px;
        border: none;
        border-left: 1px solid #d0d0d0;
        background-color: #f0f0f0;
    }
    QComboBox::down-arrow {
        image: url(:/images/iconStatisticsArrowDown.svg);
        width: 8px;
        height: 8px;
    }
    QComboBox QAbstractItemView {
        background-color: white;
        color: #202020;
        font-size: 8pt;
        selection-background-color: #3574F0;
        selection-color: white;
        outline: none;
        border: 1px solid #bdbdbd;
        max-height: 120px;
        qproperty-verticalScrollBarPolicy: ScrollBarAsNeeded;
    }
"""


class QGISRedBanner(QFrame):
    """
    A reusable message banner for QGISRed dialogs.
    """

    def __init__(self, parent=None):
        super(QGISRedBanner, self).__init__(parent)
        self.setVisible(False)
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(10, 5, 10, 5)
        self.lblMessage = QLabel(self)
        # Without wrapping, a long message reports a single-line sizeHint and stretches the whole
        # dialog sideways; wrapped, it grows downwards inside whatever width the dialog already has.
        self.lblMessage.setWordWrap(True)
        self.layout.addWidget(self.lblMessage)
        self.btClose = QPushButton("X", self)
        self.btClose.setFixedSize(20, 20)
        self.btClose.setStyleSheet("font-weight: bold; border: none; background: transparent; cursor: pointer;")
        self.btClose.clicked.connect(self.hide)
        self.layout.addWidget(self.btClose)

    def pushMessage(self, title, text, level=0, duration=5):
        """
        Shows a message in the banner.
        level: 0=Info/Success (Green), 1=Warning (Yellow), 2=Critical (Red)
        """
        self.lblMessage.setText(f"<b>{title}:</b> {text}")
        if level == 0:  # Success / Info (Green)
            self.setStyleSheet("background-color: #d4edda; color: #155724; border: 1px solid #c3e6cb; border-radius: 4px;")
        elif level == 1:  # Warning (Yellow)
            self.setStyleSheet("background-color: #fff3cd; color: #856404; border: 1px solid #ffeeba; border-radius: 4px;")
        elif level == 2:  # Critical / Error (Red)
            self.setStyleSheet("background-color: #f8d7da; color: #721c24; border: 1px solid #f5c6cb; border-radius: 4px;")
        else:  # Default (Gray)
            self.setStyleSheet("background-color: #e2e3e5; color: #383d41; border: 1px solid #d6d8db; border-radius: 4px;")

        self.show()
        if duration > 0:
            QTimer.singleShot(duration * 1000, self.hide)

    @staticmethod
    def inject(dialog, layout):
        """
        Helper method to inject the banner at the top of a layout.
        If it's a QGridLayout, it attempts to shift the content at (0,0) down.
        """
        banner = QGISRedBanner(dialog)
        if isinstance(layout, QGridLayout):
            item = layout.itemAtPosition(0, 0)
            if item:
                widget = item.widget()
                internal_layout = item.layout()
                layout.removeItem(item)
                if widget:
                    layout.addWidget(widget, 1, 0)
                elif internal_layout:
                    layout.addLayout(internal_layout, 1, 0)
            layout.addWidget(banner, 0, 0)
        else:
            # For QVBoxLayout and similar, insert at the beginning
            layout.insertWidget(0, banner)
        return banner


class QGISRedUIUtils:
    @staticmethod
    def alignLeadingWidgets(widgets):
        """Give the widgets of a column of rows (the labels or check boxes in front of the text boxes) the width of the widest one,
        so that the text boxes start at the same x whatever the language of the labels."""
        width = max(w.sizeHint().width() for w in widgets)
        for w in widgets:
            w.setMinimumWidth(width)

    @staticmethod
    def formatSize(sizeBytes):
        """Human-readable file size, e.g. '45.3 MB'."""
        size = float(sizeBytes or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return ("%.0f %s" if unit == "B" else "%.1f %s") % (size, unit)
            size /= 1024.0

    @staticmethod
    def arrangeDockOrder(mainWindow, resultsDock, explorerDock, queriesDock, statisticsDock):
        """Enforce dock vertical order: Results > Element Explorer > Queries by Properties > Statistics.

        Skips floating and tabified docks — only repositions docks anchored to the main window.
        """
        def _docked(dock):
            if dock is None or sip.isdeleted(dock):
                return False
            if not dock.isVisible() or dock.isFloating():
                return False
            return not mainWindow.tabifiedDockWidgets(dock)

        results = resultsDock if _docked(resultsDock) else None
        explorer = explorerDock if _docked(explorerDock) else None
        queries = queriesDock if _docked(queriesDock) else None
        statistics = statisticsDock if _docked(statisticsDock) else None

        if results and explorer:
            mainWindow.splitDockWidget(results, explorer, Qt.Orientation.Vertical)
        if explorer and queries:
            mainWindow.splitDockWidget(explorer, queries, Qt.Orientation.Vertical)
        elif results and queries:
            mainWindow.splitDockWidget(results, queries, Qt.Orientation.Vertical)

        last = queries or explorer or results
        if last and statistics:
            mainWindow.splitDockWidget(last, statistics, Qt.Orientation.Vertical)

    @staticmethod
    def applyDockStyle(dock, accentColor, backgroundColor=None):
        """Apply a consistent title-bar style with an accent color to a QDockWidget.

        accentColor: CSS color string for the left border and outer dock border.
        backgroundColor: optional CSS color string applied to the dock background
                         (useful for docks that need a fixed bg, e.g. white).
        """
        bgRule = f"background-color: {backgroundColor};" if backgroundColor else ""
        dock.setStyleSheet(f"""
            QDockWidget {{
                border: 1px solid {accentColor};
                {bgRule}
            }}
            QDockWidget::title {{
                font-weight: bold;
                border-left: 4px solid {accentColor};
                padding-left: 6px;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #f5f5f5, stop:1 #e8e8e8);
            }}
        """)

    @staticmethod
    def fillDefaultValuesCombos(pairs, factoryName):
        """Fill each (combo, label) with the factory defaults and the user's saved tables.

        Their path is the item data (empty for the factory ones). Without any saved table the
        choice is meaningless, so the combos and their labels are hidden.
        """
        from .qgisred_filesystem_utils import QGISRedFileSystemUtils
        userFiles = QGISRedFileSystemUtils().getUserDefaultValuesFiles()
        for combo, label in pairs:
            combo.clear()
            combo.addItem(factoryName, "")
            for name, path in userFiles:
                combo.addItem(name, path)
            combo.setVisible(bool(userFiles))
            label.setVisible(bool(userFiles))

    @staticmethod
    def applyComboStyle(combo):
        """Apply the standard QGISRed combobox style to a QComboBox instance."""
        from qgis.PyQt.QtCore import Qt
        combo.setStyleSheet(QGISRED_COMBO_STYLE)
        combo.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        QGISRedUIUtils.installAutoWidenPopup(combo)

    @staticmethod
    def installAutoWidenPopup(combo, extraPadding=40):
        """Make a combobox's dropdown popup always fit its widest item.

        QGISRED_COMBO_STYLE sets `combobox-popup: 0`, which makes Qt render the
        popup with a plain QListView clamped to the combo's own (often narrow)
        width instead of auto-sizing to the widest item — the default Qt
        behaviour without that style. applyComboStyle() calls this
        automatically, so any combo styled the normal way gets it for free;
        call it directly only for a combo styled by hand (composing
        QGISRED_COMBO_STYLE with an extra per-item override, e.g. a row
        background color).

        Installed once per combo (idempotent) as a showPopup() override, so it
        keeps working after the combo is cleared and repopulated — no need to
        call anything again each time the item list changes.
        """
        if getattr(combo, "_qgisredAutoWidenPopup", False):
            return
        combo._qgisredAutoWidenPopup = True
        originalShowPopup = combo.showPopup

        def showPopup():
            from qgis.PyQt.QtGui import QFontMetrics
            fm = QFontMetrics(combo.font())
            widest = max((fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
            if widest:
                combo.view().setMinimumWidth(widest + extraPadding)
            originalShowPopup()

        combo.showPopup = showPopup

    @staticmethod
    def showGlobalMessage(iface, text, level=0, duration=5):
        """
        Standardized global QGIS message bar call for QGISRed.
        level: 0=Info, 1=Warning, 2=Error, 3=Success
        """
        if iface is None:
            return
        # Integer to Qgis.MessageLevel mapping for v3/v4 compatibility
        levels = {
            0: QGIS_INFO,
            1: QGIS_WARNING,
            2: QGIS_CRITICAL,
            3: QGIS_SUCCESS
        }
        qgis_level = levels.get(level, QGIS_INFO)
        iface.messageBar().pushMessage("QGISRed", text, level=qgis_level, duration=duration)
