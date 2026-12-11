"""Compiler fixes found in manual testing: container clicks, search-and-pick fields."""

PAGE = "http://h/new.html"
LONG_TEXT = ("New Invoice New Invoice Supplier name Invoice number Invoice amount Approval PIN Save "
             "const SUPPLIERS = [\"Acme Supplies\", \"Northwind Traders\", \"Blue River Foods\"]")


def ev(seq, type_, target=None, value=None, url=PAGE, ts=None):
    return {"event_id": str(seq), "seq": seq, "type": type_, "timestamp": ts if ts is not None else seq * 1000.0,
            "url": url, "target": target, "value": value, "coords": None, "viewport": None, "screenshot": None}


def textbox(label, sel):
    return {"tag": "input", "role": "textbox", "name": label, "label": label, "text": "",
            "selector": sel, "input_type": "text", "attributes": {"id": sel.lstrip("#")}}


SAVE = {"tag": "button", "role": "button", "name": "Save", "label": None, "text": "Save", "selector": "#save",
        "input_type": None, "attributes": {"id": "save", "data-action": "save-invoice"}}


def compile_(events):
    from wfcore.compiler import compile
    return compile(events)["workflow"]


def test_clicks_on_page_and_form_backgrounds_are_dropped():
    html = {"tag": "html", "role": None, "name": LONG_TEXT, "label": None, "text": LONG_TEXT, "selector": "",
            "input_type": None, "attributes": {}}
    form = {"tag": "form", "role": None, "name": "Supplier name Invoice number Invoice amount Approval PIN Save",
            "label": None, "text": "Supplier name Invoice number Invoice amount Approval PIN Save",
            "selector": "#f", "input_type": None, "attributes": {"id": "f"}}
    body = {"tag": "body", "role": None, "name": "", "label": None, "text": "", "selector": "body",
            "input_type": None, "attributes": {}}
    sup = textbox("Supplier name", "#supplier")
    events = [ev(1, "navigate", url=PAGE), ev(2, "click", html), ev(3, "click", form), ev(4, "click", body),
              ev(5, "click", sup), ev(6, "input", sup, "Zed"), ev(7, "change", sup, "Zed"),
              ev(8, "click", form), ev(9, "click", SAVE)]
    wf = compile_(events)
    assert [s["action"] for s in wf["steps"]] == ["navigate", "input", "click"]
    assert wf["steps"][2]["target"]["name"] == "Save"
    assert [i["name"] for i in wf["inputs"]] == ["supplier_name"]


def test_clickable_elements_without_role_are_kept():
    card = {"tag": "div", "role": None, "name": "Open report", "label": None, "text": "Open report",
            "selector": "#card", "input_type": None, "attributes": {"id": "card"}}
    wf = compile_([ev(1, "navigate"), ev(2, "click", card), ev(3, "click", SAVE)])
    assert [s["action"] for s in wf["steps"]] == ["navigate", "click", "click"]
    assert wf["steps"][1]["target"]["name"] == "Open report"


def test_search_select_after_partial_typing_is_parameterised():
    sup = textbox("Supplier name", "#supplier")
    opt = {"tag": "li", "role": "option", "name": "Cobalt IT Services", "label": None,
           "text": "Cobalt IT Services", "selector": "#results > li:nth-of-type(1)", "input_type": None,
           "attributes": {}}
    events = [ev(1, "navigate"), ev(2, "click", sup), ev(3, "input", sup, "C"), ev(4, "input", sup, "Co"),
              ev(5, "input", sup, "Cob"), ev(6, "click", opt), ev(7, "click", SAVE)]
    wf = compile_(events)
    step = next(s for s in wf["steps"] if s["action"] == "search_select")
    assert step["value"] == "{{supplier_name}}"
    assert step["option"]["name"] == "{{supplier_name}}", "the picked option must follow the input, not stay fixed"
    assert "Cobalt" not in str(step["option"].get("text", "")) or step["option"]["text"] == "{{supplier_name}}"
    assert step["option"].get("selector") in (None, ""), "a positional option selector would pick the wrong row"
    assert step["expected_result"] == {"value_matches": "{{supplier_name}}"}
    from wfcore.schema import validate
    assert validate(wf) == []
