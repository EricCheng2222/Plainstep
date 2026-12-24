# Plainstep examples

Pick a design, open its `src/` folder and compare it with `output/`. Each project keeps the local files needed to compile its specifications together. You can copy one project's `src/` directory into a new workspace.

```text
dual_fetch/
  src/
    dual_fetch.english               Short specification
    dual_fetch.jsonl                 Input trace with expected results
    patterns/ordered_stream.english  Local expansion rules
    refinements/dual_fetch.english   Independent implementation
  output/
    dual_fetch.expanded.english      Standalone English
    DualFetch.v                      Generated Verilog
```

Run commands from the repository root with [uv installed](../README.md#try-it). Try a change in `src/` and write your own build to `build/`.

```sh
spec=examples/dual_fetch/src/dual_fetch.english
uv run plainstep check "$spec" --strict
uv run plainstep run "$spec" examples/dual_fetch/src/dual_fetch.jsonl
uv run plainstep expand "$spec"
uv run plainstep compile "$spec" --target verilog -o build/dual_fetch
diff examples/dual_fetch/output/DualFetch.v build/dual_fetch/DualFetch.v
```

## Software and state machines

| Example | Source | Output |
| --- | --- | --- |
| [Room booking](room_booking/) | [Reserve a room and check who can cancel](room_booking/src/room_booking.english) | [Python](room_booking/output/RoomBookingService.py) and [C11](room_booking/output/RoomBookingService.c) |
| [Ticket routing](ticket_routing/) | [Resolve priorities](ticket_routing/src/ticket_routing.english) and [count tickets by queue](ticket_routing/src/ticket_counts.english) | [Expanded policy](ticket_routing/output/ticket_routing.expanded.english), [Python](ticket_routing/output/TicketRouter.py), [C11](ticket_routing/output/TicketRouter.c) and [connected counters](ticket_routing/output/SupportDesk.py) |
| [Publication](publication/) | [Move a draft through review](publication/src/publication.english) | [Python](publication/output/PublicationWorkflow.py) |
| [Visitor counter](counter/) | [Handle arrivals and departures](counter/src/counter.english) | [C11 library and command-line driver](counter/output/) |
| [Pedestrian crossing](crossing/) | [Set a deadline for a walk request](crossing/src/crossing.english) | [Verilog](crossing/output/PedestrianCrossing.v) |

## Hardware and composition

| Example | Source | Output |
| --- | --- | --- |
| [APB](apb/) | [Master](apb/src/APB_master.english), [slave](apb/src/APB_slave.english) and [pair](apb/src/APB_system.english) | [SystemC](apb/output/ApbSubsystem.hpp), [Verilog](apb/output/ApbSubsystem.v) and [slave testbenches](apb/output/dv/) |
| [APB interconnect](apb/interconnect.md) | [Address map](apb/src/APB_minimal.english), [four banks](apb/src/APB_four.english) and [mixed devices](apb/src/APB_mixed.english) | [Expanded wiring](apb/output/APB_minimal.expanded.english), [four banks](apb/output/FourBankApbSystem.v) and [mixed devices](apb/output/MixedApbSystem.v) |
| [Event broadcast](fanout/) | [Deliver each pulse to four listeners](fanout/src/fanout.english) | [Verilog](fanout/output/PulseHub.v) and [SystemC](fanout/output/PulseHub.hpp) |
| [Pipeline](pipeline/) | [Accumulator instructions](pipeline/src/accumulator.english) and [explicit stage updates](pipeline/src/pipeline.english) | [Expanded English](pipeline/output/accumulator.expanded.english) and [Verilog](pipeline/output/AccumulatorCpu.v) |
| [Dual fetch](dual_fetch/) | [Keep instructions in order through stalls and redirects](dual_fetch/src/dual_fetch.english) | [Expanded English](dual_fetch/output/dual_fetch.expanded.english) and [Verilog](dual_fetch/output/DualFetch.v) |
| [Parallel lanes](lanes/) | [Update two accumulators on one edge](lanes/src/lanes.english) | [Verilog](lanes/output/TwoLanes.v) |
| [Buffers](buffer/) | [One word](buffer/src/buffer.english), [two stages](buffer/src/two_buffers.english) and [four stages](buffer/src/four_buffers.english) | [One-word RTL](buffer/output/OneWordBuffer.v) and [four-stage expansion](buffer/output/four_buffers.expanded.english) |
| [Byte adder](meter/) | [Preserve the carry in compact notation](meter/src/meter.pspec) | [Verilog](meter/output/Meter.v) |
| [Clock domains](level_bridge/) | [Handwritten two-clock bridge](level_bridge/src/level_bridge.v) | [Structural check](level_bridge/output/cdc.txt) |

See the [CPU walkthrough](../docs/architecture.md) for cycle-by-cycle traces and the [simulation guide](../docs/dv.md) for hardware setup. The [compact notation](../docs/compact.md) uses `.pspec`. The buffer's compact form has its own [trace](buffer/src/compact.jsonl) because its port names differ.

## Synthesis from requirements

The source states which choices are allowed. Open the expanded English to inspect the selected policy. Keep the original source to review preferences.

| Example | Source | Output |
| --- | --- | --- |
| [Bus arbiter](arbiter/) | [Prioritize reads while bounding writes](arbiter/src/arbiter.english) | [English](arbiter/output/arbiter.expanded.english), [Verilog](arbiter/output/FairArbiter.v) and [SystemC](arbiter/output/FairArbiter.hpp) |
| [Dispatcher](dispatch/) | [Share two slots among three workers](dispatch/src/dispatch.english) | [English](dispatch/output/dispatch.expanded.english) and [Verilog](dispatch/output/ParallelDispatcher.v) |
| [Equal shares](equal_share/) | [Give every ready worker two turns in three](equal_share/src/equal_share.english) | [English](equal_share/output/equal_share.expanded.english) and [Verilog](equal_share/output/EqualShareDispatcher.v) |
| [Display](display/) | [Dim before switching off](display/src/display.english) | [English](display/output/display.expanded.english) |
| [Instruction issue](issue/) | [Maximize the issue count within available capacity](issue/src/issue.english) | [English](issue/output/issue.expanded.english) |
| [Capacity reserve](reserve/) | [Leave room for a priority task](reserve/src/reserve.english) | [English](reserve/output/reserve.expanded.english) |
| [Shipping](shipping/) | [Choose a service by weight and preference](shipping/src/shipping.english) | [English](shipping/output/shipping.expanded.english) |

## Intentional failures

| Example | Source | Expected result |
| --- | --- | --- |
| [Reading lamp](incomplete/) | [Leave button release unspecified](incomplete/src/incomplete.english) | [Two legal outcomes](incomplete/output/challenge.txt) |
| [Overflow](overflow/) | [Increment a two-bit counter at its limit](overflow/src/overflow.english) | [A failing trace on the fourth pulse](overflow/output/failure.jsonl) |
| [Conflicting arbiter](arbiter/src/rejected/) | [Grant both clients immediate service](arbiter/src/rejected/immediate.english) | The compiler reports `UNREALIZABLE`. No implementation can satisfy both requests. |

## Reproduce the published files

The [output checker](../tools/example_outputs.py) regenerates selected files in a temporary directory and compares their bytes with `output/`. With no example names it checks every project. The clock-domain check requires Yosys, available through the `rtl` extra.

```sh
uv run python -m tools.example_outputs pipeline dual_fetch
uv run --extra rtl python -m tools.example_outputs
```

After an intentional source change, add `--write` to refresh the selected project's published files. For example, `uv run python -m tools.example_outputs dual_fetch --write` updates the expansion and Verilog together. Other build products stay untouched.

A matching file shows that generation is reproducible. Use [verified builds](../docs/verification.md) to check the generated implementation against the IR.
