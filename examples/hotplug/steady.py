"""Example extension. Move one millimetre per call."""

from provider import serve


def step(position, goal):
    return (goal > position) - (goal < position)


serve(__file__, 400_000, step)
