from conftest import edge


def node(conn, node_id):
    return conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()


def test_package_tree_is_the_hierarchy(conn):
    assert node(conn, "shop")["kind"] == "package"
    assert node(conn, "shop.core")["parent"] == "shop"
    module = node(conn, "shop.core.pricing")
    assert (module["kind"], module["parent"]) == ("module", "shop.core")
    assert module["path"].endswith("shop/core/pricing.py")


def test_symbols_have_qualified_ids_and_locations(conn):
    function = node(conn, "shop.core.pricing.apply")
    assert (function["kind"], function["parent"]) == ("function", "shop.core.pricing")
    assert function["line_start"] == 12
    assert node(conn, "shop.core.service.Counter")["kind"] == "class"
    method = node(conn, "shop.core.service.Counter.bump")
    assert (method["kind"], method["parent"]) == ("function", "shop.core.service.Counter")
    assert node(conn, "shop.core.ports.Store")["is_protocol"] == 1
    assert node(conn, "shop.core.service.Counter")["is_protocol"] == 0


def test_layers_come_from_the_import_linter_contract(conn):
    assert node(conn, "shop.core")["layer"] == "shop.core"
    assert node(conn, "shop.core.pricing.apply")["layer"] == "shop.core"
    assert node(conn, "shop.api.routes.bump")["layer"] == "shop.api"
    assert node(conn, "shop")["layer"] is None
    ranks = dict(conn.execute("SELECT module, rank FROM contract_layers").fetchall())
    assert ranks == {"shop.api": 0, "shop.infra": 0, "shop.core": 1}


def test_import_edges_and_layer_violations(conn):
    allowed = edge(conn, "shop.core.service", "shop.core.pricing", "import")
    assert allowed["violation"] is None
    assert edge(conn, "shop.api.app", "shop.core.service", "import")["violation"] is None
    upward = edge(conn, "shop.core.service", "shop.infra.memory", "import")
    assert upward["violation"] == "Shop layers"
    assert upward["line"] == 4


def test_call_edges_come_from_the_type_checker(conn):
    assert edge(conn, "shop.core.service.Counter.bump", "shop.core.pricing.apply", "call")
    assert edge(conn, "shop.core.service.Counter.bump", "shop.core.ports.Store.load", "call")
    assert edge(conn, "shop.core.pricing.unused_helper", "shop.core.pricing.double", "call")
    assert edge(conn, "shop.core.pricing.apply", "shop.core.pricing.double", "call") is None


def test_constructor_calls_target_init(conn):
    assert edge(conn, "shop.api.app.create_app", "shop.core.service.Counter.__init__", "call")


def test_structural_protocol_implementations(conn):
    assert edge(
        conn, "shop.infra.memory.MemoryStore.load", "shop.core.ports.Store.load", "implements"
    )
    assert edge(
        conn, "shop.infra.memory.MemoryStore.__init__", "shop.core.ports.Store.load", "implements"
    ) is None


def test_routes_are_nodes_linked_to_their_handler(conn):
    route = node(conn, "route:POST /counters/{key}")
    assert (route["kind"], route["parent"]) == ("route", "routes")
    assert edge(conn, "route:POST /counters/{key}", "shop.api.routes.bump", "route")
    assert edge(conn, "route:GET /counters/{key}/fail", "shop.api.routes.fail", "route")


def test_content_hashes_and_producer_record(conn):
    assert len(node(conn, "shop.core.pricing")["content_hash"]) == 64
    assert node(conn, "shop.core")["content_hash"] != node(conn, "shop.infra")["content_hash"]
    producer = conn.execute("SELECT * FROM producers WHERE source = 'static'").fetchone()
    assert producer["commit_sha"]


def test_functools_wraps_wrappers_are_flagged(conn):
    assert node(conn, "shop.core.deco.logged.<locals>.wrapper")["is_wrapper"] == 1
    assert node(conn, "shop.core.deco.logged")["is_wrapper"] == 0
