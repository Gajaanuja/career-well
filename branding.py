"""CareerWell branding helpers."""
import os
import shutil

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def install_favicon() -> bool:
    """Serve the CareerWell icon as Streamlit's built-in favicon.png.

    Safari keeps the icon from the page's first HTML (Streamlit's own favicon.png) and ignores the
    page_icon that Streamlit sets afterwards, so the tab would keep Streamlit's logo without this."""
    try:
        import streamlit
        target = os.path.join(os.path.dirname(streamlit.__file__), "static", "favicon.png")
        source = os.path.join(ASSETS, "icon.png")
        with open(source, "rb") as a, open(target, "rb") as b:
            if a.read() == b.read():
                return False
        shutil.copyfile(source, target)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    install_favicon()
