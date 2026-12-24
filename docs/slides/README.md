# Presenting Plainstep

[Present online](https://ericcheng2222.github.io/Plainstep/) or open [the PDF](Plainstep.pdf). To present offline, keep the `docs` directory together and open `docs/index.html` in a browser. The slides, demo and proof report run locally. Links to source files on GitHub require internet access.

| Key | Action |
| --- | --- |
| Right, Page Down, Space | Next slide |
| Left, Page Up, Shift + Space | Previous slide |
| Home, End | First or last slide |
| O | Slide index |
| S | Open speaker notes in a separate window |
| F | Toggle full screen |
| ? | Keyboard shortcuts |

Open the notes before entering full screen and put the notes window on your own display. On a phone, swipe between slides and open **Slides** for the notes. Jump directly to the [arbiter demo](https://ericcheng2222.github.io/Plainstep/#demo), [four targets](https://ericcheng2222.github.io/Plainstep/#compile), [APB timing](https://ericcheng2222.github.io/Plainstep/#apb) or [simulation](https://ericcheng2222.github.io/Plainstep/#dv).

## Updating the evidence

Run these commands from the repository root with CBMC installed.

```sh
uv run --extra rtl plainstep compile examples/arbiter/src/arbiter.english \
  --verified --challenge -o build/intro
cp build/intro/FairArbiter.review.html docs/slides/arbiter-review.html
cp build/intro/FairArbiter.hpp examples/arbiter/output/
uv run plainstep chart examples/apb/src/APB_master.english --trace examples/apb/src/APB_master.jsonl \
  -o docs/slides/apb-review.html
uv run pytest tests/test_charts.py tests/test_apb.py
```

The tests compare the demo’s transition table in `deck.js` against generated Python and replay the published chart traces. The arbiter demo labels cycles starting at one. The APB table uses the same zero-based step numbers as the [APB chart](apb-review.html#timing). Step 0 captures the first request. To reproduce the simulation numbers on slide 13, follow the [connected APB walkthrough](../../examples/apb/README.md).

The [HTML](../index.html) supplies both the slides and speaker notes. Print the presentation using its CSS page size, background graphics enabled, no margins, and no browser headers or footers to refresh `Plainstep.pdf`. Check that links to the report use the public site URL in the exported PDF. GitHub Pages serves `/docs` from `main`.
