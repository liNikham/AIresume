from bs4 import BeautifulSoup

from dom_replacer import normalize_fragment


def validate_fragment(
        old_html,
        new_html):

    if not isinstance(new_html, str) or not new_html.strip():

        return False, "Empty or invalid fragment"

    old = BeautifulSoup(
        old_html,
        "html.parser"
    )

    new = BeautifulSoup(
        new_html,
        "html.parser"
    )

    if len(old.find_all("div")) != \
            len(new.find_all("div")):

        return False, "Div mismatch"

    # Typography classes (ff*, fs*, ...) may be hoisted or flipped between
    # a div and its spans; normalize_fragment moves them onto a wrapper
    # span and restores the original div classes. Layout classes must match.
    if not normalize_fragment(old, new):

        return False, "Class mismatch"

    old_classes = [
        set(d.get("class") or [])
        for d in old.find_all("div")
    ]

    new_classes = [
        set(d.get("class") or [])
        for d in new.find_all("div")
    ]

    if old_classes != new_classes:

        return False, "Class mismatch"

    old_text = old.get_text(" ", strip=True)
    new_text = new.get_text(" ", strip=True)

    div_count = len(old.find_all("div"))
    if div_count > 2:
        max_allowed = max(len(old_text) + 40, int(len(old_text) * 1.15))
        # Multi-line sections (objective, skills, wrapped bullets) can be
        # rewritten more concisely by the model without hurting the layout.
        min_allowed = min(len(old_text) - 55, int(len(old_text) * 0.65))
    else:
        max_allowed = max(len(old_text) + 25, int(len(old_text) * 1.15))
        min_allowed = min(len(old_text) - 30, int(len(old_text) * 0.75))

    if len(new_text) > max_allowed:
        return False, f"Character overflow ({len(new_text)} chars > max {max_allowed})"

    if len(new_text) < min_allowed:
        return False, f"Character underflow ({len(new_text)} chars < min {min_allowed})"

    return True, "OK"
