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

Open the notes before entering full screen and put the notes window on your own display. On a phone, swipe between slides and open **Slides** for the notes. Each slide has a direct link, including the [arbiter demo](https://ericcheng2222.github.io/Plainstep/#demo).

## Updating the evidence

Run these commands from the repository root with CBMC installed.

```sh
uv run --extra rtl plainstep compile examples/synthesis/arbiter.english \
  --verified --challenge -o build/intro
cp build/intro/FairArbiter.review.html docs/slides/arbiter-review.html
uv run pytest tests/test_charts.py
```

The test compares every entry of the demo’s transition table in `deck.js` against generated Python and replays the published chart traces. The report numbers steps from zero. The slides count bus cycles from one.

The [HTML](../index.html) supplies both the slides and speaker notes. Print the presentation using its CSS page size, background graphics enabled, no margins, and no browser headers or footers to refresh `Plainstep.pdf`. Check that links to the report use the public site URL in the exported PDF. GitHub Pages serves `/docs` from `main`.
