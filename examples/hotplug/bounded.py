"""A different extension implementing the same port, loaded after the app starts."""

from provider import serve


def step(position, goal):
    return max(-3, min(3, goal - position))


serve(__file__, 200_000, step)
