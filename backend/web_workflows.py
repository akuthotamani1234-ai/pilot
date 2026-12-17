"""Compile bounded paths of typed operations into ordinary approved Flow steps."""

from .web_state import digest


def paths(operations, start, *, depth=4):
    """Enumerate reachable operation preconditions without revisiting a vertex."""
    frontier = [(start, (), {start})]
    while frontier:
        state, prefix, visited = frontier.pop(0)
        if len(prefix) >= depth:
            continue
        for operation in operations:
            if operation.source == state and operation.destination not in visited:
                path = (*prefix, operation)
                yield path
                frontier.append((operation.destination, path, visited | {operation.destination}))


def compose_table(sample, operations, atomic, model):
    """The schema and bound transitions constrain which relations are applicable."""
    proposals = []

    def step(action, locator, **kwargs):
        return dict(action=action, locator=dict(strategy="css", value=locator), **kwargs)

    table = ("table#" + sample["tableId"] if sample.get("tableId") else "table") + ":visible"

    def propose(path, title, steps):
        identifier = "workflow_" + digest(steps)
        proposals.append(dict(id=identifier, title=title, approved=True, steps=steps, workflow=True))
        model.setdefault("workflow_candidates", []).append(
            dict(
                id=identifier,
                operations=[op.kind for op in path],
                observed_entry=model.get("composition_entry"),
                states=["entry", *[op.destination for op in path]],
                required_assertions=[
                    f"{identifier}:{i}" for i, s in enumerate(steps, 1) if s["action"].startswith("assert_")
                ],
            )
        )

    for path in paths(operations.values(), "entry"):
        if len(path) >= 3 and path[-1].kind == "resize" and all(op.kind == "paginate" for op in path[:-1]):
            captures = ["entry"]
            steps = [step("snapshot_collection", table, value="entry")]
            for operation in path[:-1]:
                captures.append(operation.destination)
                steps.extend([operation.step, step("snapshot_collection", table, value=operation.destination)])
            steps.extend(
                [
                    path[-1].step,
                    step("snapshot_collection", table, value="expanded"),
                    step("assert_relation", table, relation="partition", operands=["expanded", *captures]),
                ]
            )
            propose(path, "Reconcile the observed pages against the expanded collection", steps)
            continue
        if tuple(op.kind for op in path) != ("paginate", "query"):
            continue
        column = next(
            (int(f["steps"][-1]["value"].partition(":")[2]) for f in atomic if f["basis"] == "Reviewed table search"),
            None,
        )
        if column is None:
            continue
        cell = f":nth-match({table} > tbody > tr:visible > td:nth-child({column + 1}), 1)"
        query = {k: v for k, v in path[1].step.items() if k != "value"}
        steps = [
            step("snapshot_collection", table, value="entry"),
            path[0].step,
            step("snapshot_collection", table, value="next_page"),
            step("assert_relation", table, relation="disjoint", operands=["entry", "next_page"]),
            step("capture_text", cell, value="off_page"),
            dict(query, reference="off_page"),
            step("snapshot_collection", table, value="filtered"),
            step("assert_relation", table, relation="contains", operands=["next_page", "filtered"]),
            step("assert_relation", table, relation="disjoint", operands=["entry", "filtered"]),
            step("assert_same", cell, value="off_page"),
        ]
        propose(path, "Retrieve an off-page value through the linked search", steps)
    return proposals
