"""Draw one figure, the number given, from its dataset: `build_figure.py 7`.

Its lines show and hide with the Scenario dropdown every figure shares. The
dropdown's parameter is declared once, in perf.py: the figure package
carries it, and the report gets it from there. The package holds the two
views the story places, the chapter's and the detail page's.
"""

from __future__ import annotations

import sys

from common import dataset_path
from perf import chapter_view_id, dataset_id, detail_view_id, draw_figure, figure_id

from limelight import read_dataset
from limelight.build import step


def main() -> None:
    out = step(__file__)
    # The step's own argument, after the path to write.
    figure_number = int(sys.argv[2])
    package = read_dataset(dataset_path(dataset_id(figure_number)))
    fig = draw_figure(figure_number, package)
    figure = figure_id(figure_number)
    fig.view(chapter_view_id(figure))
    fig.view(detail_view_id(figure))
    print(fig.write_pfig(out))


if __name__ == "__main__":
    main()
