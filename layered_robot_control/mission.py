"""L6 / S3 example: assign an external order to an available resource."""

from .contracts import Mission, Order


def assign(order: Order, available: frozenset[str]) -> Mission:
    resource = {"shape": "hand", "turn": "base"}.get(order.goal)
    if resource is None or resource not in available:
        raise ValueError("no_available_resource")
    return Mission(order.task_id, resource, order.goal, order.deadline_ns)
