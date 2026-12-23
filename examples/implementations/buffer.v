// Handwritten single-slot transition logic. Port names follow the step ABI.
module ps_OneWordBuffer_step(
    input wire i_sender_is_offering_a_word, i_receiver_is_ready,
    input wire [7:0] i_incoming_word,
    input wire s_buffer_is_full,
    input wire [7:0] s_stored_word,
    output wire o_sender_can_proceed, o_word_is_available,
    output wire [7:0] o_outgoing_word,
    output wire n_buffer_is_full,
    output wire [7:0] n_stored_word
);
    assign o_word_is_available   = s_buffer_is_full;
    assign o_sender_can_proceed   = !(s_buffer_is_full && !i_receiver_is_ready);
    assign o_outgoing_word = s_stored_word;

    // Occupied after the edge if blocked or offered a fresh word.
    assign n_buffer_is_full = !o_sender_can_proceed || i_sender_is_offering_a_word;
    assign n_stored_word = (i_sender_is_offering_a_word && o_sender_can_proceed) ? i_incoming_word : s_stored_word;
endmodule
