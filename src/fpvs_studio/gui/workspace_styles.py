"""Palette-aware visual roles shared by Setup and participant authoring."""

from __future__ import annotations

from fpvs_studio.gui.design_system import (
    WORKSPACE_ACCENT,
    WORKSPACE_ACTIVE,
    WORKSPACE_FOREGROUND,
    WORKSPACE_HOVER,
    WORKSPACE_INK,
    WORKSPACE_MUTED,
    StudioColorScheme,
    StudioTheme,
)


def participant_styles(theme: StudioTheme) -> str:
    desk = "#192029" if theme.scheme == StudioColorScheme.DARK else "#E8EFF3"
    return f"""
    QWidget#sequence_rail, QWidget#sequence_band, QWidget#question_sequence_rail,
    QWidget#task_modules_rail, QWidget#designer_layers {{
        background: {WORKSPACE_INK}; color: {WORKSPACE_FOREGROUND};
    }}
    QWidget#sequence_rail QLabel, QWidget#question_sequence_rail QLabel,
    QWidget#task_modules_rail QLabel, QWidget#designer_layers QLabel {{
        background: transparent; color: {WORKSPACE_FOREGROUND};
    }}
    QWidget#sequence_toolbar QLabel[studioTextRole="dialogTitle"],
    QWidget#task_toolbar QLabel[studioTextRole="dialogTitle"],
    QWidget#designer_bar QLabel[studioTextRole="dialogTitle"],
    QLabel#question_sequence_title, QLabel#sequence_workspace_title {{
        font-size: 16px; font-weight: 600;
    }}
    QWidget#sequence_rail QLabel#sequence_group, QLabel#sequence_group {{
        color: {WORKSPACE_MUTED}; font-weight: 600;
    }}
    QWidget#sequence_rail QListWidget#modifier_added_list,
    QWidget#question_sequence_rail QListWidget#condition_task_question_list,
    QWidget#task_modules_rail QListWidget, QWidget#designer_layers QListWidget#layer_list {{
        background-color: {WORKSPACE_INK}; color: {WORKSPACE_FOREGROUND};
        border: none; padding: 0; outline: none;
        selection-background-color: {WORKSPACE_ACTIVE};
        selection-color: {WORKSPACE_FOREGROUND};
    }}
    QWidget#question_sequence_rail QListWidget::item,
    QWidget#task_modules_rail QListWidget::item,
    QWidget#designer_layers QListWidget#layer_list::item {{
        padding: 7px 8px; border-radius: 5px; margin: 1px 0;
        border: 1px solid transparent;
    }}
    QWidget#question_sequence_rail QListWidget::item:hover,
    QWidget#task_modules_rail QListWidget::item:hover,
    QWidget#designer_layers QListWidget#layer_list::item:hover {{background: {WORKSPACE_HOVER};}}
    QWidget#question_sequence_rail QListWidget::item:selected,
    QWidget#task_modules_rail QListWidget::item:selected,
    QWidget#designer_layers QListWidget#layer_list::item:selected {{
        background-color: {WORKSPACE_ACTIVE}; color: {WORKSPACE_FOREGROUND};
    }}
    QWidget#question_sequence_rail QListWidget::item:focus,
    QWidget#task_modules_rail QListWidget::item:focus,
    QWidget#designer_layers QListWidget#layer_list::item:focus {{
        border-color: {WORKSPACE_ACCENT};
    }}
    QWidget#sequence_rail QPushButton, QPushButton[sequenceAdd="true"],
    QWidget#question_sequence_rail QPushButton, QWidget#designer_layers QPushButton,
    QWidget#task_modules_rail QPushButton {{
        background-color: {WORKSPACE_HOVER}; color: {WORKSPACE_FOREGROUND};
        border: 1px solid #435D70; border-radius: 5px;
    }}
    QWidget#sequence_rail QPushButton:hover, QPushButton[sequenceAdd="true"]:hover,
    QWidget#question_sequence_rail QPushButton:hover, QWidget#designer_layers QPushButton:hover,
    QWidget#task_modules_rail QPushButton:hover {{
        background-color: {WORKSPACE_ACTIVE}; color: {WORKSPACE_FOREGROUND};
    }}
    QWidget#sequence_rail QPushButton:focus, QWidget#question_sequence_rail QPushButton:focus,
    QWidget#task_modules_rail QPushButton:focus, QWidget#designer_layers QPushButton:focus {{
        border-color: {WORKSPACE_ACCENT};
    }}
    QWidget#sequence_rail QPushButton:disabled, QWidget#question_sequence_rail QPushButton:disabled,
    QWidget#task_modules_rail QPushButton:disabled, QWidget#designer_layers QPushButton:disabled {{
        color: #849CAB; border-color: {WORKSPACE_HOVER}; background: {WORKSPACE_INK};
    }}
    QTabWidget#condition_task_phase_tabs::pane {{
        border: none; background-color: {theme.surface};
    }}
    QTabWidget#condition_task_phase_tabs QTabBar::tab {{
        color: {theme.text_secondary}; padding: 7px 13px;
        border-bottom: 2px solid transparent; background: {theme.page_background};
    }}
    QTabWidget#condition_task_phase_tabs QTabBar::tab:selected {{
        color: {theme.primary}; border-bottom: 2px solid {theme.primary};
        background: {theme.surface};
    }}
    QWidget#sequence_toolbar, QWidget#task_toolbar, QWidget#designer_bar {{
        background-color: {theme.surface}; border-bottom: 1px solid {theme.border_soft};
    }}
    QWidget#sequence_footer, QWidget#question_editor_footer, QWidget#task_footer,
    QWidget#designer_footer {{
        background-color: {theme.surface}; border-top: 1px solid {theme.border_soft};
    }}
    QWidget#sequence_desk, QWidget#question_live_preview, QWidget#designer_desk {{
        background-color: {desk};
    }}
    QWidget#question_properties, QWidget#condition_task_preview_group {{
        background-color: {theme.surface};
    }}
    QWidget#question_live_preview QLabel#question_canvas_title {{
        color: {theme.text_secondary}; font-weight: 600;
    }}
    """


def condition_styles(theme: StudioTheme) -> str:
    return f"""
    QWidget[conditionOrganizer="true"], QWidget[conditionInspector="true"] {{
        background: {theme.surface}; border: none;
    }}
    QFrame[conditionRule="true"] {{
        background-color: {theme.border_soft}; border: none;
    }}
    QFrame[conditionSource="true"] {{
        background-color: {theme.page_background}; border-radius: 6px;
        border: 1px solid {theme.border_soft};
    }}
    QListWidget#setup_wizard_condition_list {{
        background-color: {theme.surface}; color: {theme.text_primary};
        border: none; border-top: 1px solid {theme.border_soft}; padding: 0; outline: none;
    }}
    QListWidget#setup_wizard_condition_list::item {{ padding: 0; margin: 0; border: none; }}
    """


def workspace_styles(theme: StudioTheme) -> str:
    return f"""
    QFrame#setup_wizard_progress_steps {{
        background: {WORKSPACE_INK}; border: none;
    }}
    QFrame#setup_wizard_progress_steps QLabel {{
        color: {WORKSPACE_FOREGROUND}; background: transparent; border: none;
    }}
    QFrame#setup_wizard_progress_steps QLabel#workspace_brand {{
        font-size: 18px; font-weight: 600;
    }}
    QFrame#setup_wizard_progress_steps QLabel#workspace_group {{
        color: {WORKSPACE_MUTED}; font-size: 12px; font-weight: 600; padding: 12px 0 4px 10px;
    }}
    QFrame#setup_wizard_progress_steps QPushButton[workspaceRoute="true"] {{
        background: transparent; border: 1px solid transparent; padding: 0;
        min-height: 36px; max-height: 36px; border-radius: 5px;
    }}
    QFrame#setup_wizard_progress_steps QPushButton[workspaceRoute="true"]:hover:enabled {{
        background: {WORKSPACE_HOVER};
    }}
    QFrame#setup_wizard_progress_steps QPushButton[setupProgressState="current"] {{
        background: {WORKSPACE_ACTIVE};
    }}
    QFrame#setup_wizard_progress_steps QPushButton[workspaceRoute="true"]:focus {{
        border: 1px solid {WORKSPACE_ACCENT};
    }}
    QFrame#setup_wizard_progress_steps QLabel#workspace_number {{
        color: {WORKSPACE_MUTED}; font-size: 12px;
    }}
    QFrame#setup_wizard_progress_steps QLabel[setupProgressState="current"] {{
        font-weight: 600;
    }}
    QFrame#setup_wizard_progress_steps QLabel#workspace_number[setupProgressState="current"] {{
        color: {WORKSPACE_ACCENT};
    }}
    QWidget#setup_wizard_page QLineEdit, QWidget#setup_wizard_page QComboBox,
    QWidget#setup_wizard_page QTextEdit, QWidget#setup_wizard_page QPlainTextEdit,
    QWidget#setup_wizard_page QAbstractSpinBox {{
        border-radius: 4px;
    }}
    QWidget#setup_wizard_page QPushButton {{ border-radius: 5px; }}
    QWidget#setup_wizard_page QLabel#workspace_project_name {{
        color: {theme.text_secondary}; font-weight: 600;
    }}
    QWidget#setup_wizard_page QFrame[setupCalibrationRow="true"] {{
        border: none; border-top: 1px solid {theme.border_soft};
    }}
    QWidget#setup_wizard_page QToolButton[setupDisclosure="true"] {{
        color: {theme.text_primary}; background: transparent;
        border: 1px solid {theme.border_soft}; border-radius: 4px; padding: 2px 6px;
    }}
    QWidget#setup_wizard_page QToolButton[setupDisclosure="true"]:hover,
    QWidget#setup_wizard_page QToolButton[setupDisclosure="true"]:checked {{
        background: {theme.surface_alt};
    }}
    QWidget#setup_wizard_page QToolButton[setupDisclosure="true"]:focus {{
        border-color: {theme.focus_ring};
    }}
    QWidget#setup_wizard_page QLabel[setupKey="true"] {{
        background: {theme.surface_alt}; border: 1px solid {theme.border_soft};
        border-radius: 4px; padding: 2px 7px;
    }}
    QWidget#setup_wizard_page QLabel[reviewVisitCounts="true"] {{
        background: {theme.surface_alt}; color: {theme.text_primary};
        border: 1px solid {theme.border_soft}; border-radius: 5px; padding: 7px 11px;
        font-weight: 600;
    }}
    QWidget#setup_wizard_page QScrollArea#review_summary_scroll,
    QWidget#setup_wizard_page QWidget#review_summary_content {{
        background: transparent; border: none;
    }}
    QWidget#setup_wizard_page QFrame[reviewSummaryPanel="true"] {{
        background: {theme.surface}; border: 1px solid {theme.border_soft};
        border-radius: 5px;
    }}
    QWidget#setup_wizard_page QFrame[reviewSummarySection="true"] {{
        border: none; border-top: 1px solid {theme.border_soft};
        background: transparent;
    }}
    QWidget#setup_wizard_page QPushButton[reviewAction="true"] {{
        border: 1px solid transparent; background: transparent; color: {theme.primary};
        padding: 2px 6px; font-weight: 600;
    }}
    QWidget#setup_wizard_page QPushButton[reviewAction="true"]:hover,
    QWidget#setup_wizard_page QPushButton[reviewAction="true"]:focus {{
        border-color: {theme.primary}; background: {theme.page_background};
    }}
    QWidget[timingToolbar="true"] {{ background: {theme.surface}; border: none; }}
    QTableWidget#condition_frequency_table {{
        background: {theme.surface}; border: 1px solid {theme.border_soft};
        gridline-color: {theme.border_soft};
    }}
    QTableWidget#condition_frequency_table QAbstractSpinBox {{
        margin: 3px; padding: 2px 4px;
    }}
    QTableWidget#condition_frequency_table QPushButton {{
        margin: 4px; padding-left: 6px; padding-right: 6px;
    }}
    QTableWidget#condition_frequency_table QHeaderView::section {{
        background: {theme.page_background}; color: {theme.text_primary}; font-weight: 600;
        border: none; border-bottom: 1px solid {theme.border_soft}; padding: 7px 6px;
    }}
    QWidget#setup_wizard_navigation_row {{
        background: {theme.surface}; border-top: 1px solid {theme.border_soft};
    }}
    QWidget#setup_wizard_navigation_row QPushButton {{
        border-radius: 5px; min-width: 104px; padding: 5px 13px;
    }}
    """
