# -*- coding: utf-8 -*-
"""QGISRed plugin main class — thin orchestrator using multiple inheritance from Section classes."""

from .sections.lifecycle_section import LifecycleSection
from .sections.menu_section import MenuSection
from .sections.project_management_section import ProjectManagementSection
from .sections.layer_management_section import LayerManagementSection
from .sections.utils_section import UtilsSection
from .sections.network_editing_section import NetworkEditingSection
from .sections.analysis_section import AnalysisSection
from .sections.debug_validation_section import DebugValidationSection
from .sections.tools_section import ToolsSection
from .sections.digital_twin_section import DigitalTwinSection
from .sections.queries_section import QueriesSection

from .sections.profile_section import ProfileSection
from .sections.criticality_section import CriticalitySection
from .sections.scenario_comparison_section import ScenarioComparisonSection
from .sections.flow_paths_section import FlowPathsSection
from .sections.featured_values_section import FeaturedValuesSection
from .sections.pending_select_section import PendingSelectSection


class QGISRed(
    LifecycleSection,
    MenuSection,
    ProjectManagementSection,
    LayerManagementSection,
    UtilsSection,
    NetworkEditingSection,
    AnalysisSection,
    DebugValidationSection,
    ToolsSection,
    DigitalTwinSection,
    QueriesSection,
    ProfileSection,
    CriticalitySection,
    ScenarioComparisonSection,
    FlowPathsSection,
    FeaturedValuesSection,
    PendingSelectSection,
):
    """QGISRed Plugin Implementation."""

    # Common class-level variables shared across all sections via self.*
    ResultDockwidget = None
    ProjectDirectory = ""
    NetworkName = ""
    ownMainLayers = ["Pipes", "Junctions", "Demands", "Valves", "Pumps", "Tanks", "Reservoirs", "Sources"]
    ownFiles = ["DefaultValues", "Options", "Rules", "Controls", "Curves", "Patterns", "Materials", "Signals"]
    especificComplementaryLayers = []
    complementaryLayers = ["IsolationValves", "ServiceConnections", "Meters"]
    TemporalFolder = "Temporal folder"
    DependenciesVersion = "1.0.19.4"
    gisredDll = None
