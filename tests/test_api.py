"""Tests for the HTTP API: contract, error messages and the served page."""

from fastapi.testclient import TestClient

from app.api import app

client = TestClient(app)


def default_stack() -> dict:
    return client.get("/api/presets").json()["default_stack"]


def test_presets_list_materials_and_default_stack():
    body = client.get("/api/presets").json()
    values = {m["value"]: m for m in body["materials"]}
    assert values["InGaN"]["composition_element"] == "In"
    assert values["sapphire"]["substrate"] is True
    assert values["ITO"]["substrate"] is False
    assert body["default_stack"]["layers"][0]["kind"] == "substrate"


def test_layout_of_default_stack():
    response = client.post("/api/stack/layout", json=default_stack())
    assert response.status_code == 200
    body = response.json()
    # 3 um + 2 um + 5x3 nm + 6x12 nm + 20 nm + 100 nm = 5207 nm
    assert body["epi_thickness_nm"] == 5207
    assert body["epi_thickness_label"] == "5.207 µm"
    assert body["blocks"][0]["title"] == "p-contact"
    assert body["blocks"][-1]["role"] == "substrate"


def test_reordering_layers_reorders_blocks():
    stack = default_stack()
    layers = stack["layers"]
    layers[1], layers[2] = layers[2], layers[1]  # swap buffer and n-contact
    blocks = client.post("/api/stack/layout", json=stack).json()["blocks"]
    assert [b["layer_id"] for b in blocks[-3:]] == ["buffer", "ncontact", "substrate"]


def test_invalid_input_gives_one_plain_message():
    stack = default_stack()
    stack["layers"][2]["film"]["thickness"] = 0
    response = client.post("/api/stack/layout", json=stack)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    assert detail.startswith("Layer 3 from the bottom, film.thickness:")


def test_model_rule_message_is_readable():
    stack = default_stack()
    stack["layers"][4]["film"]["composition"] = None  # AlGaN EBL
    detail = client.post("/api/stack/layout", json=stack).json()["detail"]
    assert "AlGaN needs a composition" in detail
    assert "Value error" not in detail


def test_unknown_fields_are_rejected():
    stack = default_stack()
    stack["extra"] = 1
    assert client.post("/api/stack/layout", json=stack).status_code == 422


def test_page_is_served_with_security_headers():
    response = client.get("/")
    assert response.status_code == 200
    assert "LED stack" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_dopant_reaches_the_diagram_labels():
    stack = default_stack()
    stack["layers"][-1]["film"]["concentration"] = 2e19  # p-contact, Mg
    blocks = client.post("/api/stack/layout", json=stack).json()["blocks"]
    assert blocks[0]["doping_label"] == "Mg: 2×10¹⁹ cm⁻³"


def test_other_material_without_a_name_is_explained():
    stack = default_stack()
    stack["layers"][-1]["film"] = {"material": "other", "thickness": 50, "unit": "nm"}
    detail = client.post("/api/stack/layout", json=stack).json()["detail"]
    assert "needs a name" in detail


def test_page_has_tabs_for_each_view():
    html = client.get("/").text
    assert "<title>Capstone - GaN LEDs</title>" in html
    assert 'role="tablist"' in html
    assert 'id="tab-stack"' in html
    assert 'id="tab-iv"' in html
    assert 'id="panel-stack"' in html
    assert 'id="panel-iv"' in html
    assert ">I-V Curves<" in html
    assert 'accept=".csv"' in html
    assert 'src="/vendor/plotly-basic.min.js"' in html
    assert 'id="iv-show-g"' in html
    assert 'id="iv-show-n"' not in html  # n has its own plot now
    assert 'id="iv-n-plot"' in html
    assert 'id="iv-n-min"' in html
    assert "may result in unrealistic results" in html
    for box in ("iv-n-ymin", "iv-n-ymax", "iv-temp-c", "iv-temp-k"):
        assert f'id="{box}"' in html
    assert client.get("/tabs.js").status_code == 200
    assert client.get("/iv.js").status_code == 200


def test_page_files_are_revalidated_so_updates_show_up():
    for path in ("/", "/iv.js", "/styles.css", "/vendor/plotly-basic.min.js"):
        assert client.get(path).headers["cache-control"] == "no-cache", path
