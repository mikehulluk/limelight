"""Draw one figure, the number given, from its dataset package: `build_figure.py 7`.

Its lines show and hide with the Scenario dropdown every figure shares. The
dropdown's parameter is declared once, in perf.py: the figure package
carries it, and the report gets it from there. The package holds the two
views the story places, the chapter's and the detail page's.
"""

from __future__ import annotations

import sys

from common import dataset_package, figure_package
from perf import chapter_view_id, dataset_id, detail_view_id, draw_figure, figure_id

from limelight import read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    figure_number = int(sys.argv[1])
    package = read_dataset_package(dataset_package(dataset_id(figure_number)))
    fig = draw_figure(figure_number, package)
    figure = figure_id(figure_number)
    views = [fig.view(id=chapter_view_id(figure)), fig.view(id=detail_view_id(figure))]
    print(fig.write_pfig(figure_package(figure), views=views, overwrite=True))


if __name__ == "__main__":
    main()
