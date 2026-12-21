"""The order a migration goes in. Each phase is finished, built and checked before the next one starts, so the app
runs after every phase: shell (layout and navigation) first, then forms, then the rest, then data and overlays."""
import re

SHELL, FORMS, COMPONENTS, DATA = 0, 1, 2, 3
NAMES = {SHELL: "P0 app shell", FORMS: "P1 forms", COMPONENTS: "P2 components", DATA: "P3 tables and dialogs"}

_DATA = re.compile(r"table|grid|dialog|modal|offcanvas|bottomsheet|tree|drag|virtual", re.I)
_FORMS = re.compile(r"button|input|textarea|select|checkbox|radio|switch|toggle|datepicker|date-|calendar|autocomplete|"
                    r"multiselect|typeahead|label|textfield|dropdown|slider|rating|upload|file", re.I)


def of(element: str) -> int:
    """1 forms (buttons, inputs, radios, checkboxes, text areas, drop-downs, pickers), 3 tables and dialogs, 2 the rest."""
    if _DATA.search(element) and not re.search(r"mat-button|ngb-datepicker", element):
        return DATA
    if _FORMS.search(element) and not _DATA.search(element):
        return FORMS
    return COMPONENTS


def name(phase: int) -> str:
    return NAMES.get(phase, "")
