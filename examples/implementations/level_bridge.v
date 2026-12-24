// A slow-changing level enters a second clock domain.
// The source must hold the level long enough for the destination to sample it.
// Do not use this circuit to transfer pulses or coherent multi-bit data.
module level_bridge (
    input wire src_clk,
    input wire dst_clk,
    input wire request,
    output wire observed
);
    reg source_level;
    (* ASYNC_REG = "TRUE" *) reg first_stage, second_stage;
    always @(posedge src_clk)
        source_level <= request;
    always @(posedge dst_clk) begin
        first_stage <= source_level;
        second_stage <= first_stage;
    end
    assign observed = second_stage;
endmodule
