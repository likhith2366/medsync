"""Bound simultaneous full-image decodes per API process, independently of HTTP threads."""

from threading import BoundedSemaphore
from functools import wraps

image_slots = BoundedSemaphore(2)


def bounded_image_decode(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with image_slots:
            return function(*args, **kwargs)

    return wrapped
