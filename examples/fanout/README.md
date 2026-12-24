# Deliver one event to four listeners

In the [pulse hub](src/fanout.english), two instances of an [indicator](src/indicator.english), a [counter](src/counter.english) and an [alarm](src/alarm.english) receive the same pulse from one [source](src/source.english).

```english
The system contains two indicators called front and rear.
Treat front, rear, meter, and bell as listeners.
For each listener, connect the event interface of the source to the event interface of that listener.
```

The group names existing instances in declaration order. Each listener has independent state. The [24 steps](src/fanout.jsonl) include idle calls, consecutive pulses and a counter wrap. Inspect the [Verilog](output/PulseHub.v) or [SystemC](output/PulseHub.hpp).

Run from the repository root. The [reference model](src/vectors.py) recreates the expected trace from the number of pulses delivered. The final command needs [all three simulators](../../docs/dv.md#simulator-setup). Use `--run icarus` to run Icarus alone.

```sh
uv run python -m examples.fanout.src.vectors
uv run plainstep check examples/fanout/src/fanout.english --strict
uv run plainstep dv examples/fanout/src/fanout.english \
  --trace examples/fanout/src/fanout.jsonl \
  --strict --run all -o build/one-to-four/fanout
```

The trace exercises 13 of 13 reference goals. The [APB interconnect](../apb/interconnect.md) shows how to select just one of four listeners by address.
