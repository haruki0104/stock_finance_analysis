"""Dashboard smoke test for the 價位評估 page."""
from streamlit.testing.v1 import AppTest

PAGE = "src/dashboard/app.py"


def test_levels_page_renders_without_error():
    app = AppTest.from_file(PAGE)
    app.run()
    assert "價位評估" in app.sidebar.radio[0].options

    app.sidebar.radio[0].set_value("價位評估").run()
    assert not app.exception, [error.value for error in app.exception]
    assert [title.value for title in app.title] == ["價位評估"]
    assert [tab.label for tab in app.tabs] == ["個股", "貴金屬"]
