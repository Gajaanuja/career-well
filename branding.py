"""CareerWell branding helpers."""
import os
import shutil

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


ICON_VERSION = "careerwell-1"  # change it when the icon changes, so browsers fetch the new one
_STREAMLIT_ICON_TAG = '<link rel="shortcut icon" href="./favicon.png" />'


def install_favicon() -> bool:
    """Serve the CareerWell icon as Streamlit's built-in favicon.png, under a new address.

    Safari keeps the icon from the page's first HTML (Streamlit's own favicon.png) and ignores the
    page_icon that Streamlit sets afterwards. It also caches icons per address for a long time, so the
    page links to favicon.png?v=... : a new address makes Safari fetch the CareerWell icon."""
    changed = False
    try:
        import streamlit
        static = os.path.join(os.path.dirname(streamlit.__file__), "static")
        target, source = os.path.join(static, "favicon.png"), os.path.join(ASSETS, "icon.png")
        with open(source, "rb") as a, open(target, "rb") as b:
            same = a.read() == b.read()
        if not same:
            shutil.copyfile(source, target)
            changed = True
        index = os.path.join(static, "index.html")
        with open(index, encoding="utf-8") as f:
            page = f.read()
        tags = (f'<link rel="icon" type="image/png" href="./favicon.png?v={ICON_VERSION}" />'
                f'<link rel="apple-touch-icon" href="./favicon.png?v={ICON_VERSION}" />')
        if tags not in page:
            import re
            page, n = re.subn(r'<link rel="(?:shortcut icon|icon)"[^>]*/>(?:<link rel="apple-touch-icon"[^>]*/>)?',
                              lambda m: tags, page, count=1)
            if n:
                with open(index, "w", encoding="utf-8") as f:
                    f.write(page)
                changed = True
    except OSError:
        pass
    return changed


if __name__ == "__main__":
    install_favicon()
