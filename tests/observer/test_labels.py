from observer.labels import Label, run_label_pass


class FakeLabeler:
    model = "fake"

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, str]] = []

    def label(self, kind: str, node_id: str, context: str) -> Label:
        self.requests.append((kind, node_id, context))
        return Label(title=f"T:{node_id}", summary=f"S:{node_id}")


def test_every_group_is_labelled_bottom_up(conn):
    labeler = FakeLabeler()
    result = run_label_pass(conn, labeler)
    labelled = [node_id for _, node_id, _ in labeler.requests]
    assert {"shop", "shop.core", "shop.core.pricing", "shop.infra.memory"} <= set(labelled)
    assert labelled.index("shop.core.pricing") < labelled.index("shop.core") < labelled.index("shop")
    assert result.labelled == len(labelled) and result.cached == 0
    row = conn.execute("SELECT * FROM labels WHERE node_id = 'shop.core.pricing'").fetchone()
    assert (row["title"], row["model"]) == ("T:shop.core.pricing", "fake")


def test_module_prompt_is_source_and_package_prompt_is_child_summaries(conn):
    labeler = FakeLabeler()
    run_label_pass(conn, labeler)
    contexts = {node_id: context for _, node_id, context in labeler.requests}
    assert "def unused_helper" in contexts["shop.core.pricing"]
    assert "S:shop.core.pricing" in contexts["shop.core"]
    assert "def unused_helper" not in contexts["shop.core"]


def test_unchanged_code_costs_nothing(conn):
    run_label_pass(conn, FakeLabeler())
    again = FakeLabeler()
    result = run_label_pass(conn, again)
    assert again.requests == []
    assert result.labelled == 0 and result.cached > 0


def test_only_changed_content_is_relabelled(conn):
    run_label_pass(conn, FakeLabeler())
    with conn:
        conn.execute(
            "UPDATE nodes SET content_hash = 'changed' WHERE id IN ('shop.core.pricing', 'shop.core')"
        )
    again = FakeLabeler()
    run_label_pass(conn, again)
    assert [node_id for _, node_id, _ in again.requests] == ["shop.core.pricing", "shop.core"]
