"""Handwritten single-slot buffer adapter. The old outgoing_word is visible even when invalid."""


def initial():
    return {"buffer_is_full": False, "stored_word": 0}


def step(state, inputs):
    occupied = state["buffer_is_full"]
    can_write = not occupied or inputs["receiver_is_ready"]
    outputs = {
        "word_is_available": occupied,
        "sender_can_proceed": can_write,
        "outgoing_word": state["stored_word"],
    }
    after = state.copy()
    if inputs["receiver_is_ready"]:
        after["buffer_is_full"] = False
    if can_write and inputs["sender_is_offering_a_word"]:
        after.update(buffer_is_full=True, stored_word=inputs["incoming_word"])
    return outputs, after
