"""The RPI's year-on-year change, annual and monthly."""

from __future__ import annotations

from common import dataset_package, figure_package

from limelight import mpl_subplots, read_dataset_package
from limelight.build import run_here


def main() -> None:
    run_here(__file__)
    package = read_dataset_package(dataset_package("uk-rpi-index"))
    fig, ax = mpl_subplots(share_x="rpi-calendar-day", figsize=(8, 4))
    ax.plot(package["date"], package["annual-yoy-change"], label="Annual RPI YoY")
    ax.plot(package["date"], package["monthly-yoy-change"], label="Monthly RPI YoY")
    ax.set_xlabel("Date")
    ax.set_ylabel("Year-on-year change (%)")
    ax.legend()
    fig.configure(
        id="uk-rpi-yoy-change",
        title="UK RPI year-on-year change",
        caption=(
            "Year-on-year percentage change calculated from the RPI index source. "
            "Annual values compare with the prior year; monthly values compare with the same month one year earlier."
        ),
    )
    print(fig.write_pfig(figure_package("uk-rpi-yoy-change"), overwrite=True))


if __name__ == "__main__":
    main()
