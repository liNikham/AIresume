from bs4 import BeautifulSoup

TYPOGRAPHY_PREFIXES = ("ff", "fs", "fc", "sc", "ls", "ws")


def get_y_class(class_list):

    for cls in class_list:

        if cls.startswith("y"):
            return cls

    return None


def _split_div_classes(classes):
    """
    Split pdf2htmlEX div classes into layout classes (t, m0, x*, h*, y*)
    and typography classes (ff*, fs*, fc*, sc*, ls*, ws*).
    """

    layout = []
    typography = {}

    for cls in classes or []:

        for prefix in TYPOGRAPHY_PREFIXES:

            if cls.startswith(prefix) and cls[len(prefix):].isdigit():

                typography[prefix] = cls
                break

        else:

            layout.append(cls)

    return sorted(layout), typography


def normalize_fragment(old_soup, new_soup):
    """
    Align the model's div classes with the original fragment.

    Layout classes must match exactly so positioned elements never move.
    Typography classes may differ because the model often hoists them
    from spans onto the div or flips the default font. When that happens
    the model's typography is kept inside a wrapper span and the outer div
    keeps the original class list.

    Returns True when the fragment can be safely applied.
    """

    old_divs = old_soup.find_all("div")
    new_divs = new_soup.find_all("div")

    if len(old_divs) != len(new_divs):

        return False

    for old_div, new_div in zip(old_divs, new_divs):

        old_classes = list(old_div.get("class") or [])
        new_classes = list(new_div.get("class") or [])

        old_layout, old_typo = _split_div_classes(old_classes)
        new_layout, new_typo = _split_div_classes(new_classes)

        if old_layout != new_layout or set(old_typo) != set(new_typo):

            return False

        if old_typo != new_typo:

            typography_classes = [
                new_typo[prefix]
                for prefix in TYPOGRAPHY_PREFIXES
                if prefix in new_typo
            ]

            wrapper = new_soup.new_tag("span")
            wrapper["class"] = typography_classes

            for child in list(new_div.contents):
                wrapper.append(child.extract())

            new_div.append(wrapper)

        new_div["class"] = old_classes

    return True


def replace_bullet_by_classes(
        html,
        old_bullet_html,
        new_bullet_html):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    old_soup = BeautifulSoup(
        old_bullet_html,
        "html.parser"
    )

    new_soup = BeautifulSoup(
        new_bullet_html,
        "html.parser"
    )

    if not normalize_fragment(old_soup, new_soup):
        return html

    old_divs = old_soup.find_all("div")
    new_divs = new_soup.find_all("div")

    for old_div, new_div in zip(
            old_divs,
            new_divs):

        y_class = get_y_class(
            old_div.get("class", [])
        )

        if not y_class:
            continue

        target = soup.find(
            "div",
            class_=lambda c:
                c and y_class in c
        )

        if target:

            target.replace_with(
                new_div
            )

    return soup.decode(formatter=None)
