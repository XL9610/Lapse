"""The size check of the gui tests: what the page got, what was asked, the screen's room."""


def check_viewport(got, size, available) -> str | None:
    """None when the page has the size asked. A skip reason when it has not and the screen's
    available size (logical pixels) cannot hold that size; an AssertionError when it could."""
    if tuple(got) == tuple(size):
        return None
    if available[0] >= size[0] and available[1] >= size[1]:
        raise AssertionError(f"asked for {size} on a screen of {available}, the page got {got}")
    return f"the screen ({available[0]}x{available[1]}) cannot hold a {size[0]}x{size[1]} window"
