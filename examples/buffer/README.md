# A buffer with backpressure

In [the one-word buffer](src/buffer.english), a receiver can take the stored word on the same edge that a sender supplies its replacement. In the [trace](src/buffer.jsonl), the receiver sees 42 while the next stored value becomes 91.

The [two-stage design](src/two_buffers.english) connects two buffers. The [four-stage design](src/four_buffers.english) connects two pairs. Compare the [one-word Verilog](output/OneWordBuffer.v) with the [four-stage expansion](output/four_buffers.expanded.english).

Run from the repository root. The [compact specification](src/buffer.pspec) uses shorter port names and has a separate trace.

```sh
src=examples/buffer/src
uv run plainstep run "$src/buffer.english" "$src/buffer.jsonl"
uv run plainstep run "$src/buffer.pspec" "$src/compact.jsonl"
uv run plainstep tree "$src/four_buffers.english" --wires
uv run plainstep check "$src/four_buffers.english" --strict
```

The [Python, C and Verilog implementations](src/implementations/) are handwritten references for [comparison with the IR](../../docs/integration.md).
