"""Theme roles for the ordered questionnaire in Setup."""

from __future__ import annotations

from fpvs_studio.gui.design_system import StudioTheme


def demographics_styles(theme: StudioTheme) -> str:
    return f"""
    QFrame#demographics_outline, QFrame#setup_demographics_editor {{
        background-color: {theme.surface}; border: none;
    }}
    QFrame#demographics_outline {{
        border-right: 1px solid {theme.border_soft};
    }}
    QFrame#demographics_preview {{
        background-color: {theme.page_background};
        border-left: 1px solid {theme.border_soft};
    }}
    QLabel#demographics_preview_title {{
        color: {theme.primary};
    }}
    QLabel#demographics_error {{
        color: {theme.error_text};
    }}
    QWidget#demographics_answer QLabel {{
        color: {theme.text_primary}; font-weight: 600;
    }}
    QFrame#demographics_preview QWidget#demographics_answer {{
        background-color: transparent;
    }}
    QFrame#demographics_preview QScrollArea, QFrame#setup_demographics_editor QScrollArea,
    QWidget#demographics_options {{
        border: none; background: transparent;
    }}
    QListWidget#demographics_questions {{
        background-color: {theme.surface}; color: {theme.text_primary};
        border: none; border-top: 1px solid {theme.border_soft};
        padding: 0; outline: none;
    }}
    QListWidget#demographics_questions::item {{ padding: 0; margin: 0; border: none; }}
    QFrame#demographics_toolbar {{
        border: none; border-bottom: 1px solid {theme.border_soft};
        background-color: {theme.surface};
    }}
    QFrame#demographics_footer {{
        border: none; border-top: 1px solid {theme.border_soft};
        background-color: {theme.surface};
    }}
    """
