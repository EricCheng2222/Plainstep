/* Handwritten implementation of the C interface for buffer.english. */
#include "OneWordBuffer.h"

ps_OneWordBuffer_State ps_OneWordBuffer_initial(void) {
    return (ps_OneWordBuffer_State){0};
}

bool ps_OneWordBuffer_step(ps_OneWordBuffer_State state, ps_OneWordBuffer_Inputs inputs,
                          ps_OneWordBuffer_Outputs *outputs, ps_OneWordBuffer_State *next) {
    if (!outputs || !next || state.s_stored_word > 255 || inputs.i_incoming_word > 255)
        return false;

    bool blocked = state.s_buffer_is_full && !inputs.i_receiver_is_ready;
    outputs->o_sender_can_proceed = !blocked;
    outputs->o_word_is_available = state.s_buffer_is_full;
    outputs->o_outgoing_word = state.s_stored_word;
    next->s_buffer_is_full = blocked || inputs.i_sender_is_offering_a_word;
    next->s_stored_word = (!blocked && inputs.i_sender_is_offering_a_word)
        ? inputs.i_incoming_word : state.s_stored_word;
    return true;
}
