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


def compose_table(sample, operations, model):
    """The schema and bound transitions constrain which relations are applicable."""
    from .web_objectives import valid_table_sample

    if not valid_table_sample(sample):
        return []
    proposals = []

    def step(action, locator, **kwargs):
        return dict(action=action, locator=dict(strategy="css", value=locator), **kwargs)

    table = ("table#" + sample["tableId"] if sample.get("tableId") else "table") + ":visible"

    def propose(path, title, steps, *, basis=None):
        identifier = "workflow_" + digest(steps)
        proposal = dict(id=identifier, title=title, approved=True, steps=steps, workflow=True)
        if basis:
            proposal["basis"] = basis
        proposals.append(proposal)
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
        kinds = tuple(op.kind for op in path)
        if kinds == ("local_query", "local_filter", "local_reset"):
            propose(path, "Filter the collection by a known field value and restore the initial records", [
                step("snapshot_collection", table, value="entry"),
                path[0].step, path[1].step,
                step("assert_rows", table, value=f"visible_matches:{path[1].column}"),
                path[2].step,
                step("assert_value", path[0].step["locator"]["value"], value=""),
                step("snapshot_collection", table, value="restored"),
                step("assert_relation", table, relation="restored", operands=["entry", "restored"]),
            ], basis="Reviewed local collection")
            continue
        if kinds == ("local_expand",):
            propose(path, "Expand the result collection and retain its existing records", [
                step("snapshot_collection", table, value="entry"), path[0].step,
                step("snapshot_collection", table, value="result"),
                step("assert_relation", table, relation="subset", operands=["result", "entry"]),
            ], basis="Reviewed local collection")
            continue
        if kinds == ("resize", "order"):
            propose(
                path,
                "Sort the expanded view and retain the same records",
                [
                    path[0].step,
                    step("snapshot_collection", table, value="expanded", witness="ordered"),
                    path[1].step,
                    step("snapshot_collection", table, value="ordered", witness="ordered"),
                    step("assert_relation", table, relation="ordered", operands=["expanded", "ordered"], sort_column=path[-1].column),
                ],
            )
            continue
        if len(path) >= 2 and path[-1].kind == "resize" and all(op.kind == "paginate" for op in path[:-1]):
            reported = sample.get("range")
            pager = sample.get("pager")
            witnessed = bool(
                reported
                and all(type(n) is int for n in reported)
                and pager == dict(page=1, next=True, previous=False)
                and reported[0] == 1
                and reported[1] == len(sample["rows"])
                and reported[1] * (len(path) - 1) < reported[2] <= reported[1] * len(path)
                and reported[2] <= int(path[-1].step["value"])
                and (
                    sample.get("keys")
                    or any(h.casefold() in {"id", "key", "identifier", "rank"} for h in sample["columns"])
                )
            )
            witness = {"witness": "paged"} if witnessed else {}
            captures = ["entry"]
            steps = [step("snapshot_collection", table, value="entry", **witness)]
            for operation in path[:-1]:
                captures.append(operation.destination)
                steps.extend(
                    [operation.step, step("snapshot_collection", table, value=operation.destination, **witness)]
                )
            steps.extend(
                [
                    path[-1].step,
                    step("snapshot_collection", table, value="expanded", **witness),
                    step(
                        "assert_relation",
                        table,
                        relation="complete" if witnessed else "partition",
                        operands=["expanded", *captures],
                    ),
                ]
            )
            title = (
                "Verify terminal pagination and reconcile the reported total"
                if witnessed
                else "Reconcile the observed pages against the expanded collection"
            )
            propose(path, title, steps)
            continue
        if kinds not in (("paginate", "query"), ("order", "paginate", "query")):
            continue
        column = path[-1].column
        if column is None:
            continue
        cell = f":nth-match({table} > tbody > tr:visible > td:nth-child({column + 1}), 1)"
        query = {k: v for k, v in path[-1].step.items() if k != "value"}
        sorted_prefix = kinds[0] == "order"
        before = (
            [path[0].step, step("snapshot_collection", table, value="ordered_entry", witness="ordered")]
            if sorted_prefix
            else []
        )
        after = (
            [
                step("snapshot_collection", table, value="ordered_next", witness="ordered"),
                step("assert_relation", table, relation="monotonic", operands=["ordered_entry", "ordered_next"], sort_column=path[0].column),
            ]
            if sorted_prefix
            else []
        )
        steps = [
            *before,
            step("snapshot_collection", table, value="entry"),
            path[-2].step,
            *after,
            step("snapshot_collection", table, value="next_page"),
            step("assert_relation", table, relation="disjoint", operands=["entry", "next_page"]),
            step("capture_text", cell, value="off_page"),
            dict(query, reference="off_page"),
            step("snapshot_collection", table, value="filtered"),
            step("assert_relation", table, relation="contains", operands=["next_page", "filtered"]),
            step("assert_relation", table, relation="disjoint", operands=["entry", "filtered"]),
            step("assert_same", cell, value="off_page"),
        ]
        title = (
            "Maintain numeric order across pages and retrieve an off-page record"
            if sorted_prefix
            else "Retrieve an off-page value through the linked search"
        )
        propose(path, title, steps)
    return proposals


def operation_coverage(candidates, flows, missing, scheduled):
    """Internal coverage of bound paths, credited only by exact reviewed receipts."""
    proposals = {flow["id"]: flow for flow in flows if flow.get("workflow")}
    groups = {}
    membership = {}
    for candidate in candidates:
        key = candidate["id"]
        if key not in proposals:
            continue
        relations = tuple(step["relation"] for step in proposals[key]["steps"] if step.get("relation"))
        identity = (tuple(candidate["operations"]), relations)
        membership[key] = identity
        group = groups.setdefault(
            identity,
            dict(operations=list(identity[0]), relations=list(relations), cases=[], verified=[], scheduled=[], gaps=[]),
        )
        group["cases"].append(key)
        if key in missing:
            group["gaps"].append(key)
            if key in scheduled:
                group["scheduled"].append(key)
        else:
            group["verified"].append(key)
    combinations = list(groups.values())
    for group in combinations:
        group["status"] = "verified" if not group["gaps"] else "partially_verified" if group["verified"] else "open"
    return dict(
        total=len(groups),
        verified=sum(g["status"] == "verified" for g in combinations),
        combinations=combinations,
        scope="Bound operation and relation combinations",
        gate_b_credit=False,
    ), membership


def compose_record_identity(flow):
    """Reuse the reviewed open/read binding and independently attest the detail identity."""
    steps = flow["steps"]
    last = next((i for i in reversed(range(len(steps))) if steps[i]["action"] == "tap"), None)
    if last is None or last+1 >= len(steps) or steps[last+1]["action"] != "assert_url":
        return None
    destination = steps[last+1]["value"]
    from .qa_contracts import public_route_path
    if not public_route_path(destination) or len(steps)+2>40:
        return None
    captured = dict(action="capture_identity", locator=steps[last]["locator"], value="record_identity")
    proof = dict(action="assert_identity", locator=dict(strategy="css", value='link[rel="canonical"]'),
                 value="record_identity")
    composed = [*steps[:last], captured, *steps[last:], proof]
    key = "identity_" + digest(composed)
    title = "Verify the selected record retains its identity on the detail page"
    return dict(contract=dict(flows=[dict(flow, id=key, steps=composed, title=title)]),
                review=[dict(id=key, steps=[title, "Compare the captured record link with the detail declaration"])])


def compose_facet_order(proposals):
    """Compose the existing membership and numeric-order operations in one browser case."""
    from .qa_contracts import Flow, facet_order_control

    results = []
    sorter = next((flow for flow in proposals if flow.get("basis") == "Declared numeric ordering"), None)
    if not sorter:
        return results
    steps = sorter["steps"]
    binding = next(((step, steps[i+2]) for i,step in enumerate(steps[:-2])
                    if step["action"]=="select" and step["value"]=="price,desc"
                    and steps[i+2]["action"]=="assert_order"), None)
    if not binding:
        return results
    for proposal in proposals:
        if proposal.get("basis") != "Reviewed item membership":
            continue
        stem = proposal["steps"][:5]
        steps = [*stem, *binding, stem[-1]]
        identifier = "facet_order_" + digest(steps)
        title = "Filter an attributed facet, sort the results, and recheck membership"
        flow = dict(proposal,id=identifier,title=title,steps=steps)
        if facet_order_control(Flow.model_validate(flow).steps):
            results.append(flow)
    return results
