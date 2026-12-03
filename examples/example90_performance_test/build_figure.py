"""Draw one figure, the number given, from its dataset package: `build_figure.py 7`.

The figure is written with the builders - its lines show and hide with the
shared Scenario dropdown, which matplotlib has no equivalent of - so it is
packaged from this script's own project. The dropdown's parameter is
declared here too, to draw the preview; the report declares it for real.
"""

from __future__ import annotations

import sys

from common import dataset_package, figure_package, run_here
from perf import add_figure, add_parameters, dataset_id

from limelight import LimelightProject


def main() -> None:
    run_here()
    figure_number = int(sys.argv[1])
    project = LimelightProject(title="figure", authors=["Limelight examples"])
    scenario_control = add_parameters(project)
    project.add_dataset_package(dataset_package(dataset_id(figure_number)))
    figure_id = add_figure(project, figure_number, scenario_control)
    print(project.write_figure_package(figure_id, figure_package(figure_id), overwrite=True))


if __name__ == "__main__":
    main()
