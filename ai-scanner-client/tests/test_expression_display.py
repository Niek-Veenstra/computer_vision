from ai_scanner_client.inference.expression_display import formula_html


def test_nested_superscripts_keep_their_structure():
    assert formula_html(r"2^{x^{3}+1}\cdot 5") == "2<sup>x<sup>3</sup>+1</sup>· 5"


def test_formula_text_is_escaped_before_display():
    assert formula_html("x^{<b>}") == "x<sup>&lt;b&gt;</sup>"
