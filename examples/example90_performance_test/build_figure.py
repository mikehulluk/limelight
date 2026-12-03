"""Draw one figure, the number given, from its dataset package: `build_figure.py 7`.

Its lines show and hide with the Scenario dropdown every figure shares. The
dropdown's parameter is declared once, in perf.py: the figure package
carries it, and the report gets it from there.
"""

from __future__ import annotations

import sys

from common import dataset_package, figure_package, run_here
from perf import dataset_id, draw_figure, figure_id

from limelight import read_dataset_package


def main() -> None:
    run_here()
    figure_number = int(sys.argv[1])
    package = read_dataset_package(dataset_package(dataset_id(figure_number)))
    fig = draw_figure(figure_number, package)
    print(fig.write_pfig(figure_package(figure_id(figure_number)), overwrite=True))


if __name__ == "__main__":
    main()
